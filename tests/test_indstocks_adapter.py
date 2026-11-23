import unittest
from unittest.mock import Mock, patch

from trading.brokers.indstocks import (
    INDstocksAPIError,
    INDstocksReadOnlyClient,
)


class INDstocksReadOnlyClientTests(unittest.TestCase):
    def setUp(self):
        self.session = Mock()
        self.client = INDstocksReadOnlyClient(
            "test-token",
            session=self.session,
            min_request_interval=0,
        )

    def response(self, payload, status=200):
        result = Mock()
        result.status_code = status
        result.ok = 200 <= status < 300
        result.json.return_value = payload
        self.session.get.return_value = result
        return result

    def test_auth_header_is_added_to_read_request(self):
        self.response({"status": "success", "data": ["2026-12-01"]})
        self.assertEqual(self.client.list_expiries("NIFTY"), ["2026-12-01"])
        kwargs = self.session.get.call_args.kwargs
        self.assertEqual(kwargs["headers"]["Authorization"], "test-token")
        self.assertTrue(self.session.get.call_args.args[0].startswith("https://"))
        self.assertIs(self.session.get.call_args.kwargs["allow_redirects"], False)

    def test_token_provider_is_resolved_for_each_request(self):
        issued = iter(["first-token", "renewed-token"])
        client = INDstocksReadOnlyClient(
            token_provider=lambda: next(issued),
            session=self.session,
            min_request_interval=0,
        )
        self.response({"status": "success", "data": ["2026-12-01"]})
        client.list_expiries("NIFTY")
        self.response({"status": "success", "data": ["2026-12-08"]})
        client.list_expiries("NIFTY")
        headers = [call.kwargs["headers"]["Authorization"] for call in self.session.get.call_args_list]
        self.assertEqual(headers, ["first-token", "renewed-token"])

    def test_index_master_uses_current_managed_token_provider(self):
        issued = iter(["first-token", "renewed-token"])
        client = INDstocksReadOnlyClient(
            token_provider=lambda: next(issued),
            session=self.session,
            min_request_interval=0,
        )
        first = Mock(status_code=200, ok=True, text="EXCH,SEGMENT,SECURITY_ID\nNSE,NIFTY 50,1\n")
        second = Mock(status_code=200, ok=True, text="EXCH,SEGMENT,SECURITY_ID\nNSE,NIFTY 50,1\n")
        self.session.get.side_effect = [first, second]

        client.list_index_instruments()
        client.list_index_instruments()

        headers = [
            call.kwargs["headers"]["Authorization"]
            for call in self.session.get.call_args_list
        ]
        self.assertEqual(headers, ["first-token", "renewed-token"])

    def test_index_master_auth_rejection_invalidates_managed_token(self):
        for status in (401, 403):
            with self.subTest(status=status):
                invalidator = Mock()
                client = INDstocksReadOnlyClient(
                    token_provider=lambda: "private-issued-token",
                    token_invalidator=invalidator,
                    session=self.session,
                    min_request_interval=0,
                )
                response = Mock(status_code=status, ok=False, text="private provider response")
                self.session.get.return_value = response

                with self.assertRaises(INDstocksAPIError) as caught:
                    client.list_index_instruments()

                self.assertEqual(caught.exception.status_code, status)
                self.assertNotIn("private-issued-token", str(caught.exception))
                invalidator.assert_called_once_with("private-issued-token")

    def test_index_master_invalidation_failure_keeps_sanitized_auth_error(self):
        invalidator = Mock(side_effect=RuntimeError("private token cache detail"))
        client = INDstocksReadOnlyClient(
            token_provider=lambda: "private-issued-token",
            token_invalidator=invalidator,
            session=self.session,
            min_request_interval=0,
        )
        self.session.get.return_value = Mock(
            status_code=403, ok=False, text="private provider response"
        )

        with self.assertRaises(INDstocksAPIError) as caught:
            client.list_index_instruments()

        self.assertEqual(caught.exception.status_code, 403)
        self.assertNotIn("private-issued-token", str(caught.exception))
        self.assertNotIn("private token cache detail", str(caught.exception))

    def test_index_master_rejects_empty_managed_token_before_network(self):
        client = INDstocksReadOnlyClient(
            token_provider=lambda: "   ",
            session=self.session,
            min_request_interval=0,
        )
        with self.assertRaises(INDstocksAPIError):
            client.list_index_instruments()
        self.session.get.assert_not_called()

    def test_rejects_non_callable_token_provider(self):
        with self.assertRaises(ValueError):
            INDstocksReadOnlyClient("test-token", token_provider="not-callable")

    def test_rejects_unknown_underlying_before_network(self):
        with self.assertRaises(ValueError):
            self.client.list_expiries("RELIANCE")
        self.session.get.assert_not_called()

    def test_rejects_bad_expiry_before_network(self):
        with self.assertRaises(ValueError):
            self.client.get_option_chain(
                exchange="NSE",
                underlying_scrip="40000001",
                expiry="20261201",
            )
        self.session.get.assert_not_called()

    def test_contract_search_walks_all_pages(self):
        first = Mock(status_code=200, ok=True)
        first.json.return_value = {
            "status": "success",
            "data": {"count": 3, "instruments": [{"security_id": "1"}, {"security_id": "2"}]},
        }
        second = Mock(status_code=200, ok=True)
        second.json.return_value = {
            "status": "success",
            "data": {"count": 3, "instruments": [{"security_id": "3"}]},
        }
        self.session.get.side_effect = [first, second]
        rows = self.client.search_option_contracts("NIFTY", page_size=2)
        self.assertEqual([row["security_id"] for row in rows], ["1", "2", "3"])
        self.assertEqual(self.session.get.call_count, 2)

    def test_rate_limit_is_shared_across_client_instances_in_worker(self):
        from unittest.mock import patch

        first = INDstocksReadOnlyClient(
            "first-token", session=Mock(), min_request_interval=0.21,
        )
        second = INDstocksReadOnlyClient(
            "second-token", session=Mock(), min_request_interval=0.21,
        )
        first._session.get.return_value = Mock(
            status_code=200, ok=True, json=lambda: {"status": "success", "data": []},
        )
        second._session.get.return_value = Mock(
            status_code=200, ok=True, json=lambda: {"status": "success", "data": []},
        )
        # First request at t=100; second client starts at 100.01 and must wait.
        with patch("trading.brokers.indstocks._last_request_at", 0.0), \
             patch("trading.brokers.indstocks.time.monotonic", side_effect=[100.0, 100.01, 100.22]), \
             patch("trading.brokers.indstocks.time.sleep") as sleep:
            first._get("/test")
            second._get("/test")
        sleep.assert_called_once()
        self.assertAlmostEqual(sleep.call_args.args[0], 0.20, places=2)

    def test_rate_limit_is_reported_without_retry(self):
        self.response({"error": "Rate limit exceeded"}, status=429)
        with self.assertRaises(INDstocksAPIError) as caught:
            self.client.list_expiries("NIFTY")
        self.assertEqual(caught.exception.status_code, 429)
        self.assertEqual(self.session.get.call_count, 1)

    def test_expired_token_is_reported_without_exposing_token(self):
        self.response({"message": "invalid"}, status=403)
        with self.assertRaises(INDstocksAPIError) as caught:
            self.client.list_expiries("NIFTY")
        self.assertNotIn("test-token", str(caught.exception))

    def test_empty_token_is_rejected(self):
        with self.assertRaises(ValueError):
            INDstocksReadOnlyClient("", session=self.session)


    def test_index_master_resolves_nifty_bank_and_sensex_ids(self):
        response = Mock(status_code=200, ok=True)
        response.text = (
            "EXCH,SEGMENT,SECURITY_ID\n"
            "NSE,NIFTY 50,40000001\n"
            "NSE,NIFTY BANK,40000002\n"
            "BSE,SENSEX,40000003\n"
        )
        self.session.get.return_value = response
        self.assertEqual(self.client.get_index_security_id("NIFTY")["security_id"], "40000001")
        self.assertEqual(self.client.get_index_security_id("BANKNIFTY")["security_id"], "40000002")
        self.assertEqual(self.client.get_index_security_id("SENSEX")["exchange"], "BSE")

    def test_index_master_rejects_ambiguous_match(self):
        response = Mock(status_code=200, ok=True)
        response.text = "EXCH,SEGMENT,SECURITY_ID\nNSE,NIFTY 50,40000001\nNSE,NIFTY 50,40000099\n"
        self.session.get.return_value = response
        with self.assertRaises(INDstocksAPIError):
            self.client.get_index_security_id("NIFTY")

    def test_index_master_rejects_unknown_csv_schema(self):
        response = Mock(status_code=200, ok=True)
        response.text = "SYMBOL,ID\nNIFTY,40000001\n"
        self.session.get.return_value = response
        with self.assertRaises(INDstocksAPIError):
            self.client.list_index_instruments()


    def test_scanner_rejects_invalid_strike_count_before_provider_calls(self):
        for value in (0, 1001, -1, True, 1.5, "10"):
            with self.subTest(strike_count=value):
                with patch.object(self.client, "get_index_security_id") as index_lookup:
                    with patch.object(self.client, "list_expiries") as expiry_lookup:
                        with self.assertRaises(ValueError):
                            self.client.scan_index_options("NIFTY", strike_count=value)
                index_lookup.assert_not_called()
                expiry_lookup.assert_not_called()
                self.session.get.assert_not_called()

    def test_scanner_keeps_all_contracts_and_marks_missing_quotes(self):
        self.client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        self.client.list_expiries = Mock(return_value=["2026-12-01"])
        self.client.search_option_contracts = Mock(return_value=[
            {"security_id": "1", "strike_price": 25000, "option_type": "CE"},
            {"security_id": "2", "strike_price": 25000, "option_type": "PE"},
            {"security_id": "3", "strike_price": 25100, "option_type": "CE"},
        ])
        self.client.get_option_chain = Mock(return_value={
            "strikes": {
                "25000": {
                    "ce": {
                        "last_price": 100, "iv": 12.5,
                        "oi": 1250, "previous_oi": 1000,
                        "top_bid_price": 99.9, "top_bid_quantity": 25,
                        "top_ask_price": 100.1, "top_ask_quantity": 30,
                        "greeks": {
                            "delta": 0.55, "gamma": 0.001,
                            "theta": -10.04, "vega": 13.39,
                            "oi": 999999, "iv": 99.9,
                        },
                    },
                    "pe": {"last_price": 110},
                }
            }
        })
        result = self.client.scan_index_options("NIFTY")
        self.assertEqual(result["quote_strike_limit_per_expiry"], 100)
        rows = result["expiries"][0]["contracts"]
        self.assertEqual(result["contract_count"], 3)
        self.assertEqual(result["quoted_count"], 2)
        self.assertEqual(result["quote_coverage_pct"], 66.67)
        self.assertEqual(result["quote_coverage_basis"], "discovered_contracts")
        self.assertEqual(result["expiries"][0]["quote_coverage_pct"], 66.67)
        self.assertEqual(result["expiries"][0]["quote_coverage_basis"], "discovered_contracts")
        self.assertEqual(rows[0]["quote_status"], "available")
        self.assertEqual(rows[0]["quote"]["delta"], 0.55)
        self.assertEqual(rows[0]["quote"]["gamma"], 0.001)
        self.assertEqual(rows[0]["quote"]["theta"], -10.04)
        self.assertEqual(rows[0]["quote"]["vega"], 13.39)
        self.assertEqual(rows[0]["quote"]["iv"], 12.5)
        self.assertEqual(rows[0]["quote"]["oi"], 1250)
        self.assertEqual(rows[0]["quote"]["oi_change"], 250)
        self.assertEqual(rows[0]["quote"]["oi_change_pct"], 25.0)
        self.assertEqual(rows[0]["quote"]["top_bid_price"], 99.9)
        self.assertEqual(rows[0]["quote"]["top_bid_quantity"], 25)
        self.assertEqual(rows[0]["quote"]["top_ask_price"], 100.1)
        self.assertEqual(rows[0]["quote"]["top_ask_quantity"], 30)
        self.assertEqual(rows[2]["quote_status"], "not_returned")


    def test_scanner_oi_change_percentage_is_unavailable_when_previous_oi_is_zero(self):
        self.client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        self.client.list_expiries = Mock(return_value=["2026-12-01"])
        self.client.search_option_contracts = Mock(return_value=[
            {"security_id": "1", "strike_price": 25000, "option_type": "CE"}
        ])
        self.client.get_option_chain = Mock(return_value={
            "strikes": {"25000": {"ce": {"oi": 100, "previous_oi": 0}}}
        })

        result = self.client.scan_index_options("NIFTY")
        quote = result["expiries"][0]["contracts"][0]["quote"]

        self.assertEqual(quote["oi_change"], 100)
        self.assertIsNone(quote["oi_change_pct"])

    def test_scanner_expands_chain_request_to_cover_discovered_strikes(self):
        self.client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        self.client.list_expiries = Mock(return_value=["2026-12-01"])
        self.client.search_option_contracts = Mock(return_value=[
            {"security_id": str(index), "strike_price": 20000 + index * 50,
             "option_type": "CE"}
            for index in range(130)
        ])
        self.client.get_option_chain = Mock(return_value={"strikes": {}})

        result = self.client.scan_index_options("NIFTY")

        self.assertEqual(
            self.client.get_option_chain.call_args.kwargs["strike_count"], 130
        )
        self.assertEqual(result["quote_strike_limit_per_expiry"], 130)
        self.assertEqual(
            result["expiries"][0]["requested_strike_count"], 130
        )
        self.assertEqual(result["contract_count"], 130)
        self.assertEqual(result["quoted_count"], 0)


    def test_scanner_caps_adaptive_strike_request_and_reports_truncation(self):
        self.client.get_index_security_id = Mock(return_value={
            "underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"
        })
        self.client.list_expiries = Mock(return_value=["2026-12-01"])
        self.client.search_option_contracts = Mock(return_value=[
            {"security_id": str(index), "strike_price": 10000 + index,
             "option_type": "CE"}
            for index in range(1001)
        ])
        self.client.get_option_chain = Mock(return_value={"strikes": {}})

        result = self.client.scan_index_options("NIFTY")

        self.assertEqual(
            self.client.get_option_chain.call_args.kwargs["strike_count"], 1000
        )
        expiry = result["expiries"][0]
        self.assertEqual(expiry["discovered_strike_count"], 1001)
        self.assertEqual(expiry["requested_strike_count"], 1000)
        self.assertTrue(expiry["strike_request_truncated"])
        self.assertEqual(result["strike_request_truncated_expiry_count"], 1)
        self.assertEqual(result["contract_count"], 1001)


    def test_historical_candles_normalize_provider_fields_and_query(self):
        self.response({
            "success": True,
            "data": {"NSE_123": {"candles": [
                {"ts": 1750909500, "o": 100, "h": 102, "l": 99, "c": 101, "v": 500}
            ]}}
        })
        result = self.client.get_historical_candles(
            interval="5minute",
            scrip_codes=["NSE_123"],
            start_time=1750909000000,
            end_time=1750909800000,
        )
        self.assertEqual(result["candles"]["NSE_123"][0]["close"], 101.0)
        self.assertEqual(result["candles"]["NSE_123"][0]["session"], "2025-06-26")
        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["scrip-codes"], "NSE_123")
        self.assertEqual(params["start_time"], 1750909000000)

    def test_daily_historical_candles_do_not_receive_intraday_session_labels(self):
        self.response({
            "success": True,
            "data": {"NSE_123": {"candles": [
                {"ts": 1750909500, "o": 100, "h": 102, "l": 99, "c": 101, "v": 500}
            ]}}
        })
        result = self.client.get_historical_candles(
            interval="1day", scrip_codes=["NSE_123"],
            start_time=1750909000000, end_time=1751000000000,
        )
        self.assertNotIn("session", result["candles"]["NSE_123"][0])

    def test_historical_candles_reject_unsupported_interval_and_oversized_range(self):
        with self.assertRaises(ValueError):
            self.client.get_historical_candles(
                interval="2seconds", scrip_codes=["NSE_123"],
                start_time=1000000, end_time=1001000,
            )
        with self.assertRaises(ValueError):
            self.client.get_historical_candles(
                interval="1minute", scrip_codes=["NSE_123"],
                start_time=1000000, end_time=1000000 + 7 * 24 * 60 * 60 * 1000 + 1,
            )
        self.session.get.assert_not_called()

    def test_historical_candles_enforce_provider_batch_limit_and_code_format(self):
        with self.assertRaises(ValueError):
            self.client.get_historical_candles(
                interval="1minute", scrip_codes=["NSE_1"] * 6,
                start_time=1000000, end_time=1001000,
            )
        with self.assertRaises(ValueError):
            self.client.get_historical_candles(
                interval="1minute", scrip_codes=["UNKNOWN_1"],
                start_time=1000000, end_time=1001000,
            )

    def test_historical_candles_reject_invalid_provider_ohlc(self):
        self.response({
            "success": True,
            "data": {"NSE_123": {"candles": [
                {"ts": 1750909500, "o": 100, "h": 98, "l": 99, "c": 101, "v": 500}
            ]}}
        })
        with self.assertRaises(INDstocksAPIError):
            self.client.get_historical_candles(
                interval="5minute", scrip_codes=["NSE_123"],
                start_time=1750909000000, end_time=1750909800000,
            )


    def _mock_response(self, payload):
        result = Mock()
        result.status_code = 200
        result.ok = True
        result.json.return_value = payload
        return result

    def test_expired_expiries_validate_one_year_window_and_sort(self):
        self.response({"data": ["2025-06-26", "2025-03-27"]})
        result = self.client.list_expired_expiries(
            "NIFTY", expiry_from="2025-01-01", expiry_to="2025-12-31"
        )
        self.assertEqual(result, ["2025-06-26", "2025-03-27"])
        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["segment"], "DERIVATIVE")
        self.assertEqual(params["expiry_from"], "2025-01-01")

    def test_expired_expiries_reject_windows_over_one_year(self):
        with self.assertRaises(ValueError):
            self.client.list_expired_expiries(
                "NIFTY", expiry_from="2024-01-01", expiry_to="2025-01-02"
            )
        self.session.get.assert_not_called()

    def test_expired_contracts_require_provider_verified_expiry(self):
        self.response({"data": []})
        with self.assertRaises(ValueError):
            self.client.get_expired_option_contracts("NIFTY", "2025-06-26")
        self.session.get.assert_called_once()

    def test_expired_contracts_return_full_chain_without_security_id(self):
        expiry_payload = self._mock_response({"data": ["2025-06-26"]})
        chain_payload = self._mock_response({"data": [
            {"trading_symbol": "NIFTY25JUN2625000CE", "instrument_type": "OPTIDX",
             "strike_price": 25000, "option_type": "CE", "lot_size": 75, "expiry": "2025-06-26"},
            {"trading_symbol": "NIFTY25JUN2625000PE", "instrument_type": "OPTIDX",
             "strike_price": 25000, "option_type": "PE", "lot_size": 75, "expiry": "2025-06-26"},
        ]})
        self.session.get.side_effect = [expiry_payload, chain_payload]
        result = self.client.get_expired_option_contracts("NIFTY", "2025-06-26")
        self.assertEqual(len(result), 2)
        self.assertEqual(result[0]["trading_symbol"], "NIFTY25JUN2625000CE")
        self.assertNotIn("security_id", result[0])
        self.assertEqual(self.session.get.call_args.kwargs["params"]["instrument_type"], "OPTIDX")

    def test_expired_candles_use_trading_symbols_and_bfo_segment(self):
        self.response({
            "success": True,
            "data": {"SENSEX25JUN2680000CE": {"candles": [
                {"ts": 1750909500, "o": 100, "h": 102, "l": 99, "c": 101, "v": 500}
            ]}}
        })
        result = self.client.get_expired_contract_candles(
            interval="5minute", trading_symbols=["SENSEX25JUN2680000CE"],
            start_time=1750909000000, end_time=1750909800000, segment="BFO",
        )
        self.assertEqual(result["candles"]["SENSEX25JUN2680000CE"][0]["close"], 101.0)
        self.assertEqual(result["candles"]["SENSEX25JUN2680000CE"][0]["session"], "2025-06-26")
        params = self.session.get.call_args.kwargs["params"]
        self.assertEqual(params["trading-symbols"], "SENSEX25JUN2680000CE")
        self.assertEqual(params["segment"], "BFO")

    def test_expired_daily_candles_do_not_receive_intraday_session_labels(self):
        self.response({
            "success": True,
            "data": {"SENSEX25JUN2680000CE": {"candles": [
                {"ts": 1750909500, "o": 100, "h": 102, "l": 99, "c": 101, "v": 500}
            ]}}
        })
        result = self.client.get_expired_contract_candles(
            interval="1day", trading_symbols=["SENSEX25JUN2680000CE"],
            start_time=1750909000000, end_time=1751000000000, segment="BFO",
        )
        self.assertNotIn("session", result["candles"]["SENSEX25JUN2680000CE"][0])

    def test_expired_candles_reject_more_than_fifty_symbols_and_bad_segment(self):
        symbols = [f"NIFTY25JUN26{i}CE" for i in range(51)]
        with self.assertRaises(ValueError):
            self.client.get_expired_contract_candles(
                interval="5minute", trading_symbols=symbols,
                start_time=1750909000000, end_time=1750909800000,
            )
        with self.assertRaises(ValueError):
            self.client.get_expired_contract_candles(
                interval="5minute", trading_symbols=["NIFTY25JUN2625000CE"],
                start_time=1750909000000, end_time=1750909800000, segment="BSE",
            )
        self.session.get.assert_not_called()


    def test_connection_uses_read_only_profile_endpoint_and_discards_profile_data(self):
        self.response({"status": "success", "data": {"user_name": "private", "account": "secret"}})
        result = self.client.test_connection()
        self.assertEqual(result, {"connected": True})
        self.assertTrue(self.session.get.call_args.args[0].endswith("/user/profile"))
        self.assertEqual(self.session.get.call_args.kwargs["headers"]["Authorization"], "test-token")

    def test_connection_rejects_invalid_token(self):
        self.response({"status": "error"}, status=401)
        with self.assertRaises(INDstocksAPIError):
            self.client.test_connection()


if __name__ == "__main__":
    unittest.main()
