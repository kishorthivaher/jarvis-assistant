"""Integration tests for private, read-only AI Trading routes.

All provider calls are mocked: these tests verify that verified expired CE/PE
premium candles are passed unchanged into the walk-forward evaluator.
"""
import os
import unittest
from unittest.mock import MagicMock, patch

try:
    with patch.dict(os.environ, {
        "SECRET_KEY": "jarvis-trading-test-secret",
        "JARVIS_SKIP_STARTUP": "1",
    }):
        import app as jarvis_app
except ModuleNotFoundError as error:
    if error.name == "flask":
        jarvis_app = None
    else:
        raise


@unittest.skipIf(jarvis_app is None, "Flask is required for trading route tests")
class TradingRouteIntegrationTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        self.db = MagicMock()
        self.db_patch = patch.object(jarvis_app, "get_db", return_value=self.db)
        self.session_patch = patch.object(
            jarvis_app, "is_server_session_valid", return_value=True
        )
        self.db_patch.start()
        self.session_patch.start()
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "test-server-session-token"
            session["jarvis_session_id"] = "trading-route-test"

    def tearDown(self):
        self.session_patch.stop()
        self.db_patch.stop()



    def test_managed_token_provider_reads_shared_manager(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "INDstocksTokenManager") as manager_factory:
                manager_factory.return_value.get_access_token.return_value = "issued-token"
                token = jarvis_app._get_indstocks_access_token()
        self.assertEqual(token, "issued-token")
        manager_factory.assert_called_once()

    def test_successful_managed_token_resolves_previous_owner_warnings(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "INDstocksTokenManager") as manager_factory:
                manager_factory.return_value.get_access_token.return_value = "issued-token"
                token = jarvis_app._get_indstocks_access_token()

        self.assertEqual(token, "issued-token")
        resolved = [
            call for call in self.db.execute.call_args_list
            if "UPDATE jarvis_trading_alerts SET resolved_at" in str(call)
        ]
        self.assertEqual(len(resolved), 2)
        self.assertIn("indstocks_token_attention", str(resolved[0]))
        self.assertIn("indstocks_token_invalidation_attention", str(resolved[1]))

    def test_managed_token_refresh_busy_is_sanitized_as_503(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        with patch.dict(os.environ, managed_env):
            with patch.object(
                jarvis_app, "INDstocksTokenManager",
                side_effect=jarvis_app.TokenRefreshInProgress("internal lease detail"),
            ):
                with self.assertRaises(jarvis_app.INDstocksAPIError) as raised:
                    jarvis_app._get_indstocks_access_token()
        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("internal lease detail", str(raised.exception))


    def test_token_manager_failure_persists_safe_owner_alert(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        with patch.dict(os.environ, managed_env):
            with patch.object(
                jarvis_app, "INDstocksTokenManager",
                side_effect=jarvis_app.TokenManagerError("provider detail must not be stored"),
            ):
                with self.assertRaises(jarvis_app.INDstocksAPIError) as raised:
                    jarvis_app._get_indstocks_access_token()
        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("provider detail must not be stored", str(raised.exception))
        self.assertIn("could not complete authentication", str(raised.exception))
        calls = self.db.execute.call_args_list
        alert_calls = [call for call in calls if "INSERT INTO jarvis_trading_alerts" in str(call)]
        self.assertTrue(alert_calls)
        self.assertNotIn("provider detail must not be stored", str(alert_calls[0]))
        self.assertIn("Automatic token renewal could not complete", str(alert_calls[0]))

    def test_unexpected_token_service_failure_records_sanitized_owner_alert(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        with patch.dict(os.environ, managed_env):
            with patch.object(
                jarvis_app, "INDstocksTokenManager",
                side_effect=RuntimeError("database password and provider response"),
            ):
                with self.assertRaises(jarvis_app.INDstocksAPIError) as raised:
                    jarvis_app._get_indstocks_access_token()

        self.assertEqual(raised.exception.status_code, 503)
        self.assertNotIn("database password", str(raised.exception))
        self.assertNotIn("provider response", str(raised.exception))
        alert_calls = [
            call for call in self.db.execute.call_args_list
            if "INSERT INTO jarvis_trading_alerts" in str(call)
        ]
        self.assertTrue(alert_calls)
        self.assertIn("JARVIS could not verify or renew the broker token", str(alert_calls[0]))
        self.assertNotIn("database password", str(alert_calls[0]))
        self.assertNotIn("provider response", str(alert_calls[0]))

    def test_owner_alert_helper_stores_only_supplied_safe_summary(self):
        jarvis_app._record_indstocks_owner_alert(
            "indstocks_token_attention", "warning", "Broker token needs attention",
            "Check broker authentication settings."
        )
        calls = self.db.execute.call_args_list
        alert_calls = [
            call for call in calls
            if "INSERT INTO jarvis_trading_alerts" in str(call)
        ]
        self.assertTrue(alert_calls)
        sql = str(alert_calls[0])
        self.assertIn("ON CONFLICT(alert_key) DO UPDATE", sql)
        self.assertIn("resolved_at = NULL", sql)

    def test_owner_alert_persistence_database_failure_is_nonfatal_and_sanitized(self):
        self.db.execute.side_effect = RuntimeError("private database password")
        with patch("builtins.print") as log:
            jarvis_app._record_indstocks_owner_alert(
                "indstocks_token_attention", "warning",
                "Broker token needs attention", "Check broker settings."
            )

        self.assertTrue(log.called)
        logged = " ".join(str(arg) for call in log.call_args_list for arg in call.args)
        self.assertIn("RuntimeError", logged)
        self.assertNotIn("private database password", logged)

    def test_owner_alert_resolution_database_failure_is_nonfatal_and_sanitized(self):
        self.db.execute.side_effect = RuntimeError("private database password")
        with patch("builtins.print") as log:
            jarvis_app._resolve_indstocks_owner_alert("indstocks_token_attention")

        self.assertTrue(log.called)
        logged = " ".join(str(arg) for call in log.call_args_list for arg in call.args)
        self.assertIn("RuntimeError", logged)
        self.assertNotIn("private database password", logged)

    def test_owner_alert_resolution_marks_existing_alert_resolved(self):
        jarvis_app._resolve_indstocks_owner_alert("indstocks_token_attention")
        calls = self.db.execute.call_args_list
        self.assertTrue(any(
            "UPDATE jarvis_trading_alerts SET resolved_at" in str(call)
            for call in calls
        ))

    def test_broker_status_returns_only_active_owner_alert_summaries(self):
        db = MagicMock()
        db.execute.return_value.fetchall.return_value = [{
            "severity": "warning",
            "title": "Broker token needs attention",
            "message": "Check broker authentication settings.",
            "created_at": 1790000000,
        }]
        with patch.object(jarvis_app, "get_db", return_value=db):
            response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(len(payload["owner_alerts"]), 1)
        self.assertEqual(payload["owner_alerts"][0]["severity"], "warning")
        self.assertNotIn("token", payload["owner_alerts"][0])
        self.assertTrue(payload["alerts_available"])

    def test_broker_status_marks_owner_alerts_unavailable_on_database_error(self):
        db = MagicMock()
        db.execute.side_effect = RuntimeError("private database detail")
        with patch.object(jarvis_app, "get_db", return_value=db):
            response = self.client.get("/api/trading/indstocks/status")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["owner_alerts"], [])
        self.assertFalse(payload["alerts_available"])
        self.assertNotIn("private database detail", response.get_data(as_text=True))

    def test_partial_managed_credentials_are_reported_as_incomplete(self):
        partial_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "",
            "INDSTOCKS_TOTP_SECRET": "",
            "INDSTOCKS_ACCESS_TOKEN": "",
        }
        with patch.dict(os.environ, partial_env):
            response = self.client.get("/api/trading/indstocks/status")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["configured"])
        self.assertEqual(payload["token_state"], "configuration_incomplete")

    def test_test_connection_rejects_partial_managed_credentials_clearly(self):
        partial_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "",
            "INDSTOCKS_TOTP_SECRET": "",
            "INDSTOCKS_ACCESS_TOKEN": "",
        }
        with patch.dict(os.environ, partial_env):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                response = self.client.get("/api/trading/indstocks/test-connection")

        self.assertEqual(response.status_code, 503)
        self.assertEqual(
            response.get_json()["connection_status"], "configuration_incomplete"
        )
        self.assertIn("settings are incomplete", response.get_json()["error"])
        client_factory.assert_not_called()

    def test_managed_broker_status_shows_expiry_without_token(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        expiry = int(jarvis_app.datetime.now().timestamp()) + 3600
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = {"expires_at": expiry}
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["token_state"], "active")
        self.assertEqual(payload["token_expires_at"], expiry)
        self.assertGreater(payload["token_expires_in_seconds"], 0)
        self.assertNotIn("token", payload)

    def test_managed_broker_status_reports_expired_token_without_exposing_it(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        expiry = int(jarvis_app.datetime.now().timestamp()) - 60
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = {"expires_at": expiry}
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["token_state"], "expired")
        self.assertEqual(payload["token_expires_at"], expiry)
        self.assertEqual(payload["token_expires_in_seconds"], 0)
        self.assertNotIn("token", payload)

    def test_managed_broker_status_shows_pending_when_no_cached_token_exists(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = None
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertEqual(payload["token_state"], "managed_pending")
        self.assertIsNone(payload["token_expires_at"])
        self.assertIsNone(payload["token_expires_in_seconds"])

    def test_managed_broker_status_sanitizes_token_expiry_database_failure(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        db = MagicMock()
        alert_result = MagicMock()
        alert_result.fetchall.return_value = []
        db.execute.side_effect = [
            alert_result,
            RuntimeError("private database connection detail"),
        ]
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["status_available"])
        self.assertEqual(payload["token_state"], "status_unavailable")
        self.assertIsNone(payload["token_expires_at"])
        self.assertNotIn("private database connection detail", response.get_data(as_text=True))
        self.assertNotIn("token", payload)

    def test_broker_status_reports_static_configuration_without_exposing_token(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "do-not-return-this"}):
            response = self.client.get("/api/trading/indstocks/status")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["configured"])
        self.assertEqual(payload["token_state"], "static_token_configured")
        self.assertNotIn("do-not-return-this", response.get_data(as_text=True))
        self.assertFalse(payload["live_orders_enabled"])

    def test_expired_candles_rejects_oversized_contract_query_before_provider_call(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                response = self.client.get(
                    "/api/trading/indstocks/expired-candles/NIFTY/2025-06-26"
                    "?trading_symbols=" + ("A" * 5001)
                )
        self.assertEqual(response.status_code, 400)
        self.assertIn("too long", response.get_json()["error"].lower())
        client_factory.assert_not_called()

    def test_walk_forward_uses_verified_expired_option_premium_candles(self):
        symbol = "NIFTY25JUN2625000CE"
        contracts = [
            {"trading_symbol": symbol, "option_type": "CE", "lot_size": 75},
            {"trading_symbol": "NIFTY25JUN2625000PE", "option_type": "PE", "lot_size": 75},
        ]
        premium_candles = [
            {"timestamp": 1750909500, "session": "2025-06-26",
             "open": 100.0, "high": 102.0, "low": 99.0, "close": 101.0, "volume": 500.0},
            {"timestamp": 1750909800, "session": "2025-06-26",
             "open": 101.0, "high": 103.0, "low": 100.0, "close": 102.0, "volume": 600.0},
        ]
        evaluation = {"status": "insufficient_data", "calibrated_probability": None}
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.get_expired_option_contracts.return_value = contracts
                client.get_expired_contract_candles.return_value = {
                    "candles": {symbol: premium_candles}
                }
                with patch.object(
                    jarvis_app, "evaluate_long_momentum_walk_forward",
                    return_value=evaluation,
                ) as evaluate:
                    response = self.client.get(
                        "/api/trading/indstocks/walk-forward/NIFTY/2025-06-26"
                        "?trading_symbol=NIFTY25JUN2625000CE&interval=5minute"
                        "&start_time=1750909000000&end_time=1750911000000"
                        "&round_trip_cost=20&slippage_bps=5"
                    )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["trading_symbol"], symbol)
        self.assertEqual(payload["lot_size"], 75)
        self.assertEqual(payload["candle_count"], 2)
        self.assertEqual(payload["evaluation"], evaluation)
        evaluate.assert_called_once_with(
            premium_candles,
            train_bars=260,
            validation_bars=40,
            test_bars=40,
            step_bars=None,
            round_trip_cost=20.0,
            slippage_bps=5.0,
            max_hold_bars=30,
            quantity=75,
        )
        client.get_expired_contract_candles.assert_called_once()


    def test_walk_forward_blocks_contract_when_verified_lot_size_is_missing(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.get_expired_option_contracts.return_value = [
                    {"trading_symbol": "NIFTY25JUN2625000CE", "option_type": "CE"}
                ]
                response = self.client.get(
                    "/api/trading/indstocks/walk-forward/NIFTY/2025-06-26"
                    "?trading_symbol=NIFTY25JUN2625000CE"
                    "&start_time=1750909000000&end_time=1750911000000"
                    "&round_trip_cost=20&slippage_bps=5"
                )
        self.assertEqual(response.status_code, 400)
        self.assertIn("lot size", response.get_json()["error"].lower())
        client.get_expired_contract_candles.assert_not_called()

    def test_walk_forward_rejects_contract_not_in_verified_expiry(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.get_expired_option_contracts.return_value = [
                    {"trading_symbol": "NIFTY25JUN2625000CE", "option_type": "CE"}
                ]
                response = self.client.get(
                    "/api/trading/indstocks/walk-forward/NIFTY/2025-06-26"
                    "?trading_symbol=NIFTY25JUN2625000PE"
                    "&start_time=1750909000000&end_time=1750911000000"
                    "&round_trip_cost=20&slippage_bps=5"
                )
        self.assertEqual(response.status_code, 400)
        client.get_expired_contract_candles.assert_not_called()

    def test_walk_forward_requires_explicit_cost_estimates(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.get_expired_option_contracts.return_value = [
                    {"trading_symbol": "NIFTY25JUN2625000CE", "option_type": "CE"}
                ]
                client.get_expired_contract_candles.return_value = {
                    "candles": {"NIFTY25JUN2625000CE": [
                        {"timestamp": 1750909500, "session": "2025-06-26",
                         "open": 100, "high": 101, "low": 99, "close": 100, "volume": 10}
                    ]}
                }
                response = self.client.get(
                    "/api/trading/indstocks/walk-forward/NIFTY/2025-06-26"
                    "?trading_symbol=NIFTY25JUN2625000CE"
                    "&start_time=1750909000000&end_time=1750911000000"
                )
        self.assertEqual(response.status_code, 400)
        self.assertIn("finite", response.get_json()["error"].lower())
        client_factory.assert_not_called()


    def test_walk_forward_rejects_extreme_slippage_before_provider_call(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                response = self.client.get(
                    "/api/trading/indstocks/walk-forward/NIFTY/2025-06-26"
                    "?trading_symbol=NIFTY25JUN2625000CE"
                    "&start_time=1750909000000&end_time=1750911000000"
                    "&round_trip_cost=20&slippage_bps=10000"
                )
        self.assertEqual(response.status_code, 400)
        self.assertIn("below 10,000", response.get_json()["error"])
        client_factory.assert_not_called()


    def test_index_indicators_route_returns_calculated_historical_index_snapshot(self):
        candles = [
            {"timestamp": 1795348200 + index * 300, "session": "2026-11-23",
             "open": 25000 + index, "high": 25002 + index,
             "low": 24999 + index, "close": 25001 + index, "volume": 1000}
            for index in range(40)
        ]
        snapshot = {
            "status": "ready", "candle_count": 40, "latest_close": 25040,
            "latest_timestamp": candles[-1]["timestamp"],
            "latest": {"rsi_14": 100.0, "ema_9": 25036.0},
            "series": {"rsi_14": [None] * 39 + [100.0]},
            "ready": {"rsi_14": True},
        }
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.get_index_security_id.return_value = {
                    "underlying": "NIFTY", "exchange": "NSE", "security_id": "13"
                }
                client.get_historical_candles.return_value = {
                    "candles": {"NSE_13": candles}
                }
                with patch.object(jarvis_app, "calculate_indicators", return_value=snapshot) as calculate:
                    response = self.client.get(
                        "/api/trading/indstocks/indicators/NIFTY"
                        "?interval=5minute&start_time=1795348000000&end_time=1795359000000"
                    )
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["underlying"], "NIFTY")
        self.assertEqual(payload["candle_count"], 40)
        self.assertEqual(payload["indicators"], snapshot)
        client.get_historical_candles.assert_called_once_with(
            interval="5minute", scrip_codes=["NSE_13"],
            start_time=1795348000000, end_time=1795359000000,
        )
        calculate.assert_called_once_with(candles)

    def test_index_indicators_route_requires_server_side_token(self):
        response = self.client.get(
            "/api/trading/indstocks/indicators/NIFTY"
            "?interval=5minute&start_time=1795348000000&end_time=1795359000000"
        )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()["success"])


    def test_successful_connection_test_resolves_previous_token_alert(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                response = self.client.get("/api/trading/indstocks/test-connection")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["connection_tested"])
        self.assertTrue(any(
            "UPDATE jarvis_trading_alerts SET resolved_at" in str(call)
            for call in self.db.execute.call_args_list
        ))
        client_factory.return_value.test_connection.assert_called_once()

    def test_failed_connection_test_keeps_attention_alert_active(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client_factory.return_value.test_connection.side_effect = (
                    jarvis_app.INDstocksAPIError("provider detail", 500)
                )
                response = self.client.get("/api/trading/indstocks/test-connection")

        self.assertEqual(response.status_code, 502)
        self.assertFalse(response.get_json()["success"])
        calls = self.db.execute.call_args_list
        self.assertTrue(any(
            "INSERT INTO jarvis_trading_alerts" in str(call) for call in calls
        ))
        self.assertFalse(any(
            "UPDATE jarvis_trading_alerts SET resolved_at" in str(call)
            for call in calls
        ))
        alert_call = next(
            call for call in calls if "INSERT INTO jarvis_trading_alerts" in str(call)
        )
        self.assertNotIn("provider detail", str(alert_call))

    def test_broker_auth_rejection_persists_safe_owner_alert(self):
        for status_code in (401, 403):
            with self.subTest(status_code=status_code):
                self.db.reset_mock()
                with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
                    with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                        client_factory.return_value.get_index_security_id.side_effect = (
                            jarvis_app.INDstocksAPIError(
                                "Broker authentication rejected", status_code
                            )
                        )
                        response = self.client.get("/api/trading/indstocks/indices")

                self.assertEqual(response.status_code, 503)
                self.assertFalse(response.get_json()["success"])
                alert_calls = [
                    call for call in self.db.execute.call_args_list
                    if "INSERT INTO jarvis_trading_alerts" in str(call)
                ]
                self.assertTrue(alert_calls)
                self.assertIn("Broker authentication rejected", str(alert_calls[0]))
                self.assertNotIn("test-only-token", str(alert_calls[0]))

    def test_managed_broker_status_rejects_boolean_expiry_metadata(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        db = MagicMock()
        alerts = MagicMock()
        alerts.fetchall.return_value = []
        db.execute.side_effect = [
            alerts,
            MagicMock(fetchone=MagicMock(return_value={"expires_at": True})),
        ]
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["status_available"])
        self.assertEqual(payload["token_state"], "status_unavailable")
        self.assertIsNone(payload["token_expires_at"])
        self.assertIsNone(payload["token_expires_in_seconds"])
        self.assertFalse(payload["live_orders_enabled"])

    def test_managed_broker_status_handles_malformed_expiry_metadata(self):
        managed_env = {
            "INDSTOCKS_TOKEN_ENCRYPTION_KEY": "dGVzdC1rZXk=",
            "INDSTOCKS_CLIENT_ID": "client-id",
            "INDSTOCKS_MPIN": "1234",
            "INDSTOCKS_TOTP_SECRET": "BASE32SECRET",
        }
        db = MagicMock()
        alerts = MagicMock()
        alerts.fetchall.return_value = []
        db.execute.side_effect = [
            alerts,
            MagicMock(fetchone=MagicMock(return_value={"expires_at": "invalid"})),
        ]
        with patch.dict(os.environ, managed_env):
            with patch.object(jarvis_app, "get_db", return_value=db):
                response = self.client.get("/api/trading/indstocks/status")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertFalse(payload["status_available"])
        self.assertTrue(payload["alerts_available"])
        self.assertEqual(payload["token_state"], "status_unavailable")
        self.assertIsNone(payload["token_expires_at"])
        self.assertIsNone(payload["token_expires_in_seconds"])
        self.assertNotIn("invalid", response.get_data(as_text=True))
        self.assertFalse(payload["live_orders_enabled"])


    def test_trading_workspace_and_api_responses_are_never_cached(self):
        page = self.client.get("/trading")
        self.assertEqual(page.status_code, 200)
        self.assertEqual(page.headers.get("Cache-Control"), "no-store, max-age=0")
        self.assertEqual(page.headers.get("Pragma"), "no-cache")
        self.assertEqual(page.headers.get("Expires"), "0")

        api = self.client.get("/api/trading/cache-policy-probe")
        self.assertEqual(api.status_code, 404)
        self.assertEqual(api.headers.get("Cache-Control"), "no-store, max-age=0")
        self.assertEqual(api.headers.get("Pragma"), "no-cache")
        self.assertEqual(api.headers.get("Expires"), "0")


    def test_option_premium_indicators_route_returns_verified_contract_indicators(self):
        candles = [
            {"timestamp": 1795348200 + index * 300, "open": 100 + index,
             "high": 102 + index, "low": 99 + index,
             "close": 101 + index, "volume": 1000}
            for index in range(40)
        ]
        snapshot = {
            "status": "ready", "candle_count": 40, "latest_close": 140,
            "latest": {
                "rsi_14": 68.0, "ema_9": 138.0, "ema_20": 132.0,
                "macd_histogram": 1.5, "adx_14": 27.0,
                "supertrend": {"direction": "bullish"},
            },
        }
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.list_expiries.return_value = ["2026-12-01"]
                client.search_option_contracts.return_value = [{
                    "security_id": "12345", "option_type": "CE",
                    "trading_symbol": "NIFTY26DEC0125800CE",
                    "lot_size": 65, "strike_price": 25800,
                }]
                client.get_historical_candles.return_value = {
                    "candles": {"NFO_12345": candles}
                }
                with patch.object(
                    jarvis_app, "calculate_indicators", return_value=snapshot
                ) as calculate:
                    response = self.client.get(
                        "/api/trading/indstocks/option-indicators/NIFTY/2026-12-01"
                        "?security_id=12345&interval=5minute"
                        "&start_time=1795348000&end_time=1795359000"
                    )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["trading_symbol"], "NIFTY26DEC0125800CE")
        self.assertEqual(payload["security_id"], "12345")
        self.assertEqual(payload["candle_count"], 40)
        self.assertEqual(payload["indicators"], snapshot)
        self.assertIsNone(payload["probability"])
        self.assertEqual(
            payload["probability_status"],
            "historical_model_not_validated_for_live_contract",
        )
        client.get_historical_candles.assert_called_once_with(
            interval="5minute", scrip_codes=["NFO_12345"],
            start_time=1795348000, end_time=1795359000,
        )
        calculate.assert_called_once_with(candles)

    def test_option_premium_indicators_route_reports_no_candles_without_probability(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.list_expiries.return_value = ["2026-12-01"]
                client.search_option_contracts.return_value = [{
                    "security_id": "12345", "option_type": "PE",
                    "trading_symbol": "NIFTY26DEC0125800PE",
                    "lot_size": 65,
                }]
                client.get_historical_candles.return_value = {
                    "candles": {"NFO_12345": []}
                }
                response = self.client.get(
                    "/api/trading/indstocks/option-indicators/NIFTY/2026-12-01"
                    "?security_id=12345&start_time=1795348000&end_time=1795359000"
                )

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["candle_count"], 0)
        self.assertIsNone(payload["indicators"])
        self.assertIsNone(payload["probability"])
        self.assertEqual(payload["probability_status"], "insufficient_data")

    def test_option_premium_indicators_route_rejects_unverified_security_id(self):
        with patch.dict(os.environ, {"INDSTOCKS_ACCESS_TOKEN": "test-only-token"}):
            with patch.object(jarvis_app, "_indstocks_client") as client_factory:
                client = client_factory.return_value
                client.list_expiries.return_value = ["2026-12-01"]
                client.search_option_contracts.return_value = []
                response = self.client.get(
                    "/api/trading/indstocks/option-indicators/NIFTY/2026-12-01"
                    "?security_id=99999&start_time=1795348000&end_time=1795359000"
                )

        self.assertEqual(response.status_code, 400)
        self.assertIn("not part of the verified current option chain",
                      response.get_json()["error"])
        client.get_historical_candles.assert_not_called()


if __name__ == "__main__":
    unittest.main()
