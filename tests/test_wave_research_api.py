"""Contract tests for the read-only historical wave research endpoint."""
import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "jarvis-wave-route-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class HistoricalWaveResearchRouteTests(unittest.TestCase):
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
            session["jarvis_server_token"] = "wave-route-test-token"
            session["jarvis_session_id"] = "wave-route-test"

    def tearDown(self):
        self.config_patch.stop()
        self.session_patch.stop()
        self.db_patch.stop()

    def test_fetches_five_minute_history_in_provider_safe_chunks(self):
        provider = MagicMock()
        provider.get_index_security_id.return_value = {
            "underlying": "NIFTY",
            "exchange": "NSE",
            "security_id": 13,
        }
        provider.get_historical_candles.side_effect = [
            {"candles": {"NSE_13": [{
                "timestamp": 1790000000, "open": 25000, "high": 25010,
                "low": 24990, "close": 25005, "volume": 100,
            }]}},
            {"candles": {"NSE_13": [{
                "timestamp": 1790605000, "open": 25005, "high": 25015,
                "low": 24995, "close": 25010, "volume": 110,
            }]}},
        ]
        start = 1790000000000
        end = start + (8 * 24 * 60 * 60 * 1000)
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.get(
                f"/api/trading/indstocks/wave-research/NIFTY?start_time={start}&end_time={end}"
            )

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertTrue(body["success"])
        self.assertEqual(body["timeframe_minutes"], 5)
        self.assertEqual(body["candle_count"], 2)
        self.assertEqual(body["mode"], "read_only")
        self.assertFalse(body["live_orders_enabled"])
        self.assertEqual(provider.get_historical_candles.call_count, 2)
        for call in provider.get_historical_candles.call_args_list:
            self.assertEqual(call.kwargs["interval"], "5minute")
            self.assertEqual(call.kwargs["scrip_codes"], ["NSE_13"])
            self.assertLessEqual(
                call.kwargs["end_time"] - call.kwargs["start_time"],
                7 * 24 * 60 * 60 * 1000,
            )

    def test_rejects_non_five_minute_interval(self):
        provider = MagicMock()
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.get(
                "/api/trading/indstocks/wave-research/NIFTY?interval=15minute"
            )
        self.assertEqual(response.status_code, 400)
        provider.get_index_security_id.assert_not_called()

    def test_rejects_history_range_over_sixty_days(self):
        provider = MagicMock()
        start = 1790000000000
        end = start + (61 * 24 * 60 * 60 * 1000)
        with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
            response = self.client.get(
                f"/api/trading/indstocks/wave-research/SENSEX?start_time={start}&end_time={end}"
            )
        self.assertEqual(response.status_code, 400)
        provider.get_index_security_id.assert_not_called()


if __name__ == "__main__":
    unittest.main()
