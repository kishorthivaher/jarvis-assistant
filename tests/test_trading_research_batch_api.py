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


if __name__ == "__main__":
    unittest.main()
