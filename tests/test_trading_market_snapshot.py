"""Tests for the read-only three-index market overview endpoint."""
import os
import unittest
from datetime import datetime
from unittest.mock import MagicMock, patch
from zoneinfo import ZoneInfo

with patch.dict(os.environ, {"SECRET_KEY": "jarvis-market-test-secret", "JARVIS_SKIP_STARTUP": "1"}):
    import app as jarvis_app


class MarketOverviewTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        self.db_patch = patch.object(jarvis_app, "get_db", return_value=MagicMock())
        self.session_patch = patch.object(jarvis_app, "is_server_session_valid", return_value=True)
        self.db_patch.start()
        self.session_patch.start()
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "market-overview-test-token"

    def tearDown(self):
        self.session_patch.stop()
        self.db_patch.stop()

    def test_regular_session_excludes_weekends_holidays_and_close(self):
        ist = ZoneInfo("Asia/Kolkata")
        self.assertTrue(jarvis_app._is_regular_indian_market_session(datetime(2026, 11, 25, 10, 0, tzinfo=ist)))
        self.assertFalse(jarvis_app._is_regular_indian_market_session(datetime(2026, 11, 24, 10, 0, tzinfo=ist)))
        self.assertFalse(jarvis_app._is_regular_indian_market_session(datetime(2026, 11, 28, 10, 0, tzinfo=ist)))
        self.assertFalse(jarvis_app._is_regular_indian_market_session(datetime(2026, 11, 25, 15, 30, tzinfo=ist)))

    def test_snapshot_returns_three_index_prices_in_one_provider_request(self):
        provider = MagicMock()
        provider.list_index_instruments.return_value = [
            {"exchange": "NSE", "index_name": "NIFTY 50", "security_id": "40000001"},
            {"exchange": "NSE", "index_name": "NIFTY BANK", "security_id": "40000002"},
            {"exchange": "BSE", "index_name": "SENSEX", "security_id": "40000003"},
        ]
        provider.get_full_quotes.return_value = {"quotes": {
            "NSE_40000001": {"live_price": 26000.5, "day_change_percentage": 0.4},
            "NSE_40000002": {"live_price": 59000.0, "day_change_percentage": -0.2},
            "BSE_40000003": {"live_price": 85000.0, "day_change_percentage": 0.1},
        }}
        jarvis_app._MARKET_INDEX_CACHE.update({"expires_at": 0.0, "indices": None})
        with patch.object(jarvis_app, "_indstocks_configured", return_value=True):
            with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
                response = self.client.get("/api/trading/indstocks/market-snapshot")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual([item["underlying"] for item in payload["indices"]], ["NIFTY", "BANKNIFTY", "SENSEX"])
        self.assertEqual(payload["indices"][0]["live_price"], 26000.5)
        self.assertEqual(payload["mode"], "read_only")
        provider.get_full_quotes.assert_called_once_with(["NSE_40000001", "NSE_40000002", "BSE_40000003"])

    def test_snapshot_accepts_bank_nifty_alias_from_instrument_master(self):
        provider = MagicMock()
        provider.list_index_instruments.return_value = [
            {"exchange": "NSE", "index_name": "NIFTY 50", "security_id": "40000001"},
            {"exchange": "NSE", "index_name": "BANK NIFTY", "security_id": "40000002"},
            {"exchange": "BSE", "index_name": "SENSEX", "security_id": "40000003"},
        ]
        provider.get_full_quotes.return_value = {"quotes": {
            "NSE_40000001": {"live_price": 26000.5, "day_change_percentage": 0.4},
            "NSE_40000002": {"live_price": 59000.0, "day_change_percentage": -0.2},
            "BSE_40000003": {"live_price": 85000.0, "day_change_percentage": 0.1},
        }}
        jarvis_app._MARKET_INDEX_CACHE.update({"expires_at": 0.0, "indices": None})
        with patch.object(jarvis_app, "_indstocks_configured", return_value=True):
            with patch.object(jarvis_app, "_indstocks_client", return_value=provider):
                response = self.client.get("/api/trading/indstocks/market-snapshot")
        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual([item["underlying"] for item in payload["indices"]], ["NIFTY", "BANKNIFTY", "SENSEX"])
        provider.get_full_quotes.assert_called_once_with(["NSE_40000001", "NSE_40000002", "BSE_40000003"])

    def test_snapshot_requires_configured_read_only_token(self):
        with patch.object(jarvis_app, "_indstocks_configured", return_value=False):
            with patch.object(jarvis_app, "_indstocks_client") as provider:
                response = self.client.get("/api/trading/indstocks/market-snapshot")
        self.assertEqual(response.status_code, 503)
        provider.assert_not_called()


if __name__ == "__main__":
    unittest.main()
