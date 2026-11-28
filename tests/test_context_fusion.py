import unittest

from trading.context_fusion import evaluate_combined_market_context


def strong_regime():
    return {
        "decision": "CONTEXT_CONFIRMED",
        "regime": "STRONG_BULLISH",
        "status": "verified",
        "timeframe_alignment": True,
        "blockers": [],
        "timeframes": {
            "15m": {"age_seconds": 60, "max_age_seconds": 1800},
            "5m": {"age_seconds": 30, "max_age_seconds": 600},
        },
    }


def verified_oi():
    return {
        "status": "verified",
        "decision": "OI_SUPPORTS",
        "direction_aligned": True,
        "expected_contract_count": 20,
        "verified_quote_count": 20,
        "blockers": [],
    }


class CombinedMarketContextTests(unittest.TestCase):
    def test_context_stays_no_trade_until_price_action_strategy_risk_and_probability_exist(self):
        result = evaluate_combined_market_context(
            strong_regime(), verified_oi(),
            intended_direction="LONG_CALL", now_epoch=1000,
        )
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])
        self.assertIn("PRICE_ACTION_NOT_CONFIRMED", result["blockers"])
        self.assertIn("STRATEGY_NOT_VALIDATED", result["blockers"])
        self.assertIn("RISK_CHECK_NOT_APPROVED", result["blockers"])
        self.assertIn("PROBABILITY_NOT_VALIDATED", result["blockers"])

    def test_bearish_regime_cannot_support_long_call(self):
        regime = strong_regime()
        regime["regime"] = "STRONG_BEARISH"
        result = evaluate_combined_market_context(
            regime, verified_oi(), intended_direction="LONG_CALL", now_epoch=1000,
        )
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("TIMEFRAME_ALIGNMENT_NOT_CONFIRMED", result["blockers"])

    def test_incomplete_option_chain_fails_closed(self):
        oi = verified_oi()
        oi["verified_quote_count"] = 19
        result = evaluate_combined_market_context(
            strong_regime(), oi, intended_direction="LONG_CALL", now_epoch=1000,
        )
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("OPTION_CHAIN_INCOMPLETE", result["blockers"])

    def test_missing_regime_timeframe_age_fails_closed(self):
        regime = strong_regime()
        regime["timeframes"].pop("5m")
        result = evaluate_combined_market_context(
            regime, verified_oi(), intended_direction="LONG_CALL", now_epoch=1000,
        )
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("MARKET_DATA_STALE_OR_AGE_LIMIT_MISSING", result["blockers"])

    def test_invalid_direction_fails_closed(self):
        result = evaluate_combined_market_context(
            strong_regime(), verified_oi(),
            intended_direction="BUY", now_epoch=1000,
        )
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])


if __name__ == "__main__":
    unittest.main()
