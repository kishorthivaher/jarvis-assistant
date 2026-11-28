import unittest

from trading.context_fusion import evaluate_combined_market_context


def strong_regime():
    return {
        "decision": "CONTEXT_CONFIRMED", "regime": "STRONG_BULLISH",
        "status": "verified", "evidence_source": "server_verified_provider_candles",
        "timeframe_alignment": True, "blockers": [],
        "timeframes": {
            "15m": {"status": "verified", "completed_candles": True,
                    "age_seconds": 60, "max_age_seconds": 1800},
            "5m": {"status": "verified", "completed_candles": True,
                   "age_seconds": 30, "max_age_seconds": 600},
        },
    }


def verified_oi():
    return {
        "status": "verified", "decision": "OI_SUPPORTS",
        "direction_aligned": True, "intended_direction": "LONG_CALL",
        "expected_contract_count": 20,
        "verified_quote_count": 20, "blockers": [],
    }


def verified_price_action(side="CE", underlying="NIFTY"):
    return {
        "status": "verified",
        "source": "indstocks_verified_active_contract",
        "read_only": True, "live_orders_enabled": False,
        "underlying": underlying, "expiry": "2026-12-03",
        "strike_price": 26000, "option_type": side,
        "trading_symbol": f"{underlying}26DEC0326000{side}",
        "security_id": "12345",
        "scrip_code": ("BFO_12345" if underlying == "SENSEX" else "NFO_12345"),
        "validation": {
            "decision": "PRICE_ACTION_CONFIRMED", "confirmed": True,
            "approval_granted": False, "pattern": "BULLISH_PREMIUM_BREAKOUT",
            "evidence": {"source": "server_supplied_option_premium_candles",
                        "timeframe_seconds": 300, "data_age_seconds": 30,
                        "max_age_seconds": 600},
        },
        "blockers": [],
    }


def verified_risk_context(pa=None):
    pa = pa or verified_price_action()
    return {
        "status": "verified", "approved": True,
        "decision": "RISK_CHECK_PASSED",
        "source": "jarvis_owner_paper_ledger_risk_engine",
        "preview_only": True, "mode": "PAPER", "live_orders_enabled": False,
        "underlying": pa["underlying"], "option_type": pa["option_type"],
        "trading_symbol": pa["trading_symbol"], "security_id": pa["security_id"],
        "risk": {"entry_cost": "1000.00", "estimated_max_loss": "100.00"},
        "blockers": [],
    }


def verified_liquidity(pa=None):
    pa = pa or verified_price_action()
    return {
        "status": "verified", "passed": True,
        "source": "indstocks_verified_option_chain_top_of_book",
        "underlying": pa["underlying"], "option_type": pa["option_type"],
        "trading_symbol": pa["trading_symbol"],
        "security_id": "12345", "spread_percent": 0.8,
        "read_only": True, "live_orders_enabled": False,
        "blockers": [],
    }


