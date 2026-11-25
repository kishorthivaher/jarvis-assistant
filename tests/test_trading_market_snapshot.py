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
            {"exchange": "NSE", "index_name": "BANK NIFTY", "security_id": "40000002"},
            {"exchange": "BSE", "index_name": "SENSEX", "security_id": "40000003"},
        ]
        provider.get_index_ltp_quotes.return_value = {"quotes": {
            "NIFTY": {"live_price": 26000.5},
            "BANKNIFTY": {"live_price": 59000.0},
            "SENSEX": {"live_price": 85000.0},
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
        provider.get_index_ltp_quotes.assert_called_once_with([
            {"underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"},
            {"underlying": "BANKNIFTY", "exchange": "NSE", "security_id": "40000002"},
            {"underlying": "SENSEX", "exchange": "BSE", "security_id": "40000003"},
        ])

    def test_snapshot_requires_configured_read_only_token(self):
        with patch.object(jarvis_app, "_indstocks_configured", return_value=False):
            with patch.object(jarvis_app, "_indstocks_client") as provider:
                response = self.client.get("/api/trading/indstocks/market-snapshot")
        self.assertEqual(response.status_code, 503)
        provider.assert_not_called()

    def test_index_websocket_subscribes_to_nse_and_bse_index_segments(self):
        import json
        from trading.brokers.indstocks import INDstocksReadOnlyClient
        connection = MagicMock()
        connection.recv.side_effect = [
            json.dumps({"mode": "ltp", "instrument": "40000001", "data": {"ltp": 26001.25}}),
            json.dumps({"mode": "ltp", "instrument": "40000002", "data": {"ltp": 59001.5}}),
            json.dumps({"mode": "ltp", "instrument": "40000003", "data": {"ltp": 85001.75}}),
        ]
        client = INDstocksReadOnlyClient(token_provider=lambda: "test-token")
        with patch("trading.brokers.indstocks.websocket.create_connection", return_value=connection) as connect:
            result = client.get_index_ltp_quotes([
                {"underlying": "NIFTY", "exchange": "NSE", "security_id": "40000001"},
                {"underlying": "BANKNIFTY", "exchange": "NSE", "security_id": "40000002"},
                {"underlying": "SENSEX", "exchange": "BSE", "security_id": "40000003"},
            ])
        self.assertEqual(result["quotes"]["NIFTY"]["live_price"], 26001.25)
        self.assertEqual(result["quotes"]["BANKNIFTY"]["live_price"], 59001.5)
        self.assertEqual(result["quotes"]["SENSEX"]["live_price"], 85001.75)
        connect.assert_called_once()
        self.assertIn("Authorization: test-token", connect.call_args.kwargs["header"])
        subscription = json.loads(connection.send.call_args.args[0])
        self.assertEqual(subscription["instruments"], ["NIDX:40000001", "NIDX:40000002", "BIDX:40000003"])
        connection.close.assert_called_once()

if __name__ == "__main__":
    unittest.main()
