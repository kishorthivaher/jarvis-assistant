"""Backend risk-guard tests for the long-option paper ledger.

Run locally with: python -m unittest discover -s tests -p test_paper_trading_ledger.py
These tests use no broker credentials, network calls, or real orders.
"""
import unittest
from decimal import Decimal

from trading.paper.ledger import PaperTradingLedger


def make_ledger(
    *,
    capital="10000",
    reserve="1000",
    max_trade_loss="500",
    daily_loss_limit="700",
):
    return PaperTradingLedger(
        starting_capital=capital,
        reserve_amount=reserve,
        max_trade_loss_amount=max_trade_loss,
        daily_loss_limit_amount=daily_loss_limit,
    )


def open_args(*, trade_id="paper_test_0001", entry="100", stop="90",
              target="120", lot_size=10, lots=1, **overrides):
    args = {
        "trade_id": trade_id,
        "symbol": "NIFTY",
        "side": "CE",
        "entry_price": entry,
        "stop_price": stop,
        "target_price": target,
        "lot_size": lot_size,
        "lots": lots,
        "entry_charges": "0",
        "exit_charges_estimate": "0",
        "slippage_per_unit": "0",
    }
    args.update(overrides)
    return args


class PaperTradingLedgerRiskTests(unittest.TestCase):
    def test_rejects_trade_when_estimated_stop_loss_exceeds_owner_limit(self):
        ledger = make_ledger(max_trade_loss="99")
        with self.assertRaisesRegex(ValueError, "MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT"):
            ledger.open_position(**open_args())  # (100 - 90) * 10 = 100

    def test_rejects_position_that_would_consume_protected_reserve(self):
        ledger = make_ledger(capital="1000", reserve="900", max_trade_loss="500")
        with self.assertRaisesRegex(ValueError, "ONE_LOT_OR_POSITION_EXCEEDS_AVAILABLE_CAPITAL"):
            ledger.open_position(**open_args(entry="20", stop="19", target="25"))

    def test_rejects_combined_open_risk_above_daily_loss_limit(self):
        ledger = make_ledger(max_trade_loss="500", daily_loss_limit="150")
        ledger.open_position(**open_args(trade_id="paper_test_0001", stop="90"))
        with self.assertRaisesRegex(ValueError, "OWNER_DAILY_LOSS_LIMIT_REACHED"):
            ledger.open_position(**open_args(
                trade_id="paper_test_0002", stop="90", entry="100",
            ))

    def test_realized_daily_loss_reduces_remaining_daily_risk(self):
        ledger = make_ledger(max_trade_loss="500", daily_loss_limit="150")
        ledger.open_position(**open_args(trade_id="paper_test_0001", stop="90"))
        ledger.close_position(trade_id="paper_test_0001", exit_price="85")
        # A 150 INR realized loss exhausts the daily loss allowance.
        self.assertEqual(ledger.realized_daily_pnl, Decimal("-150"))
        with self.assertRaisesRegex(ValueError, "OWNER_DAILY_LOSS_LIMIT_REACHED"):
            ledger.open_position(**open_args(trade_id="paper_test_0002"))

    def test_rejects_short_option_side_and_invalid_price_geometry(self):
        ledger = make_ledger()
        with self.assertRaisesRegex(ValueError, "only CE and PE"):
            ledger.open_position(**open_args(side="SHORT"))
        with self.assertRaisesRegex(ValueError, "invalid long-option"):
            ledger.open_position(**open_args(
                trade_id="paper_test_0002", stop="100",
            ))

    def test_rejects_non_finite_and_extreme_amounts_and_boolean_lot_counts(self):
        with self.assertRaisesRegex(ValueError, "must be finite"):
            make_ledger(capital="NaN")
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            make_ledger(capital="1e999999999")
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            make_ledger(capital="1234567890123456789")
        self.assertEqual(make_ledger(capital="999999999999999999").starting_capital, Decimal("999999999999999999"))
        ledger = make_ledger()
        with self.assertRaisesRegex(ValueError, "supported numeric range"):
            ledger.open_position(**open_args(entry="1e999999999"))
        with self.assertRaisesRegex(ValueError, "lots must be an integer"):
            ledger.open_position(**open_args(lots=True))
        with self.assertRaisesRegex(ValueError, "total paper quantity"):
            ledger.open_position(**open_args(lot_size=1000, lots=1001))
        with self.assertRaisesRegex(ValueError, "lots must be an integer"):
            ledger.open_position(**open_args(lots=100001))

    def test_trade_limit_includes_entry_exit_charges_and_round_trip_slippage(self):
        ledger = make_ledger(max_trade_loss="120")
        with self.assertRaisesRegex(ValueError, "MAX_STOP_LOSS_EXCEEDS_OWNER_TRADE_LIMIT"):
            ledger.open_position(**open_args(
                entry_charges="5", exit_charges_estimate="5",
                slippage_per_unit="1",
            ))
        # Stop risk = 100 price loss + 5 + 5 charges + 20 round-trip slippage.
        ledger = make_ledger(max_trade_loss="130")
        ledger.open_position(**open_args(
            entry_charges="5", exit_charges_estimate="5",
            slippage_per_unit="1",
        ))
        self.assertEqual(ledger.open_risk_exposure, Decimal("130"))

    def test_realized_loss_reduces_remaining_open_risk_allowance(self):
        ledger = make_ledger(max_trade_loss="500", daily_loss_limit="200")
        ledger.open_position(**open_args(trade_id="paper_test_0001"))
        ledger.close_position(trade_id="paper_test_0001", exit_price="95")
        # Realized loss is 50, leaving 150 for additional open stop risk.
        ledger.open_position(**open_args(trade_id="paper_test_0002"))
        with self.assertRaisesRegex(ValueError, "OWNER_DAILY_LOSS_LIMIT_REACHED"):
            ledger.open_position(**open_args(trade_id="paper_test_0003"))

    def test_snapshot_explicitly_disables_live_orders(self):
        snapshot = make_ledger().snapshot()
        self.assertEqual(snapshot["mode"], "PAPER")
        self.assertIs(snapshot["live_orders_enabled"], False)


if __name__ == "__main__":
    unittest.main()
