import unittest
from unittest.mock import Mock

from trading.option_contract_candles import (
    OptionContractCandleError,
    fetch_active_option_premium_candles,
)


class ActiveOptionPremiumCandleTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.search_option_contracts.return_value = [{
            "expiry": "2026-12-03",
            "strike_price": "26000",
            "option_type": "CE",
            "security_id": "12345",
            "trading_symbol": "NIFTY26DEC0326000CE",
        }]
        self.client.get_historical_candles.return_value = {
            "candles": {"NFO_12345": [{"timestamp": 1, "open": 100, "high": 102,
                                        "low": 99, "close": 101, "volume": 50}]}
        }

    def call(self, **overrides):
        args = {
            "underlying": "NIFTY", "expiry": "2026-12-03",
            "strike_price": 26000, "option_type": "CE",
            "start_time": 1000, "end_time": 2000,
        }
        args.update(overrides)
        return fetch_active_option_premium_candles(self.client, **args)

    def test_discovers_exact_contract_and_fetches_nfo_candles(self):
        result = self.call()
        self.client.search_option_contracts.assert_called_once_with(
            "NIFTY", option_type="CE", expiry="2026-12-03",
            page_size=100, max_pages=100,
        )
        self.client.get_historical_candles.assert_called_once_with(
            interval="5minute", scrip_codes=["NFO_12345"],
            start_time=1000, end_time=2000,
        )
        self.assertEqual(result["trading_symbol"], "NIFTY26DEC0326000CE")
        self.assertEqual(result["security_id"], "12345")
        self.assertTrue(result["read_only"])
        self.assertFalse(result["live_orders_enabled"])

    def test_sensex_uses_bfo_prefix(self):
        contract = {
            "expiry": "2026-12-03", "strike_price": 80000,
            "option_type": "PE", "security_id": "9876",
            "trading_symbol": "SENSEX26DEC0380000PE",
        }
        self.client.get_historical_candles.return_value = {
            "candles": {"BFO_9876": [{"timestamp": 1}]}
        }
        result = self.call(underlying="SENSEX", strike_price=80000,
                           option_type="PE", contract=contract)
        self.client.get_historical_candles.assert_called_once_with(
            interval="5minute", scrip_codes=["BFO_9876"],
            start_time=1000, end_time=2000,
        )
        self.assertEqual(result["scrip_code"], "BFO_9876")

    def test_banknifty_uses_nfo_prefix(self):
        contract = {
            "expiry": "2026-12-03", "strike_price": 60000,
            "option_type": "PE", "security_id": "77",
            "trading_symbol": "BANKNIFTY26DEC0360000PE",
        }
        self.client.get_historical_candles.return_value = {
            "candles": {"NFO_77": [{"timestamp": 1}]}
        }
        result = self.call(underlying="BANKNIFTY", strike_price=60000,
                           option_type="PE", contract=contract)
        self.assertEqual(result["scrip_code"], "NFO_77")

    def test_duplicate_or_missing_contract_fails_closed(self):
        self.client.search_option_contracts.return_value = []
        with self.assertRaises(OptionContractCandleError):
            self.call()
        self.client.get_historical_candles.assert_not_called()

    def test_identity_mismatch_fails_before_historical_request(self):
        bad = dict(self.client.search_option_contracts.return_value[0])
        bad["security_id"] = "bad-id"
        with self.assertRaises(OptionContractCandleError):
            self.call(contract=bad)
        self.client.get_historical_candles.assert_not_called()

    def test_wrong_symbol_underlying_fails(self):
        bad = dict(self.client.search_option_contracts.return_value[0])
        bad["trading_symbol"] = "BANKNIFTY26DEC0326000CE"
        with self.assertRaises(OptionContractCandleError):
            self.call(contract=bad)

    def test_empty_candles_fail_closed(self):
        self.client.get_historical_candles.return_value = {"candles": {"NFO_12345": []}}
        with self.assertRaises(OptionContractCandleError):
            self.call()

    def test_non_unique_contract_fails_closed(self):
        self.client.search_option_contracts.return_value *= 2
        with self.assertRaises(OptionContractCandleError):
            self.call()


class ExpiredOptionPremiumCandleTests(unittest.TestCase):
    def setUp(self):
        self.client = Mock()
        self.client.get_expired_option_contracts.return_value = [{
            "underlying": "NIFTY", "expiry": "2026-10-29",
            "strike_price": 26000, "option_type": "CE",
            "trading_symbol": "NIFTY26OCT2926000CE", "lot_size": 65,
        }]
        self.client.get_expired_contract_candles.return_value = {
            "candles": {"NIFTY26OCT2926000CE": [{
                "timestamp": 1793251200, "open": 100, "high": 102,
                "low": 99, "close": 101, "volume": 50,
            }]}
        }

    def call(self, **overrides):
        from trading.option_contract_candles import fetch_expired_option_premium_candles
        args = {
            "underlying": "NIFTY", "expiry": "2026-10-29",
            "strike_price": 26000, "option_type": "CE",
            "start_time": 1793250000000, "end_time": 1793253000000,
        }
        args.update(overrides)
        return fetch_expired_option_premium_candles(self.client, **args)

    def test_fetches_exact_expired_contract_and_verified_lot_size(self):
        result = self.call()
        self.client.get_expired_option_contracts.assert_called_once_with(
            "NIFTY", "2026-10-29"
        )
        self.client.get_expired_contract_candles.assert_called_once_with(
            interval="5minute", trading_symbols=["NIFTY26OCT2926000CE"],
            start_time=1793250000000, end_time=1793253000000, segment="NFO",
        )
        self.assertEqual(result["lot_size"], 65)
        self.assertEqual(result["source"], "indstocks_verified_expired_contract")
        self.assertTrue(result["read_only"])
        self.assertFalse(result["live_orders_enabled"])

    def test_sensex_uses_bfo_segment(self):
        self.client.get_expired_option_contracts.return_value = [{
            "underlying": "SENSEX", "expiry": "2026-10-29",
            "strike_price": 80000, "option_type": "PE",
            "trading_symbol": "SENSEX26OCT2980000PE", "lot_size": 20,
        }]
        self.client.get_expired_contract_candles.return_value = {
            "candles": {"SENSEX26OCT2980000PE": [{"timestamp": 1}]}
        }
        result = self.call(underlying="SENSEX", strike_price=80000, option_type="PE")
        self.assertEqual(result["lot_size"], 20)
        self.client.get_expired_contract_candles.assert_called_once()
        self.assertEqual(
            self.client.get_expired_contract_candles.call_args.kwargs["segment"], "BFO"
        )

    def test_non_unique_or_missing_expired_contract_fails_closed(self):
        self.client.get_expired_option_contracts.return_value = []
        with self.assertRaises(OptionContractCandleError):
            self.call()
        self.client.get_expired_contract_candles.assert_not_called()

    def test_expired_contract_identity_mismatch_fails_closed(self):
        self.client.get_expired_option_contracts.return_value[0]["trading_symbol"] = (
            "BANKNIFTY26OCT2926000CE"
        )
        with self.assertRaises(OptionContractCandleError):
            self.call()
        self.client.get_expired_contract_candles.assert_not_called()

    def test_empty_expired_candles_fail_closed(self):
        self.client.get_expired_contract_candles.return_value = {
            "candles": {"NIFTY26OCT2926000CE": []}
        }
        with self.assertRaises(OptionContractCandleError):
            self.call()

    def test_rejects_boolean_strike(self):
        with self.assertRaises(OptionContractCandleError):
            self.call(strike_price=True)


if __name__ == "__main__":
    unittest.main()
