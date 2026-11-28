"""Persistence/service integration tests for paper trading.

Run: python -m unittest discover -s tests -p test_paper_trading_service.py
No database, broker credentials, network calls, or real orders are used.
"""
import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from trading.paper.service import PaperTradingService

IST = ZoneInfo("Asia/Kolkata")


class FakePaperStore:
    """Small owner-scoped store fake that mirrors PaperTradingStore contracts."""

    def __init__(self, clock):
        self.clock = clock
        self.settings = {}
        self.trades = {}
        self.locks = {}
        self.renewals = []

    def get_settings(self, owner_id):
        return self.settings.get(owner_id)

    def save_settings(
        self, owner_id, *, starting_capital, reserve_amount,
        max_trade_loss_amount, daily_loss_limit_amount,
    ):
        self.settings[owner_id] = {
            "starting_capital": str(starting_capital),
            "reserve_amount": str(reserve_amount),
            "max_trade_loss_amount": str(max_trade_loss_amount),
            "daily_loss_limit_amount": str(daily_loss_limit_amount),
            "updated_at": int(self.clock()),
        }
        return self.settings[owner_id]

    def acquire_owner_lock(self, owner_id, token, *, lease_seconds=30):
        if owner_id in self.locks:
            return False
        self.locks[owner_id] = token
        return True

    def renew_owner_lock(self, owner_id, token, *, lease_seconds=30):
        if getattr(self, "fail_next_renew", False):
            self.fail_next_renew = False
            return False
        if self.locks.get(owner_id) != token:
            return False
        self.renewals.append((owner_id, token, lease_seconds))
        return True

    def release_owner_lock(self, owner_id, token):
        if self.locks.get(owner_id) == token:
            del self.locks[owner_id]

    def list_trades(self, owner_id, *, status=None, limit=200, offset=0):
        rows = [
            row for row in self.trades.values()
            if row["owner_id"] == owner_id and (status is None or row["status"] == status)
        ]
        rows.sort(key=lambda row: (row["created_at"], row["trade_id"]), reverse=True)
        return [
            {key: value for key, value in row.items() if key != "owner_id"}
            for row in rows[offset:offset + limit]
        ]

    def insert_trade(self, owner_id, *, trade_id, symbol, payload, lock_token):
        if self.locks.get(owner_id) != lock_token:
            raise ValueError("PAPER_LEDGER_LOCK_LOST")
        if trade_id in self.trades:
            raise ValueError("duplicate trade id")
        now = int(self.clock())
        self.trades[trade_id] = {
            "owner_id": owner_id, "trade_id": trade_id, "status": "OPEN",
            "symbol": symbol, "trade": payload, "created_at": now, "updated_at": now,
        }
        return True

    def update_trade(self, owner_id, *, trade_id, payload, lock_token):
        if self.locks.get(owner_id) != lock_token:
            raise ValueError("PAPER_LEDGER_LOCK_LOST")
        row = self.trades.get(trade_id)
        if not row or row["owner_id"] != owner_id or row["status"] != "OPEN":
            return False
        row["status"] = "CLOSED"
        row["trade"] = payload
        row["updated_at"] = int(self.clock())
        return True


def open_args(symbol="NIFTY"):
    return {
        "symbol": symbol, "side": "CE", "entry_price": "100",
        "stop_price": "90", "target_price": "120",
        "lot_size": 10, "lots": 1, "entry_charges": "0",
        "exit_charges_estimate": "0", "slippage_per_unit": "0",
    }


