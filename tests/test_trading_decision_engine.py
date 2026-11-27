import unittest
from trading.decision_engine import evaluate_paper_trade_approval

def valid_evidence():
    return {
        "evidence_version":1,"evidence_source":"server_verified_pipeline",
        "contract_verified":True,"timeframe_alignment":True,"price_action_confirmed":True,
        "strategy_validated":True,"liquidity_passed":True,"risk_approved":True,"paper_mode":True,
        "live_orders_enabled":False,"market_data_status":"verified",
        "option_chain_status":"verified_complete","oi_context_status":"verified",
        "oi_direction_aligned":True,"probability_status":"validated_current",
        "market_regime":"STRONG_BULLISH","regime_status":"verified",
        "strategy":"TREND_PULLBACK","data_age_seconds":5,"max_data_age_seconds":30,
        "calibrated_probability":0.82,"minimum_probability":0.75,
    }

class PaperTradeApprovalTests(unittest.TestCase):
    def test_complete_verified_directional_evidence_is_approved(self):
        r=evaluate_paper_trade_approval(valid_evidence())
        self.assertEqual(r["decision"],"APPROVED")
        self.assertEqual(r["probability"],0.82)
        self.assertFalse(r["live_orders_enabled"])
    def test_missing_evidence_defaults_to_no_trade(self):
        r=evaluate_paper_trade_approval({})
        self.assertEqual(r["decision"],"NO_TRADE")
        self.assertIsNone(r["probability"])
    def test_required_booleans_fail_closed(self):
        for field in ("contract_verified","timeframe_alignment","price_action_confirmed",
                      "strategy_validated","liquidity_passed","risk_approved","paper_mode"):
            evidence=valid_evidence(); evidence[field]=False
            self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_live_orders_never_enabled(self):
        evidence=valid_evidence(); evidence["live_orders_enabled"]=True
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_stale_market_data_rejected(self):
        evidence=valid_evidence(); evidence["data_age_seconds"]=31
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_incomplete_option_chain_rejected(self):
        evidence=valid_evidence(); evidence["option_chain_status"]="partial"
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_missing_or_conflicting_oi_rejected(self):
        for field,value in (("oi_context_status","unverified"),("oi_direction_aligned",False)):
            evidence=valid_evidence(); evidence[field]=value
            self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_unvalidated_or_low_probability_rejected(self):
        for field,value in (("probability_status","not_validated"),("calibrated_probability",0.74)):
            evidence=valid_evidence(); evidence[field]=value
            self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_sideways_high_volatility_and_unverified_regime_rejected(self):
        for field,value in (("market_regime","SIDEWAYS"),("market_regime","HIGH_VOLATILITY"),
                            ("regime_status","unverified")):
            evidence=valid_evidence(); evidence[field]=value
            self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")
    def test_browser_claimed_evidence_rejected(self):
        evidence=valid_evidence(); evidence["evidence_source"]="browser"
        self.assertEqual(evaluate_paper_trade_approval(evidence)["decision"],"NO_TRADE")

if __name__=="__main__":
    unittest.main()