class CombinedMarketContextTests(unittest.TestCase):
    def evaluate(self, direction="LONG_CALL", pa=None, regime=None, oi=None, liquidity=None, risk=None):
        return evaluate_combined_market_context(
            regime or strong_regime(), oi or verified_oi(),
            intended_direction=direction, now_epoch=1000,
            price_action_context=pa, liquidity_context=liquidity, risk_context=risk,
        )

    def test_context_stays_no_trade_until_strategy_risk_and_probability_exist(self):
        result = self.evaluate()
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])
        self.assertIn("PRICE_ACTION_NOT_CONFIRMED", result["blockers"])
        self.assertIn("STRATEGY_NOT_VALIDATED", result["blockers"])
        self.assertIn("RISK_CHECK_NOT_APPROVED", result["blockers"])
        self.assertIn("PROBABILITY_NOT_VALIDATED", result["blockers"])

    def test_verified_ce_premium_price_action_is_fused_but_does_not_approve(self):
        result = self.evaluate(pa=verified_price_action())
        self.assertTrue(result["evidence_summary"]["price_action_confirmed"])
        self.assertTrue(result["evidence_summary"]["strategy_validated"])
        self.assertEqual(result["evidence_summary"]["strategy"]["strategy"], "MOMENTUM_BREAKOUT")
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])
        self.assertNotIn("STRATEGY_NOT_VALIDATED", result["blockers"])
        self.assertIn("RISK_CHECK_NOT_APPROVED", result["blockers"])
        self.assertIn("PROBABILITY_NOT_VALIDATED", result["blockers"])

    def test_verified_liquidity_is_fused_but_does_not_approve_trade(self):
        pa = verified_price_action()
        result = self.evaluate(pa=pa, liquidity=verified_liquidity(pa))
        self.assertTrue(result["evidence_summary"]["liquidity_verified"])
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("RISK_CHECK_NOT_APPROVED", result["blockers"])
        self.assertIn("PROBABILITY_NOT_VALIDATED", result["blockers"])

    def test_owner_risk_preview_is_fused_but_probability_still_blocks(self):
        pa = verified_price_action()
        result = self.evaluate(
            pa=pa, liquidity=verified_liquidity(pa),
            risk=verified_risk_context(pa),
        )
        self.assertTrue(result["evidence_summary"]["risk_approved"])
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("PROBABILITY_NOT_VALIDATED", result["blockers"])

    def test_risk_preview_for_another_option_contract_is_rejected(self):
        pa = verified_price_action()
        risk = verified_risk_context(pa)
        risk["security_id"] = "99999"
        result = self.evaluate(
            pa=pa, liquidity=verified_liquidity(pa), risk=risk,
        )
        self.assertFalse(result["evidence_summary"]["risk_approved"])
        self.assertIn("RISK_CHECK_NOT_APPROVED", result["blockers"])

    def test_liquidity_from_another_contract_is_rejected(self):
        pa = verified_price_action()
        liquidity = verified_liquidity(pa)
        liquidity["trading_symbol"] = "NIFTY26DEC25000PE"
        result = self.evaluate(pa=pa, liquidity=liquidity)
        self.assertFalse(result["evidence_summary"]["liquidity_verified"])
        self.assertIn("LIQUIDITY_CHECK_FAILED", result["blockers"])

    def test_put_direction_requires_pe_contract(self):
        regime = strong_regime()
        regime["regime"] = "STRONG_BEARISH"
        result = self.evaluate(
            direction="LONG_PUT", pa=verified_price_action(side="PE"), regime=regime,
        )
        self.assertTrue(result["evidence_summary"]["price_action_confirmed"])
        self.assertEqual(result["decision"], "NO_TRADE")

    def test_wrong_option_side_does_not_confirm_price_action(self):
        result = self.evaluate(pa=verified_price_action(side="PE"))
        self.assertFalse(result["evidence_summary"]["price_action_confirmed"])
        self.assertIn("PRICE_ACTION_NOT_CONFIRMED", result["blockers"])

    def test_unverified_contract_does_not_confirm_price_action(self):
        pa = verified_price_action()
        pa["status"] = "unverified"
        result = self.evaluate(pa=pa)
        self.assertFalse(result["evidence_summary"]["price_action_confirmed"])

    def test_wrong_segment_does_not_confirm_price_action(self):
        pa = verified_price_action()
        pa["scrip_code"] = "BFO_12345"
        result = self.evaluate(pa=pa)
        self.assertFalse(result["evidence_summary"]["price_action_confirmed"])

    def test_bearish_regime_cannot_support_long_call(self):
        regime = strong_regime()
        regime["regime"] = "STRONG_BEARISH"
        result = self.evaluate(regime=regime)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("TIMEFRAME_ALIGNMENT_NOT_CONFIRMED", result["blockers"])

    def test_incomplete_option_chain_fails_closed(self):
        oi = verified_oi()
        oi["verified_quote_count"] = 19
        result = self.evaluate(oi=oi)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("OPTION_CHAIN_INCOMPLETE", result["blockers"])

    def test_missing_regime_timeframe_age_fails_closed(self):
        regime = strong_regime()
        regime["timeframes"].pop("5m")
        result = self.evaluate(regime=regime)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("MARKET_DATA_STALE_OR_AGE_LIMIT_MISSING", result["blockers"])

    def test_invalid_direction_fails_closed(self):
        result = self.evaluate(direction="BUY")
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])


if __name__ == "__main__":
    unittest.main()
