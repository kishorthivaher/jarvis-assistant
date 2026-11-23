import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from trading.paper.service import PaperTradingService

IST = ZoneInfo("Asia/Kolkata")
NOW = int(datetime(2026, 11, 23, 12, 0, tzinfo=IST).timestamp())


class MemoryStore:
    def __init__(self):
        self.settings = {
            "starting_capital": "50000",
            "reserve_amount": "7000",
            "max_trade_loss_amount": "1000",
            "daily_loss_limit_amount": "2500",
            "updated_at": NOW,
        }
        self.trades = {}
        self.lock = None

    def get_settings(self, owner):
        return self.settings.copy() if owner == "owner-a" else None

    def list_trades(self, owner, *, status=None, limit=200, offset=0):
        rows = [
            dict(item, trade=dict(item["trade"]))
            for item in self.trades.values()
            if item["owner_id"] == owner and (status is None or item["status"] == status)
        ]
        rows.sort(key=lambda item: (item["created_at"], item["trade_id"]), reverse=True)
        return rows[offset:offset + limit]

    def insert_trade(self, owner, *, trade_id, symbol, payload):
        if trade_id in self.trades:
            raise ValueError("duplicate")
        self.trades[trade_id] = {
            "trade_id": trade_id, "owner_id": owner, "status": "OPEN",
            "symbol": symbol, "trade": payload, "created_at": NOW,
            "updated_at": NOW,
        }

    def update_trade(self, owner, *, trade_id, payload):
        row = self.trades.get(trade_id)
        if not row or row["owner_id"] != owner or row["status"] != "OPEN":
            return False
        row.update(status="CLOSED", trade=payload, updated_at=NOW)
        return True

    def acquire_owner_lock(self, owner, token, *, lease_seconds=30):
        if self.lock:
            return False
        self.lock = (owner, token)
        return True

    def release_owner_lock(self, owner, token):
        if self.lock == (owner, token):
            self.lock = None


