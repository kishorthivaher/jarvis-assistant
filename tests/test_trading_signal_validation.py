import unittest

from trading.signal_validation import (
    calculate_dynamic_option_stop,
    consecutive_side_stoplosses,
    option_chain_context,
    validate_oi_alignment,
    validate_option_conditions,
    validate_complete_setup,
    validate_feed,
)


class SignalValidationTests(unittest.TestCase):
    def test_option_chain_aggregates_oi_and_walls(self):
        result = option_chain_context({
            "25000": {"ce": {"oi": 100, "oi_change": 10}, "pe": {"oi": 200, "oi_change": 20}},
            "25100": {"ce": {"oi": 300, "oi_change": 30}, "pe": {"oi": 50, "oi_change": -5}},
        })
        self.assertTrue(result["complete"])
        self.assertEqual(result["pcr"], 0.625)
        self.assertEqual(result["resistance_walls"][0]["strike"], 25100)
        self.assertEqual(result["support_walls"][0]["strike"], 25000)

    def test_ce_is_blocked_by_nearby_building_resistance_wall(self):
        chain = {
            "complete": True,
            "resistance_walls": [{"strike": 25050, "oi": 1000, "oi_change": 100}],
            "support_walls": [],
        }
        result = validate_oi_alignment(chain, spot_price=25000, side="CE")
        self.assertFalse(result["valid"])
        self.assertEqual(result["reason"], "CE_OPPOSING_RESISTANCE_WALL")

    def test_feed_requires_provider_timestamp(self):
        self.assertEqual(validate_feed({"complete": True})[1], "PROVIDER_TIMESTAMP_MISSING")
        self.assertEqual(validate_feed({"complete": True, "provider_timestamp": 100}, now=200)[1],
                         "STALE_MARKET_DATA")

    def test_spot_feed_timestamp_is_required_when_requested(self):
        ok, reason = validate_feed({
            "complete": True, "provider_timestamp": 100,
            "require_spot_timestamp": True,
        }, now=100)
        self.assertFalse(ok)
        self.assertEqual(reason, "SPOT_PROVIDER_TIMESTAMP_MISSING")

    def test_iv_crush_blocks_long_option_setup(self):
        result = validate_option_conditions(
            iv=18, iv_percentile=50, iv_change_pct=-7,
            theta=-1, premium=100, expiry_minutes=240, spread_pct=1,
            premium_candle_timestamp=100, now=100,
        )
        self.assertFalse(result["valid"])
        self.assertIn("IV_CRUSH_RISK", result["reasons"])

    def test_dynamic_stop_uses_premium_atr_and_spread(self):
        self.assertEqual(calculate_dynamic_option_stop(
            entry_premium=100, premium_atr=5, atr_multiplier=1.5,
            bid=99, ask=101,
        ), 92.5)

    def test_cooldown_is_side_specific_and_consecutive(self):
        rows = [
            {"side": "CE", "exit_reason": "STOP_LOSS", "closed_at": 3},
            {"side": "PE", "exit_reason": "STOP_LOSS", "closed_at": 2},
            {"side": "CE", "exit_reason": "STOP_LOSS", "closed_at": 1},
        ]
        self.assertEqual(consecutive_side_stoplosses(rows, "CE"), 2)
        self.assertEqual(consecutive_side_stoplosses(rows, "PE"), 1)

    def test_missing_context_never_validates_or_sets_probability(self):
        result = validate_complete_setup(
            feed=None, option_chain=None, candles=None, vwap=None,
            previous_day_high=None, previous_day_low=None,
            direction="BULLISH", option_conditions=None, side="CE",
        )
        self.assertFalse(result["valid"])
        self.assertIsNone(result["probability"])
        self.assertEqual(result["probability_status"], "unvalidated")


if __name__ == "__main__":
    unittest.main()
