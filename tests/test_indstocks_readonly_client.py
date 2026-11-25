"""Read-only INDstocks adapter contract tests.

No live broker credentials or network requests are used.
"""
import unittest
from unittest.mock import Mock

from trading.brokers.indstocks import INDstocksAPIError, INDstocksReadOnlyClient


class INDstocksReadOnlyClientTests(unittest.TestCase):
    def response(self, status=200, payload=None):
        result = Mock()
        result.status_code = status
        result.ok = 200 <= status < 300
        result.json.return_value = payload if payload is not None else {"data": {}}
        return result

    def test_profile_connection_uses_read_only_get_and_discards_profile(self):
        session = Mock()
        session.get.return_value = self.response(payload={"data": {"email": "private@example.com"}})
        client = INDstocksReadOnlyClient("private-token", session=session)

        result = client.test_connection()

        self.assertEqual(result, {"connected": True})
        session.get.assert_called_once()
        args, kwargs = session.get.call_args
        self.assertEqual(args[0], "https://api.indstocks.com/user/profile")
        self.assertEqual(kwargs["headers"]["Authorization"], "private-token")
        self.assertFalse(kwargs["allow_redirects"])

    def test_token_provider_is_used_without_browser_supplied_credentials(self):
        session = Mock()
        session.get.return_value = self.response(payload={"data": {"live_price": 123.4}})
        provider = Mock(return_value="server-token")
        client = INDstocksReadOnlyClient(token_provider=provider, session=session)

        client._get("/market/quotes/full", {"scrip-codes": "NSE_1"})

        provider.assert_called_once_with()
        self.assertEqual(session.get.call_args.kwargs["headers"]["Authorization"], "server-token")

    def test_auth_rejection_invalidates_exact_token_and_returns_sanitized_error(self):
        session = Mock()
        session.get.return_value = self.response(
            status=401, payload={"message": "token private-token rejected"}
        )
        invalidator = Mock()
        client = INDstocksReadOnlyClient(
            token_provider=lambda: "private-token",
            token_invalidator=invalidator,
            session=session,
        )

        with self.assertRaises(INDstocksAPIError) as raised:
            client.test_connection()

        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn("private-token", str(raised.exception))
        invalidator.assert_called_once_with("private-token")

    def test_redirects_are_not_followed(self):
        session = Mock()
        session.get.return_value = self.response(status=302)
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(INDstocksAPIError):
            client.test_connection()

        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_instrument_master_does_not_follow_redirects(self):
        session = Mock()
        response = Mock()
        response.status_code = 302
        response.ok = False
        response.text = ""
        session.get.return_value = response
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(INDstocksAPIError):
            client.list_index_instruments()

        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_ltp_quotes_requests_only_supplied_codes_and_returns_live_prices(self):
        session = Mock()
        session.get.return_value = self.response(payload={"data": {
            "NFO_101": {"live_price": 123.45},
            "BFO_202": {"live_price": 67.8},
        }})
        client = INDstocksReadOnlyClient("private-token", session=session)

        result = client.get_ltp_quotes(["NFO_101", "BFO_202"])

        self.assertEqual(result, {
            "quotes": {
                "NFO_101": {"live_price": 123.45},
                "BFO_202": {"live_price": 67.8},
            },
            "mode": "read_only",
        })
        args, kwargs = session.get.call_args
        self.assertTrue(args[0].endswith("/market/quotes/ltp"))
        self.assertEqual(kwargs["params"]["scrip-codes"], "NFO_101,BFO_202")

    def test_ltp_quotes_rejects_invalid_codes_before_network_call(self):
        session = Mock()
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(ValueError):
            client.get_ltp_quotes(["NFO_101", "NFO_invalid"])

        session.get.assert_not_called()

    def test_ltp_quotes_rejects_empty_or_oversized_requests(self):
        session = Mock()
        client = INDstocksReadOnlyClient("private-token", session=session)

        for codes in ([], ["NFO_1"] * 1001):
            with self.subTest(codes_count=len(codes)):
                with self.assertRaises(ValueError):
                    client.get_ltp_quotes(codes)

        session.get.assert_not_called()

    def test_unsupported_underlying_is_rejected_before_network_call(self):
        session = Mock()
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(ValueError):
            client.list_expiries("UNKNOWN")

        session.get.assert_not_called()


    def test_scan_discovers_all_expiries_in_one_contract_search(self):
        client = INDstocksReadOnlyClient("private-token", session=Mock())
        client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        client.list_expiries = Mock(return_value=["2026-11-26", "2026-12-03"])
        client.search_option_contracts = Mock(return_value=[
            {
                "expiry": "2026-11-26", "strike_price": 26000,
                "option_type": "CE", "security_id": "101", "lot_size": 65,
            },
            {
                "expiry": "2026-12-03", "strike_price": 26100,
                "option_type": "PE", "security_id": "202", "lot_size": 65,
            },
            # A row outside the provider's current expiry list must not leak in.
            {
                "expiry": "2026-12-10", "strike_price": 26200,
                "option_type": "CE", "security_id": "303", "lot_size": 65,
            },
        ])

        def option_chain(**kwargs):
            if kwargs["expiry"] == "2026-11-26":
                return {"strikes": {"26000": {"ce": {"last_price": 120.0}}}}
            return {"strikes": {"26100": {"pe": {"last_price": 135.0}}}}

        client.get_option_chain = Mock(side_effect=option_chain)

        result = client.scan_index_options("NIFTY", strike_count=25)

        client.search_option_contracts.assert_called_once_with(
            "NIFTY", page_size=100, max_pages=100
        )
        self.assertEqual(result["contract_discovery_scope"], "all_upcoming_expiries_single_search")
        self.assertEqual(result["expiry_count"], 2)
        self.assertEqual(result["contract_count"], 2)
        self.assertEqual(result["quoted_count"], 2)
        self.assertEqual(
            [item["expiry"] for item in result["expiries"]],
            ["2026-11-26", "2026-12-03"],
        )
        self.assertEqual(
            [item["contracts"][0]["quote_status"] for item in result["expiries"]],
            ["available", "available"],
        )
        self.assertEqual(client.get_option_chain.call_count, 2)

    def test_scan_expands_to_discovered_strikes_and_reports_safety_cap(self):
        client = INDstocksReadOnlyClient("private-token", session=Mock())
        client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        client.list_expiries = Mock(return_value=["2026-11-26"])
        client.search_option_contracts = Mock(return_value=[
            {"expiry": "2026-11-26", "strike_price": strike, "option_type": "CE"}
            for strike in range(1000, 3003)
        ])
        client.get_option_chain = Mock(return_value={"strikes": {}})

        result = client.scan_index_options("NIFTY")

        self.assertEqual(client.get_option_chain.call_args.kwargs["strike_count"], 1000)
        self.assertEqual(result["quote_strike_limit_per_expiry"], 1000)
        self.assertEqual(result["strike_request_truncated_expiry_count"], 1)
        self.assertEqual(result["expiries"][0]["discovered_strike_count"], 2003)
        self.assertTrue(result["expiries"][0]["strike_request_truncated"])

    def test_scan_requests_enough_strikes_for_an_uneven_discovered_ladder(self):
        client = INDstocksReadOnlyClient("private-token", session=Mock())
        client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        client.list_expiries = Mock(return_value=["2026-11-26"])
        client.search_option_contracts = Mock(return_value=[
            {"expiry": "2026-11-26", "strike_price": strike, "option_type": "CE"}
            for strike in (25000, 25050, 25100, 25150)
        ])
        client.get_option_chain = Mock(return_value={"strikes": {}})

        result = client.scan_index_options("NIFTY")

        self.assertEqual(client.get_option_chain.call_args.kwargs["strike_count"], 4)
        self.assertFalse(result["expiries"][0]["strike_request_truncated"])

    def test_scan_keeps_contracts_visible_when_one_expiry_chain_fails(self):
        client = INDstocksReadOnlyClient("private-token", session=Mock())
        client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        client.list_expiries = Mock(return_value=["2026-11-26"])
        client.search_option_contracts = Mock(return_value=[
            {"expiry": "2026-11-26", "strike_price": 26000, "option_type": "CE"}
        ])
        client.get_option_chain = Mock(
            side_effect=INDstocksAPIError("INDstocks rate limit reached; retry later.", 429)
        )

        result = client.scan_index_options("NIFTY")

        self.assertEqual(result["contract_count"], 1)
        self.assertEqual(result["quoted_count"], 0)
        self.assertEqual(result["expiries"][0]["contracts"][0]["quote_status"], "chain_unavailable")
        self.assertIn("rate limit", result["expiries"][0]["chain_error"])


if __name__ == "__main__":
    unittest.main()
