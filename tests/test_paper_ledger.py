import unittest
from decimal import Decimal

from trading.paper.ledger import PaperTradingLedger


class PaperTradingLedgerTests(unittest.TestCase):
    def ledger(self, **kwargs):
        values = dict(
            starting_capital="50000", reserve_amount="7000",
            max_trade_loss_amount="1000", daily_loss_limit_amount="2500",
        )
        values.update(kwargs)
        return PaperTradingLedger(**values)

    def open_trade(self, ledger, **kwargs):
        values = dict(
            trade_id="paper-1", symbol="NIFTY26DEC25000CE", side="CE",
            entry_price="100", stop_price="95", target_price="112",
            lot_size=25, lots=1, entry_charges="10",
            exit_charges_estimate="10", slippage_per_unit="0.10",
        )
        values.update(kwargs)
        return ledger.open_position(**values)

    def test_uses_user_capital_and_reserve_amounts(self):
        state = self.ledger().snapshot()
        self.assertEqual(state["deployable_capital"], Decimal("43000.00"))
        self.assertEqual(state["reserve_amount"], Decimal("7000.00"))

    def test_opens_complete_lot_and_tracks_deployment(self):
        ledger = self.ledger()
        state = self.open_trade(ledger)
        self.assertEqual(state["deployed_capital"], Decimal("2512.50"))
        self.assertEqual(state["available_capital"], Decimal("40487.50"))
        self.assertEqual(state["positions"][0]["quantity"], 25)
        self.assertEqual(state["positions"][0]["status"], "OPEN")

    def test_rejects_unaffordable_position(self):
        with self.assertRaisesRegex(ValueError, "AVAILABLE_CAPITAL"):
            self.open_trade(self.ledger(starting_capital="2000", reserve_amount="500"))

    def test_rejects_position_over_user_trade_loss_limit(self):
        with self.assertRaisesRegex(ValueError, "OWNER_TRADE_LIMIT"):
            self.open_trade(self.ledger(max_trade_loss_amount="50"))

    def test_closes_and_calculates_net_pnl_once(self):
        ledger = self.ledger()
        self.open_trade(ledger)
        state = ledger.close_position(trade_id="paper-1", exit_price="112")
        self.assertEqual(state["realized_pnl"], Decimal("275.00"))
        self.assertEqual(state["positions"][0]["status"], "CLOSED")
        with self.assertRaisesRegex(ValueError, "already closed"):
            ledger.close_position(trade_id="paper-1", exit_price="110")

    def test_daily_loss_limit_blocks_new_entries_after_loss(self):
        ledger = self.ledger(daily_loss_limit_amount="100")
        self.open_trade(ledger, stop_price="99")
        ledger.close_position(trade_id="paper-1", exit_price="95")
        with self.assertRaisesRegex(ValueError, "DAILY_LOSS_LIMIT"):
            self.open_trade(ledger, trade_id="paper-2")

    def test_rejects_duplicate_trade_id_and_short_option_side(self):
        ledger = self.ledger()
        self.open_trade(ledger)
        with self.assertRaisesRegex(ValueError, "already exists"):
            self.open_trade(ledger)
        with self.assertRaisesRegex(ValueError, "CE and PE"):
            self.open_trade(ledger, trade_id="paper-2", side="SHORT")

    def test_aggregate_open_risk_cannot_exceed_daily_limit(self):
        ledger = self.ledger(daily_loss_limit_amount="75")
        self.open_trade(ledger, stop_price="99")
        with self.assertRaisesRegex(ValueError, "DAILY_LOSS_LIMIT"):
            self.open_trade(ledger, trade_id="paper-2", stop_price="99")

    def test_realized_loss_reduces_current_equity_and_available_capital(self):
        ledger = self.ledger()
        self.open_trade(ledger, stop_price="99")
        state = ledger.close_position(trade_id="paper-1", exit_price="95")
        self.assertEqual(state["current_equity"], Decimal("49850.00"))
        self.assertEqual(state["available_capital"], Decimal("42850.00"))

    def test_previous_day_close_changes_equity_not_current_day_loss(self):
        ledger = self.ledger()
        self.open_trade(ledger)
        state = ledger.close_position(
            trade_id="paper-1", exit_price="112",
            counts_toward_daily_limit=False,
        )
        self.assertEqual(state["realized_pnl"], Decimal("275.00"))
        self.assertEqual(state["realized_daily_pnl"], Decimal("0.00"))
        self.assertEqual(state["current_equity"], Decimal("50275.00"))

    def test_live_orders_are_always_disabled(self):
        self.assertFalse(self.ledger().snapshot()["live_orders_enabled"])


if __name__ == "__main__":
    unittest.main()
