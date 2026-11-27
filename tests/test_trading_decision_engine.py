import unittest

from trading.decision_engine import evaluate_paper_trade_approval


def valid_evidence():
    return {
        "evidence_version": 1,
        "evidence_source": "server_verified_pipeline",
        "contract_verified": True,
        "timeframe_alignment": True,
        "price_action_confirmed": True,
        "strategy_validated": True,
        "liquidity_passed": True,
        "risk_approved": True,
        "paper_mode": True,
        "live_orders_enabled": False,
        "market_data_status": "verified",
        "option_chain_status": "verified_complete",
        "oi_context_status": "verified",
        "oi_direction_aligned": True,
        "probability_status": "validated_current",
        "market_regime": "STRONG_BULLISH",
        "strategy": "TREND_PULLBACK",
        "data_age_seconds": 5,
        "max_data_age_seconds": 30,
        "calibrated_probability": 0.82,
        "minimum_probability": 0.75,
    }


class PaperTradeApprovalTests(unittest.TestCase):
    def test_complete_verified_evidence_is_approved(self):
        result = evaluate_paper_trade_approval(valid_evidence())
        self.assertEqual(result["decision"], "APPROVED")
        self.assertTrue(result["approved"])
        self.assertEqual(result["probability"], 0.82)
        self.assertFalse(result["live_orders_enabled"])

    def test_missing_evidence_defaults_to_no_trade(self):
        result = evaluate_paper_trade_approval({})
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertFalse(result["approved"])
        self.assertIsNone(result["probability"])
        self.assertIn("SERVER_EVIDENCE_SOURCE_UNVERIFIED", result["blockers"])

    def test_each_required_boolean_fails_closed(self):
        fields = (
            "contract_verified", "timeframe_alignment", "price_action_confirmed",
            "strategy_validated", "liquidity_passed", "risk_approved", "paper_mode",
        )
        for field in fields:
            with self.subTest(field=field):
                evidence = valid_evidence()
                evidence[field] = False
                self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_live_orders_can_never_be_enabled(self):
        evidence = valid_evidence()
        evidence["live_orders_enabled"] = True
        result = evaluate_paper_trade_approval(evidence)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("LIVE_ORDERS_MUST_REMAIN_DISABLED", result["blockers"])

    def test_stale_market_data_is_rejected(self):
        evidence = valid_evidence()
        evidence["data_age_seconds"] = 31
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_missing_option_chain_is_rejected(self):
        evidence = valid_evidence()
        evidence["option_chain_status"] = "partial"
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_missing_or_conflicting_oi_context_is_rejected(self):
        for field, value in (("oi_context_status", "unverified"), ("oi_direction_aligned", False)):
            with self.subTest(field=field):
                evidence = valid_evidence()
                evidence[field] = value
                self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_unvalidated_probability_is_rejected(self):
        evidence = valid_evidence()
        evidence["probability_status"] = "not_validated"
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_probability_below_owner_threshold_is_rejected(self):
        evidence = valid_evidence()
        evidence["calibrated_probability"] = 0.74
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_boolean_probability_and_nan_are_rejected(self):
        for value in (True, float("nan"), float("inf"), -0.1, 1.1):
            with self.subTest(value=value):
                evidence = valid_evidence()
                evidence["calibrated_probability"] = value
                self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"], "NO_TRADE")

    def test_browser_claimed_evidence_source_is_not_accepted(self):
        evidence = valid_evidence()
        evidence["evidence_source"] = "browser"
        result = evaluate_paper_trade_approval(evidence)
        self.assertEqual(result["decision"], "NO_TRADE")
        self.assertIn("SERVER_EVIDENCE_SOURCE_UNVERIFIED", result["blockers"])


if __name__ == "__main__":
    unittest.main()
