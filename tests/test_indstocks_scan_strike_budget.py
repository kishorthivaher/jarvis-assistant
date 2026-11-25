"""Safety tests for bounded INDstocks option-chain scans."""
import unittest
from unittest.mock import patch

from trading.brokers.indstocks import INDstocksReadOnlyClient


class ScanStrikeBudgetTests(unittest.TestCase):
    def _client_with_mock_market(self):
        client = INDstocksReadOnlyClient(access_token="test-token")
        expiry = "2026-12-01"
        contracts = [
            {
                "expiry": expiry,
                "option_type": "CE" if index % 2 == 0 else "PE",
                "strike_price": 1000 + index * 10,
                "trading_symbol": f"NIFTYTEST{index}{'CE' if index % 2 == 0 else 'PE'}",
            }
            for index in range(240)
        ]
        return client, expiry, contracts

    def test_default_scan_caps_chain_quotes_but_keeps_discovered_contracts(self):
        client, expiry, contracts = self._client_with_mock_market()
        with patch.object(client, "get_index_security_id", return_value={"exchange": "NSE", "security_id": "123"}), patch.object(client, "list_expiries", return_value=[expiry]), patch.object(client, "search_option_contracts", return_value=contracts), patch.object(client, "get_option_chain", return_value={"strikes": {}}) as chain:
            result = client.scan_index_options("NIFTY")

        self.assertEqual(chain.call_args.kwargs["strike_count"], 100)
        self.assertEqual(result["quote_strike_limit_per_expiry"], 100)
        self.assertEqual(result["contract_count"], 240)
        self.assertEqual(result["expiries"][0]["contract_count"], 240)
        self.assertTrue(result["expiries"][0]["strike_request_truncated"])

    def test_scan_rejects_quote_windows_above_safe_limit(self):
        client, _expiry, _contracts = self._client_with_mock_market()
        with self.assertRaisesRegex(ValueError, "between 1 and 100"):
            client.scan_index_options("NIFTY", strike_count=101)


if __name__ == "__main__":
    unittest.main()
