import unittest
from trading.option_chain_snapshot import evaluate_provider_option_chain


def contracts():
    return [
        {"trading_symbol":"NIFTY100CE","expiry":"2026-12-03","strike_price":100,"option_type":"CE"},
        {"trading_symbol":"NIFTY100PE","expiry":"2026-12-03","strike_price":100,"option_type":"PE"},
    ]


def chain(now=1000):
    return {"strikes":{"100":{
        "ce":{"open_interest":1000,"oi_change":-100,"timestamp":now},
        "pe":{"open_interest":1400,"oi_change":150,"timestamp":now},
    }}}


class ProviderOptionChainSnapshotTests(unittest.TestCase):
    def test_complete_fresh_chain_can_verify_bullish_oi(self):
        result=evaluate_provider_option_chain(contracts(),chain(),intended_direction="LONG_CALL",now_epoch=1000)
        self.assertEqual(result["status"],"verified")
        self.assertEqual(result["decision"],"OI_SUPPORTS")
        self.assertEqual(result["expected_contract_count"],2)
        self.assertEqual(result["verified_quote_count"],2)

    def test_missing_contract_quote_fails_closed(self):
        payload=chain()
        payload["strikes"]["100"].pop("pe")
        result=evaluate_provider_option_chain(contracts(),payload,intended_direction="LONG_CALL",now_epoch=1000)
        self.assertEqual(result["decision"],"NO_TRADE")
        self.assertIn("CONTRACT_1_QUOTE_MISSING",result["blockers"])

    def test_missing_provider_timestamp_fails_closed(self):
        payload=chain()
        del payload["strikes"]["100"]["ce"]["timestamp"]
        result=evaluate_provider_option_chain(contracts(),payload,intended_direction="LONG_CALL",now_epoch=1000)
        self.assertEqual(result["decision"],"NO_TRADE")
        self.assertTrue(any("TIMESTAMP_MISSING" in x for x in result["blockers"]))

    def test_stale_or_future_quote_fails_closed(self):
        for timestamp in (800,1001):
            result=evaluate_provider_option_chain(contracts(),chain(timestamp),intended_direction="LONG_CALL",now_epoch=1000,max_quote_age_seconds=120)
            self.assertEqual(result["decision"],"NO_TRADE")

    def test_misaligned_oi_does_not_confirm(self):
        payload=chain()
        payload["strikes"]["100"]["ce"]["oi_change"]=100
        result=evaluate_provider_option_chain(contracts(),payload,intended_direction="LONG_CALL",now_epoch=1000)
        self.assertEqual(result["status"],"verified")
        self.assertEqual(result["decision"],"NO_TRADE")

    def test_missing_contract_universe_fails_closed(self):
        result=evaluate_provider_option_chain([],chain(),intended_direction="LONG_CALL",now_epoch=1000)
        self.assertEqual(result["decision"],"NO_TRADE")

    def test_provider_strike_universe_accepts_numeric_strings_and_ignores_invalid_rows(self):
        from trading.option_chain_snapshot import provider_strike_universe
        rows = [
            {"expiry":"2026-12-03","option_type":"CE","strike_price":"25100"},
            {"expiry":"2026-12-03","option_type":"PE","strike_price":25100},
            {"expiry":"2026-12-03","option_type":"CE","strike_price":"bad"},
            {"expiry":"2026-12-10","option_type":"CE","strike_price":"25200"},
            {"expiry":"2026-12-03","option_type":"XX","strike_price":"25300"},
        ]
        self.assertEqual(provider_strike_universe(rows, "2026-12-03"), {25100.0})


if __name__=="__main__":
    unittest.main()