class PaperTradingServiceTests(unittest.TestCase):
    def setUp(self):
        self.store = MemoryStore()
        self.service = PaperTradingService(self.store, "owner-a", clock=lambda: NOW)

    def open_args(self):
        return dict(
            symbol="NIFTY26DEC25000CE", side="CE",
            entry_price="100", stop_price="95", target_price="112",
            lot_size=25, lots=1, entry_charges="10",
            exit_charges_estimate="10", slippage_per_unit="0.10",
        )

    def test_entry_persists_and_survives_service_recreation(self):
        self.service.open_trade(trade_id="paper_test_0001", **self.open_args())
        restarted = PaperTradingService(self.store, "owner-a", clock=lambda: NOW)
        state = restarted.snapshot()
        self.assertEqual(state["ledger"]["deployed_capital"], "2512.50")
        self.assertEqual(state["ledger"]["positions"][0]["status"], "OPEN")

    def test_exit_persists_and_net_pnl_rehydrates(self):
        self.service.open_trade(trade_id="paper_test_0002", **self.open_args())
        state = self.service.close_trade(trade_id="paper_test_0002", exit_price="112")
        self.assertEqual(state["ledger"]["realized_pnl"], "275.00")
        restarted = PaperTradingService(self.store, "owner-a", clock=lambda: NOW)
        restored = restarted.snapshot()
        self.assertEqual(restored["ledger"]["realized_pnl"], "275.00")
        self.assertEqual(restored["ledger"]["positions"][0]["status"], "CLOSED")

    def test_history_over_500_trades_is_fully_rehydrated(self):
        for index in range(501):
            trade_id = f"paper_history_{index:04d}"
            open_args = dict(
                trade_id=trade_id, symbol="NIFTY26DEC25000CE", side="CE",
                entry_price="100", stop_price="95", target_price="110",
                lot_size=1, lots=1, entry_charges="0",
                exit_charges_estimate="0", slippage_per_unit="0",
            )
            close_args = dict(trade_id=trade_id, exit_price="101", exit_charges=None)
            self.store.trades[trade_id] = {
                "trade_id": trade_id, "owner_id": "owner-a",
                "status": "CLOSED", "symbol": open_args["symbol"],
                "trade": {"open_args": open_args, "close_args": close_args},
                "created_at": NOW - (501 - index),
                "updated_at": NOW,
            }
        state = self.service.snapshot()
        self.assertEqual(state["ledger"]["realized_pnl"], "501.00")
        self.assertEqual(state["ledger"]["realized_daily_pnl"], "501.00")

    def test_old_open_trade_can_be_closed_after_more_than_500_history_rows(self):
        oldest_id = "paper_old_open_0001"
        for index in range(501):
            trade_id = oldest_id if index == 0 else f"paper_closed_{index:04d}"
            open_args = dict(
                trade_id=trade_id, symbol="NIFTY26DEC25000CE", side="CE",
                entry_price="100", stop_price="95", target_price="110",
                lot_size=1, lots=1, entry_charges="0",
                exit_charges_estimate="0", slippage_per_unit="0",
            )
            is_open = index == 0
            payload = {"open_args": open_args}
            if not is_open:
                payload["close_args"] = {
                    "trade_id": trade_id, "exit_price": "101",
                    "exit_charges": None,
                }
            self.store.trades[trade_id] = {
                "trade_id": trade_id, "owner_id": "owner-a",
                "status": "OPEN" if is_open else "CLOSED",
                "symbol": open_args["symbol"], "trade": payload,
                "created_at": NOW - (501 - index),
                "updated_at": NOW,
            }

        state = self.service.close_trade(
            trade_id=oldest_id, exit_price="102"
        )
        self.assertEqual(self.store.trades[oldest_id]["status"], "CLOSED")
        self.assertEqual(state["ledger"]["positions"][0]["status"], "CLOSED")

    def test_second_close_is_rejected(self):
        self.service.open_trade(trade_id="paper_test_0003", **self.open_args())
        self.service.close_trade(trade_id="paper_test_0003", exit_price="112")
        with self.assertRaises(ValueError):
            self.service.close_trade(trade_id="paper_test_0003", exit_price="110")

    def test_prior_day_loss_reduces_equity_but_not_today_loss_budget(self):
        self.store.settings["daily_loss_limit_amount"] = "200"
        self.service.open_trade(
            trade_id="paper_prior_day_01",
            **dict(self.open_args(), stop_price="95"),
        )
        self.service.close_trade(
            trade_id="paper_prior_day_01", exit_price="95"
        )
        prior = self.store.trades["paper_prior_day_01"]
        prior["created_at"] = NOW - 86400
        prior["updated_at"] = NOW - 86400
        self.store.settings["daily_loss_limit_amount"] = "100"

        today = PaperTradingService(
            self.store, "owner-a", clock=lambda: NOW
        )
        state = today.open_trade(
            trade_id="paper_today_0001",
            **dict(self.open_args(), stop_price="99"),
        )
        self.assertEqual(state["ledger"]["current_equity"], "49850.00")
        self.assertEqual(state["ledger"]["realized_pnl"], "-150.00")
        self.assertEqual(state["ledger"]["realized_daily_pnl"], "0.00")
        self.assertEqual(state["ledger"]["open_risk_exposure"], "50.00")

    def test_mutation_lock_is_released_when_open_validation_fails(self):
        with self.assertRaises(ValueError):
            self.service.open_trade(
                trade_id="paper_bad_open_0001",
                **dict(self.open_args(), stop_price="100"),
            )
        self.assertIsNone(self.store.lock)
        state = self.service.open_trade(
            trade_id="paper_after_failure_01", **self.open_args()
        )
        self.assertEqual(state["ledger"]["positions"][0]["status"], "OPEN")
        self.assertIsNone(self.store.lock)

    def test_mutation_lock_is_released_when_close_fails(self):
        with self.assertRaises(ValueError):
            self.service.close_trade(
                trade_id="paper_missing_trade_01", exit_price="100"
            )
        self.assertIsNone(self.store.lock)
        self.service.open_trade(
            trade_id="paper_after_close_failure", **self.open_args()
        )
        self.assertIsNone(self.store.lock)

    def test_mutation_lock_blocks_other_writer(self):
        self.store.acquire_owner_lock("owner-a", "other-process")
        with self.assertRaisesRegex(ValueError, "BUSY"):
            self.service.open_trade(trade_id="paper_test_0004", **self.open_args())


if __name__ == "__main__":
    unittest.main()
