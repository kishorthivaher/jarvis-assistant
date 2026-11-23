import unittest
from decimal import Decimal

from trading.paper.risk import evaluate_long_option_candidate


class PaperRiskTests(unittest.TestCase):
    def candidate(self, **overrides):
        values = dict(
            entry_price="100", stop_price="95", target_price="112",
            lot_size=25, starting_capital="50000", reserve_amount="7000",
            max_trade_loss_amount="1000", daily_loss_limit_amount="2500",
            estimated_entry_charges="10", estimated_exit_charges="10",
            slippage_per_unit="0.10",
        )
        values.update(overrides)
        return evaluate_long_option_candidate(**values)

    def test_uses_owner_entered_capital_and_reserve_amounts(self):
        result = self.candidate()
        self.assertEqual(result["starting_capital"], Decimal("50000.00"))
        self.assertEqual(result["reserve_amount"], Decimal("7000.00"))
        self.assertEqual(result["deployable_capital"], Decimal("43000.00"))
        self.assertEqual(result["estimated_one_lot_capital_required"], Decimal("2512.50"))

    def test_rejects_lot_above_owner_defined_deployable_amount(self):
        result = self.candidate(entry_price="1800", stop_price="1795", target_price="1812", lot_size=25)
        self.assertIn("ONE_LOT_EXCEEDS_DEPLOYABLE_CAPITAL", result["reasons"])

    def test_uses_owner_defined_maximum_trade_loss(self):
        result = self.candidate(max_trade_loss_amount="100")
        self.assertIn("MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT", result["reasons"])

    def test_uses_owner_defined_daily_loss_limit(self):
        result = self.candidate(daily_loss_limit_amount="300", realized_daily_pnl="-300")
        self.assertIn("OWNER_DAILY_LOSS_LIMIT_REACHED", result["reasons"])

    def test_rejects_when_remaining_daily_loss_budget_is_insufficient(self):
        result = self.candidate(daily_loss_limit_amount="400", realized_daily_pnl="-350")
        self.assertIn("STOP_LOSS_EXCEEDS_REMAINING_OWNER_DAILY_LIMIT", result["reasons"])

    def test_uses_lower_broker_funds_if_provided(self):
        result = self.candidate(available_funds="2000")
        self.assertEqual(result["deployable_capital"], Decimal("2000.00"))
        self.assertIn("ONE_LOT_EXCEEDS_DEPLOYABLE_CAPITAL", result["reasons"])
        self.assertTrue(result["broker_funds_verified"])

    def test_never_marks_live_orders_enabled(self):
        self.assertFalse(self.candidate()["live_orders_enabled"])

    def test_rejects_invalid_amounts_and_prices(self):
        with self.assertRaises(ValueError):
            self.candidate(reserve_amount="50001")
        with self.assertRaises(ValueError):
            self.candidate(max_trade_loss_amount="0")
        with self.assertRaises(ValueError):
            self.candidate(stop_price="100")
        with self.assertRaises(ValueError):
            self.candidate(estimated_entry_charges="-1")
        with self.assertRaises(ValueError):
            self.candidate(lot_size=0)


if __name__ == "__main__":
    unittest.main()