class PaperTradingServiceTests(unittest.TestCase):
    def setUp(self):
        self.now = int(datetime(2026, 11, 23, 12, 0, tzinfo=IST).timestamp())
        self.store = FakePaperStore(lambda: self.now)
        self.store.save_settings(
            "owner-a", starting_capital="10000", reserve_amount="1000",
            max_trade_loss_amount="500", daily_loss_limit_amount="200",
        )
        self.service = PaperTradingService(self.store, "owner-a", clock=lambda: self.now)

    def test_trade_survives_service_recreation_and_is_in_snapshot(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.assertGreaterEqual(len(self.store.renewals), 3)
        restarted = PaperTradingService(self.store, "owner-a", clock=lambda: self.now)
        snapshot = restarted.snapshot()
        self.assertEqual(snapshot["mode"], "PAPER")
        self.assertFalse(snapshot["live_orders_enabled"])
        self.assertEqual(len(snapshot["trades"]), 1)
        self.assertEqual(snapshot["ledger"]["open_risk_exposure"], 100)

    def test_realized_loss_today_restricts_next_trade_after_rehydration(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.service.close_trade(trade_id="paper_trade_0001", exit_price="85")
        restarted = PaperTradingService(self.store, "owner-a", clock=lambda: self.now)
        with self.assertRaisesRegex(ValueError, "OWNER_DAILY_LOSS_LIMIT_REACHED"):
            restarted.open_trade(trade_id="paper_trade_0002", **open_args())

    def test_auto_exit_metadata_is_saved_with_closed_paper_trade(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.service.close_trade(
            trade_id="paper_trade_0001", exit_price="120",
            exit_reason="TARGET", market_price_observed_at=self.now,
        )
        record = self.store.trades["paper_trade_0001"]
        self.assertEqual(record["status"], "CLOSED")
        self.assertEqual(record["trade"]["exit_reason"], "TARGET")
        self.assertEqual(record["trade"]["market_price_observed_at"], self.now)
        self.assertEqual(record["trade"]["exit_price_source"], "INDstocks_option_chain")
        self.assertEqual(record["trade"]["close_args"]["exit_price"], "120")

    def test_owner_scope_hides_another_owners_trades(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.store.save_settings(
            "owner-b", starting_capital="5000", reserve_amount="500",
            max_trade_loss_amount="250", daily_loss_limit_amount="300",
        )
        other = PaperTradingService(self.store, "owner-b", clock=lambda: self.now)
        self.assertEqual(other.snapshot()["trades"], [])
        self.assertEqual(other.snapshot()["ledger"]["open_risk_exposure"], 0)

    def test_duplicate_trade_id_is_rejected_without_overwriting_original(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        with self.assertRaisesRegex(ValueError, "trade_id already exists"):
            self.service.open_trade(trade_id="paper_trade_0001", **open_args(symbol="BANKNIFTY"))
        self.assertEqual(self.store.trades["paper_trade_0001"]["symbol"], "NIFTY")

    def test_missing_owner_settings_blocks_trade_creation(self):
        other = PaperTradingService(self.store, "owner-without-settings", clock=lambda: self.now)
        with self.assertRaisesRegex(ValueError, "PAPER_SETTINGS_REQUIRED"):
            other.open_trade(trade_id="paper_trade_0002", **open_args())


    def test_other_owner_cannot_close_an_existing_trade(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.store.save_settings(
            "owner-b", starting_capital="5000", reserve_amount="500",
            max_trade_loss_amount="250", daily_loss_limit_amount="300",
        )
        other = PaperTradingService(self.store, "owner-b", clock=lambda: self.now)
        with self.assertRaisesRegex(ValueError, "paper position not found"):
            other.close_trade(trade_id="paper_trade_0001", exit_price="120")
        self.assertEqual(self.store.trades["paper_trade_0001"]["status"], "OPEN")

    def test_owner_lock_blocks_concurrent_mutation(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "existing-lock"))
        with self.assertRaisesRegex(ValueError, "PAPER_LEDGER_BUSY_TRY_AGAIN"):
            self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.assertEqual(self.store.trades, {})

    def test_lost_owner_lock_aborts_mutation_before_persisting_trade(self):
        self.store.fail_next_renew = True
        with self.assertRaisesRegex(ValueError, "PAPER_LEDGER_LOCK_LOST"):
            self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.assertEqual(self.store.trades, {})
        self.assertEqual(self.store.locks, {})

    def test_expired_lock_cannot_persist_open_trade(self):
        original_insert = self.store.insert_trade
        def replace_lock_then_insert(owner_id, **kwargs):
            self.store.locks[owner_id] = "new-owner-lock"
            return original_insert(owner_id, **kwargs)
        self.store.insert_trade = replace_lock_then_insert
        with self.assertRaisesRegex(ValueError, "PAPER_LEDGER_LOCK_LOST"):
            self.service.open_trade(trade_id="paper_trade_0003", **open_args())
        self.assertNotIn("paper_trade_0003", self.store.trades)
        self.assertEqual(self.store.locks.get("owner-a"), "new-owner-lock")

    def test_expired_lock_cannot_close_trade(self):
        self.service.open_trade(trade_id="paper_trade_0004", **open_args())
        original_update = self.store.update_trade
        def replace_lock_then_update(owner_id, **kwargs):
            self.store.locks[owner_id] = "new-owner-lock"
            return original_update(owner_id, **kwargs)
        self.store.update_trade = replace_lock_then_update
        with self.assertRaisesRegex(ValueError, "PAPER_LEDGER_LOCK_LOST"):
            self.service.close_trade(trade_id="paper_trade_0004", exit_price="120")
        self.assertEqual(self.store.trades["paper_trade_0004"]["status"], "OPEN")
        self.assertEqual(self.store.locks.get("owner-a"), "new-owner-lock")

    def test_snapshot_uses_and_releases_owner_lock(self):
        snapshot = self.service.snapshot()
        self.assertEqual(snapshot["mode"], "PAPER")
        self.assertEqual(self.store.locks, {})

    def test_snapshot_does_not_read_during_another_mutation(self):
        self.assertTrue(self.store.acquire_owner_lock("owner-a", "active-mutation"))
        with self.assertRaisesRegex(ValueError, "PAPER_LEDGER_BUSY_TRY_AGAIN"):
            self.service.snapshot()
        self.assertEqual(self.store.locks["owner-a"], "active-mutation")

    def test_daily_loss_window_resets_at_ist_midnight(self):
        self.service.open_trade(trade_id="paper_trade_0001", **open_args())
        self.service.close_trade(trade_id="paper_trade_0001", exit_price="85")
        self.now += 24 * 60 * 60
        next_day = PaperTradingService(self.store, "owner-a", clock=lambda: self.now)
        snapshot = next_day.snapshot()
        self.assertEqual(snapshot["ledger"]["realized_daily_pnl"], 0)
        self.assertEqual(snapshot["ledger"]["realized_pnl"], -150)
        next_day.open_trade(trade_id="paper_trade_0002", **open_args())



    def test_preview_trade_passes_without_persisting_a_position(self):
        result = self.service.preview_trade(**open_args())
        self.assertTrue(result["approved"])
        self.assertEqual(result["decision"], "RISK_CHECK_PASSED")
        self.assertTrue(result["preview_only"])
        self.assertFalse(result["live_orders_enabled"])
        self.assertEqual(result["risk"]["estimated_max_loss"], "100.00")
        self.assertEqual(self.store.trades, {})
        self.assertEqual(self.store.locks, {})

    def test_preview_trade_rejects_owner_trade_loss_limit_without_persisting(self):
        args = open_args()
        args["stop_price"] = "40"
        result = self.service.preview_trade(**args)
        self.assertFalse(result["approved"])
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT", result["blockers"])
        self.assertEqual(self.store.trades, {})
        self.assertEqual(self.store.locks, {})

    def test_preview_trade_rejects_position_exceeding_available_capital(self):
        args = open_args()
        args["entry_price"] = "1000"
        result = self.service.preview_trade(**args)
        self.assertFalse(result["approved"])
        self.assertIn("ONE_LOT_OR_POSITION_EXCEEDS_AVAILABLE_CAPITAL", result["blockers"])
        self.assertEqual(self.store.trades, {})

    def test_preview_trade_respects_existing_open_risk_and_daily_loss(self):
        self.service.open_trade(trade_id="paper_existing", **open_args())
        args = open_args()
        args["stop_price"] = "80"
        result = self.service.preview_trade(**args)
        self.assertFalse(result["approved"])
        self.assertIn("OWNER_DAILY_LOSS_LIMIT_REACHED", result["blockers"])
        self.assertEqual(len(self.store.trades), 1)

if __name__ == "__main__":
    unittest.main()
