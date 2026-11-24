"""Route tests for the read-only multi-expiry INDstocks research API."""
import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-research-route-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class TradingResearchBatchRouteTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        self.db = MagicMock()
        self.db_patch = patch.object(jarvis_app, "get_db", return_value=self.db)
        self.session_patch = patch.object(
            jarvis_app, "is_server_session_valid", return_value=True
        )
        self.config_patch = patch.object(
            jarvis_app, "_indstocks_configured", return_value=True
        )
        self.db_patch.start()
        self.session_patch.start()
        self.config_patch.start()
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "research-route-test-token"
            session["jarvis_session_id"] = "research-route-test"

    def tearDown(self):
        self.config_patch.stop()
        self.session_patch.stop()
        self.db_patch.stop()

    def payload(self, contracts=None):
        return {
            "contracts": contracts or [
                {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000CE"},
                {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000PE"},
            ],
            "interval": "5minute",
            "start_time": 1000,
            "end_time": 2000,
            "round_trip_cost": 20,
            "slippage_bps": 5,
        }

    def test_same_expiry_contracts_are_verified_and_fetched_as_one_group(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.return_value = [
            {
                "trading_symbol": "NIFTY26NOV25000CE",
                "option_type": "CE",
                "strike_price": 25000,
                "lot_size": 75,
            },
            {
                "trading_symbol": "NIFTY26NOV25000PE",
                "option_type": "PE",
                "strike_price": 25000,
                "lot_size": 75,
            },
        ]
        provider.get_expired_contract_candles.return_value = {
            "candles": {
                "NIFTY26NOV25000CE": [],
                "NIFTY26NOV25000PE": [],
            }
        }
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload(),
            )

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["success"])
        self.assertEqual(body["expiry_count"], 1)
        self.assertEqual(body["evaluation"]["contract_count"], 2)
        self.assertTrue(all(
            row["probability"] is None
            for row in body["evaluation"]["processed_contracts"]
        ))
        provider.get_expired_option_contracts.assert_called_once_with(
            "NIFTY", "2026-11-19"
        )
        provider.get_expired_contract_candles.assert_called_once()
        args = provider.get_expired_contract_candles.call_args.kwargs
        self.assertEqual(
            set(args["trading_symbols"]),
            {"NIFTY26NOV25000CE", "NIFTY26NOV25000PE"},
        )
        self.assertEqual(args["segment"], "NFO")
        self.assertFalse(body["live_orders_enabled"])

    def test_duplicate_contract_is_rejected_before_provider_access(self):
        provider = MagicMock()
        duplicated = [
            {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000CE"},
            {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000CE"},
        ]
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload(duplicated),
            )
        self.assertEqual(response.status_code, 400)
        provider.get_expired_option_contracts.assert_not_called()
        provider.get_expired_contract_candles.assert_not_called()

    def test_unverified_symbol_is_rejected_without_historical_fetch(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.return_value = []
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload([
                    {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000CE"}
                ]),
            )
        self.assertEqual(response.status_code, 400)
        provider.get_expired_contract_candles.assert_not_called()


    def test_multiple_expiries_fetch_separate_contract_groups(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.side_effect = [
            [{
                "trading_symbol": "NIFTY26NOV25000CE",
                "option_type": "CE",
                "strike_price": 25000,
                "lot_size": 75,
            }],
            [{
                "trading_symbol": "NIFTY26DEC25000PE",
                "option_type": "PE",
                "strike_price": 25000,
                "lot_size": 75,
            }],
        ]
        provider.get_expired_contract_candles.side_effect = [
            {"candles": {"NIFTY26NOV25000CE": []}},
            {"candles": {"NIFTY26DEC25000PE": []}},
        ]
        contracts = [
            {"expiry": "2026-11-19", "trading_symbol": "NIFTY26NOV25000CE"},
            {"expiry": "2026-12-17", "trading_symbol": "NIFTY26DEC25000PE"},
        ]
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload(contracts),
            )
        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["expiry_count"], 2)
        self.assertEqual(body["evaluation"]["contract_count"], 2)
        self.assertEqual(provider.get_expired_option_contracts.call_count, 2)
        self.assertEqual(provider.get_expired_contract_candles.call_count, 2)
        calls = provider.get_expired_contract_candles.call_args_list
        self.assertEqual(calls[0].kwargs["trading_symbols"], ["NIFTY26NOV25000CE"])
        self.assertEqual(calls[1].kwargs["trading_symbols"], ["NIFTY26DEC25000PE"])

    def test_sensex_batch_uses_bfo_segment(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.return_value = [{
            "trading_symbol": "SENSEX26NOV80000CE",
            "option_type": "CE",
            "strike_price": 80000,
            "lot_size": 20,
        }]
        provider.get_expired_contract_candles.return_value = {
            "candles": {"SENSEX26NOV80000CE": []}
        }
        contracts = [{
            "expiry": "2026-11-19",
            "trading_symbol": "SENSEX26NOV80000CE",
        }]
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/SENSEX",
                json=self.payload(contracts),
            )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            provider.get_expired_contract_candles.call_args.kwargs["segment"],
            "BFO",
        )

    def test_missing_verified_lot_size_blocks_historical_fetch(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.return_value = [{
            "trading_symbol": "NIFTY26NOV25000CE",
            "option_type": "CE",
            "strike_price": 25000,
        }]
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload([{
                    "expiry": "2026-11-19",
                    "trading_symbol": "NIFTY26NOV25000CE",
                }]),
            )
        self.assertEqual(response.status_code, 400)
        self.assertIn("lot size", response.get_json()["error"].lower())
        provider.get_expired_contract_candles.assert_not_called()

    def test_broker_auth_failure_returns_service_unavailable_and_alerts_owner(self):
        provider = MagicMock()
        provider.get_expired_option_contracts.side_effect = (
            jarvis_app.INDstocksAPIError("Broker authentication rejected", 401)
        )
        with (
            patch.object(jarvis_app, "_indstocks_client", return_value=provider),
            patch.object(jarvis_app, "_record_indstocks_owner_alert") as alert,
        ):
            response = self.client.post(
                "/api/trading/indstocks/research-batch/NIFTY",
                json=self.payload([{
                    "expiry": "2026-11-19",
                    "trading_symbol": "NIFTY26NOV25000CE",
                }]),
            )
        self.assertEqual(response.status_code, 503)
        self.assertFalse(response.get_json()["success"])
        alert.assert_called_once()



if __name__ == "__main__":
    unittest.main()
