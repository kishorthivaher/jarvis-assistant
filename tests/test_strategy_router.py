import unittest

from trading.strategy_router import validate_momentum_breakout_strategy


def regime():
    return {
        "status": "verified",
        "evidence_source": "server_verified_provider_candles",
        "regime": "STRONG_BULLISH",
        "timeframe_alignment": True,
        "timeframes": {
            "15m": {"status": "verified", "completed_candles": True,
                    "age_seconds": 60, "max_age_seconds": 1800},
            "5m": {"status": "verified", "completed_candles": True,
                   "age_seconds": 30, "max_age_seconds": 600},
        },
    }


def oi(direction="LONG_CALL"):
    return {
        "status": "verified", "decision": "OI_SUPPORTS",
        "direction_aligned": True, "intended_direction": direction,
        "expected_contract_count": 20, "verified_quote_count": 20,
    }


def price_action(side="CE", underlying="NIFTY"):
    return {
        "status": "verified", "source": "indstocks_verified_active_contract",
        "read_only": True, "live_orders_enabled": False,
        "underlying": underlying, "option_type": side,
        "expiry": "2026-12-03", "strike_price": 26000,
        "trading_symbol": f"{underlying}26DEC0326000{side}",
        "scrip_code": "BFO_12345" if underlying == "SENSEX" else "NFO_12345",
        "validation": {
            "decision": "PRICE_ACTION_CONFIRMED", "confirmed": True,
            "approval_granted": False, "pattern": "BULLISH_PREMIUM_BREAKOUT",
            "evidence": {"source": "server_supplied_option_premium_candles",
                         "timeframe_seconds": 300, "data_age_seconds": 30,
                         "max_age_seconds": 600},
        },
    }


class StrategyRouterTests(unittest.TestCase):
    def evaluate(self, regime_context=None, oi_context=None, pa_context=None,
                 direction="LONG_CALL"):
        return validate_momentum_breakout_strategy(
            regime_context if regime_context is not None else regime(),
            oi_context if oi_context is not None else oi(),
            pa_context if pa_context is not None else price_action(),
            intended_direction=direction, now_epoch=1000,
        )

    def test_verified_aligned_evidence_validates_only_momentum_breakout(self):
        result = self.evaluate()
        self.assertTrue(result["validated"])
        self.assertEqual(result["strategy"], "MOMENTUM_BREAKOUT")
        self.assertFalse(result["approval_granted"])
        self.assertFalse(result["live_orders_enabled"])

    def test_bearish_regime_does_not_validate_call(self):
        context = regime()
        context["regime"] = "STRONG_BEARISH"
        result = self.evaluate(regime_context=context)
        self.assertFalse(result["validated"])
        self.assertIn("STRATEGY_REGIME_NOT_VERIFIED_OR_NOT_ALIGNED", result["blockers"])

    def test_put_requires_bearish_regime_and_pe(self):
        context = regime()
        context["regime"] = "STRONG_BEARISH"
        result = self.evaluate(regime_context=context, oi_context=oi("LONG_PUT"),
                               pa_context=price_action("PE"), direction="LONG_PUT")
        self.assertTrue(result["validated"])

    def test_incomplete_oi_blocks_strategy(self):
        context = oi()
        context["verified_quote_count"] = 19
        result = self.evaluate(oi_context=context)
        self.assertFalse(result["validated"])
        self.assertIn("STRATEGY_OPTION_CHAIN_OI_NOT_COMPLETE_AND_ALIGNED", result["blockers"])

    def test_stale_timeframe_blocks_strategy(self):
        context = regime()
        context["timeframes"]["5m"]["age_seconds"] = 700
        result = self.evaluate(regime_context=context)
        self.assertFalse(result["validated"])
        self.assertIn("STRATEGY_5M_EVIDENCE_STALE_OR_INVALID", result["blockers"])

    def test_untrusted_client_price_action_blocks_strategy(self):
        context = price_action()
        context["source"] = "browser"
        result = self.evaluate(pa_context=context)
        self.assertFalse(result["validated"])

    def test_wrong_exchange_segment_blocks_sensex(self):
        context = price_action("CE", "SENSEX")
        context["scrip_code"] = "NFO_12345"
        result = self.evaluate(pa_context=context)
        self.assertFalse(result["validated"])

    def test_invalid_direction_fails_closed(self):
        result = self.evaluate(direction="BUY")
        self.assertFalse(result["validated"])
        self.assertIn("STRATEGY_DIRECTION_INVALID", result["blockers"])


if __name__ == "__main__":
    unittest.main()
