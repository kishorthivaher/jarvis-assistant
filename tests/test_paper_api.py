"""Route-level security regression tests for paper trading APIs."""

import os
import unittest
from unittest.mock import MagicMock, patch

# Import the Flask app without initializing or contacting the configured database.
os.environ.setdefault("SECRET_KEY", "paper-api-test-secret")
os.environ["JARVIS_SKIP_STARTUP"] = "1"

import app as app_module


class PaperTradingAPISecurityTests(unittest.TestCase):
    def setUp(self):
        app_module.app.config.update(TESTING=True)
        self.client = app_module.app.test_client()
        self.csrf_token = "c" * 48
        self.service = MagicMock()
        self.service.open_trade.return_value = {
            "success": True,
            "mode": "PAPER",
            "live_orders_enabled": False,
            "ledger": {"positions": []},
        }
        self.login_patch = patch.object(
            app_module, "is_server_session_valid", return_value=True
        )
        self.login_patch.start()
        self.addCleanup(self.login_patch.stop)
        self.service_patch = patch.object(
            app_module, "_paper_service_for_owner", return_value=self.service
        )
        self.service_patch.start()
        self.addCleanup(self.service_patch.stop)
        self.audit_patch = patch.object(app_module, "log_audit")
        self.audit_patch.start()
        self.addCleanup(self.audit_patch.stop)
        with self.client.session_transaction() as sess:
            sess["jarvis_authenticated"] = True
            sess["jarvis_server_token"] = "valid-test-server-session"
            sess["jarvis_session_id"] = "owner-test"
            sess["paper_trading_csrf_token"] = self.csrf_token

        self.store = MagicMock()
        self.store.acquire_owner_lock.return_value = True
        self.store.list_trades.return_value = []
        self.store.save_settings.return_value = {
            "starting_capital": "20000",
            "reserve_amount": "4000",
            "max_trade_loss_amount": "500",
            "daily_loss_limit_amount": "1000",
        }
        self.store_patch = patch.object(
            app_module, "_paper_store_for_owner",
            return_value=(self.store, "owner-test"),
        )
        self.store_patch.start()
        self.addCleanup(self.store_patch.stop)

    def payload(self):
        return {
            "symbol": "NIFTY26DEC25000CE",
            "side": "CE",
            "entry_price": "100",
            "stop_price": "95",
            "target_price": "112",
            "lot_size": 25,
            "lots": 1,
            "entry_charges": "10",
            "exit_charges_estimate": "10",
            "slippage_per_unit": "0.10",
        }

    def post_trade(self, *, origin="http://localhost", csrf=None):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        if csrf is not None:
            headers["X-Jarvis-CSRF-Token"] = csrf
        return self.client.post(
            "/api/trading/paper/trades", json=self.payload(), headers=headers
        )

    def post_monitor(self, *, origin="http://localhost", csrf=None):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        if csrf is not None:
            headers["X-Jarvis-CSRF-Token"] = csrf
        return self.client.post(
            "/api/trading/paper/monitor", json={}, headers=headers
        )

    def put_settings(self, *, origin="http://localhost", csrf=None):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        if csrf is not None:
            headers["X-Jarvis-CSRF-Token"] = csrf
        return self.client.put(
            "/api/trading/paper/settings",
            json={
                "starting_capital": "20000",
                "reserve_amount": "4000",
                "max_trade_loss_amount": "500",
                "daily_loss_limit_amount": "1000",
            },
            headers=headers,
        )

    def test_settings_update_rejects_missing_csrf(self):
        response = self.put_settings(csrf=None)
        self.assertEqual(response.status_code, 403)
        self.store.acquire_owner_lock.assert_not_called()
        self.store.save_settings.assert_not_called()

    def test_settings_update_rejects_cross_origin(self):
        response = self.put_settings(
            origin="https://attacker.example", csrf=self.csrf_token
        )
        self.assertEqual(response.status_code, 403)
        self.store.acquire_owner_lock.assert_not_called()

    def test_settings_update_returns_conflict_when_owner_lock_busy(self):
        self.store.acquire_owner_lock.return_value = False
        response = self.put_settings(csrf=self.csrf_token)
        self.assertEqual(response.status_code, 409)
        self.store.save_settings.assert_not_called()
        self.store.release_owner_lock.assert_not_called()

    def test_settings_update_refuses_when_open_positions_exist(self):
        self.store.list_trades.return_value = [{"trade_id": "paper_open_01"}]
        response = self.put_settings(csrf=self.csrf_token)
        self.assertEqual(response.status_code, 409)
        self.store.save_settings.assert_not_called()
        self.store.release_owner_lock.assert_called_once_with(
            "owner-test", unittest.mock.ANY
        )

    def test_settings_update_releases_lock_when_save_fails(self):
        self.store.save_settings.side_effect = RuntimeError("database unavailable")
        response = self.put_settings(csrf=self.csrf_token)
        self.assertEqual(response.status_code, 503)
        self.store.release_owner_lock.assert_called_once_with(
            "owner-test", unittest.mock.ANY
        )

    def test_settings_update_rejects_open_position_in_first_page_before_saving(self):
        self.store.list_trades.return_value = [
            {"trade_id": "paper_open_01", "status": "OPEN"}
        ]
        response = self.put_settings(csrf=self.csrf_token)
        self.assertEqual(response.status_code, 409)
        self.store.list_trades.assert_called_once_with(
            "owner-test", status="OPEN", limit=500, offset=0
        )
        self.store.save_settings.assert_not_called()

    def test_settings_update_saves_and_releases_owner_lock(self):
        response = self.put_settings(csrf=self.csrf_token)
        self.assertEqual(response.status_code, 200)
        self.store.save_settings.assert_called_once()
        self.store.release_owner_lock.assert_called_once_with(
            "owner-test", unittest.mock.ANY
        )

    def test_auto_exit_monitor_rejects_missing_csrf(self):
        response = self.post_monitor(csrf=None)
        self.assertEqual(response.status_code, 403)
        self.service.close_trade.assert_not_called()

    def test_auto_exit_monitor_closes_target_using_verified_nfo_ltp(self):
        from datetime import datetime, timezone

        class MarketTime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value

        self.store.list_trades.return_value = [{
            "trade_id": "paper_target_01",
            "trade": {"open_args": {
                "side": "CE", "stop_price": "95", "target_price": "112",
            }},
        }]
        self.store.list_recommendations.return_value = [{
            "status": "APPLIED", "underlying": "NIFTY",
            "option_symbol": "NIFTY26DEC25000CE",
            "recommendation": {"paper_trade_id": "paper_target_01"},
        }]
        market = MagicMock()
        market.list_expiries.return_value = ["2026-12-01"]
        market.search_option_contracts.return_value = [{
            "security_id": "51011", "trading_symbol": "NIFTY26DEC25000CE",
            "option_type": "CE", "strike_price": 25000,
        }]
        market.get_ltp_quotes.return_value = {
            "quotes": {"NFO_51011": {"live_price": 113}}
        }
        with patch.object(app_module, "datetime", MarketTime), \
             patch.object(app_module, "_indstocks_configured", return_value=True), \
             patch.object(app_module, "_indstocks_client", return_value=market):
            response = self.post_monitor(csrf=self.csrf_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["closed_count"], 1)
        self.service.close_trade.assert_called_once()
        kwargs = self.service.close_trade.call_args.kwargs
        self.assertEqual(kwargs["trade_id"], "paper_target_01")
        self.assertEqual(kwargs["exit_reason"], "TARGET")
        self.assertEqual(kwargs["exit_price"], 113)
        self.assertFalse(response.get_json()["live_orders_enabled"])

    def test_auto_exit_monitor_uses_bse_option_chain_for_sensex(self):
        from datetime import datetime, timezone

        class MarketTime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value

        self.store.list_trades.return_value = [{
            "trade_id": "paper_sensex_target",
            "trade": {"open_args": {
                "side": "CE", "stop_price": "95", "target_price": "112",
            }},
        }]
        self.store.list_recommendations.return_value = [{
            "status": "APPLIED", "underlying": "SENSEX",
            "option_symbol": "SENSEX26DEC2580000CE",
            "recommendation": {"paper_trade_id": "paper_sensex_target"},
        }]
        market = MagicMock()
        market.list_expiries.return_value = ["2026-12-01"]
        market.search_option_contracts.return_value = [{
            "security_id": "61001", "trading_symbol": "SENSEX26DEC2580000CE",
            "option_type": "CE", "strike_price": 80000,
        }]
        market.get_index_security_id.return_value = {
            "exchange": "BSE", "security_id": "40000003",
        }
        market.get_option_chain.return_value = {
            "strikes": {"80000": {"ce": {"last_price": 114}}}
        }
        with patch.object(app_module, "datetime", MarketTime), \
             patch.object(app_module, "_indstocks_configured", return_value=True), \
             patch.object(app_module, "_indstocks_client", return_value=market):
            response = self.post_monitor(csrf=self.csrf_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["closed_count"], 1)
        market.get_option_chain.assert_called_once_with(
            exchange="BSE", underlying_scrip="40000003",
            expiry="2026-12-01", strike_count=100,
        )
        market.get_ltp_quotes.assert_not_called()
        self.assertEqual(
            self.service.close_trade.call_args.kwargs["exit_reason"], "TARGET"
        )
        self.assertEqual(
            self.service.close_trade.call_args.kwargs["exit_price"], 114
        )

    def test_auto_exit_monitor_closes_stop_loss_using_verified_nfo_ltp(self):
        from datetime import datetime, timezone

        class MarketTime(datetime):
            @classmethod
            def now(cls, tz=None):
                value = datetime(2026, 11, 25, 5, 0, tzinfo=timezone.utc)
                return value.astimezone(tz) if tz else value

        self.store.list_trades.return_value = [{
            "trade_id": "paper_stop_01",
            "trade": {"open_args": {
                "side": "PE", "stop_price": "95", "target_price": "112",
            }},
        }]
        self.store.list_recommendations.return_value = [{
            "status": "APPLIED", "underlying": "BANKNIFTY",
            "option_symbol": "BANKNIFTY26DEC25000PE",
            "recommendation": {"paper_trade_id": "paper_stop_01"},
        }]
        market = MagicMock()
        market.list_expiries.return_value = ["2026-12-01"]
        market.search_option_contracts.return_value = [{
            "security_id": "51012", "trading_symbol": "BANKNIFTY26DEC25000PE",
            "option_type": "PE", "strike_price": 25000,
        }]
        market.get_ltp_quotes.return_value = {
            "quotes": {"NFO_51012": {"live_price": 94}}
        }
        with patch.object(app_module, "datetime", MarketTime), \
             patch.object(app_module, "_indstocks_configured", return_value=True), \
             patch.object(app_module, "_indstocks_client", return_value=market):
            response = self.post_monitor(csrf=self.csrf_token)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json()["closed_count"], 1)
        kwargs = self.service.close_trade.call_args.kwargs
        self.assertEqual(kwargs["exit_reason"], "STOP_LOSS")
        self.assertEqual(kwargs["exit_price"], 94)

    def test_close_route_rejects_missing_csrf(self):
        response = self.client.post(
            "/api/trading/paper/trades/paper_existing_01/close",
            json={"exit_price": "105"},
            headers={"Origin": "http://localhost"},
        )
        self.assertEqual(response.status_code, 403)
        self.service.close_trade.assert_not_called()

    def test_close_route_accepts_valid_csrf(self):
        self.service.close_trade.return_value = {
            "success": True,
            "mode": "PAPER",
            "live_orders_enabled": False,
        }
        response = self.client.post(
            "/api/trading/paper/trades/paper_existing_01/close",
            json={"exit_price": "105"},
            headers={
                "Origin": "http://localhost",
                "X-Jarvis-CSRF-Token": self.csrf_token,
            },
        )
        self.assertEqual(response.status_code, 200)
        self.service.close_trade.assert_called_once()

    def test_rejects_missing_origin(self):
        response = self.post_trade(origin=None, csrf=self.csrf_token)
        self.assertEqual(response.status_code, 403)
        self.service.open_trade.assert_not_called()

    def test_rejects_cross_origin_even_with_valid_csrf_token(self):
        response = self.post_trade(
            origin="https://attacker.example", csrf=self.csrf_token
        )
        self.assertEqual(response.status_code, 403)
        self.service.open_trade.assert_not_called()

    def test_rejects_missing_csrf_token_from_same_origin(self):
        response = self.post_trade(origin="http://localhost", csrf=None)
        self.assertEqual(response.status_code, 403)
        self.service.open_trade.assert_not_called()

    def test_rejects_invalid_csrf_token_from_same_origin(self):
        response = self.post_trade(
            origin="http://localhost", csrf="wrong-token"
        )
        self.assertEqual(response.status_code, 403)
        self.service.open_trade.assert_not_called()

    def test_accepts_valid_same_origin_csrf_and_authenticated_session(self):
        response = self.post_trade(
            origin="http://localhost", csrf=self.csrf_token
        )
        self.assertEqual(response.status_code, 201)
        self.service.open_trade.assert_called_once()
        self.assertFalse(response.get_json()["live_orders_enabled"])

    def test_rejects_unauthenticated_session_before_mutation(self):
        with self.client.session_transaction() as sess:
            sess.clear()
        response = self.post_trade(
            origin="http://localhost", csrf=self.csrf_token
        )
        self.assertEqual(response.status_code, 401)
        self.service.open_trade.assert_not_called()


    def test_apply_rejects_browser_watchlist_hint_before_any_ledger_mutation(self):
        self.store.get_recommendation.return_value = {
            "recommendation_id": "rec_watchlist_001",
            "status": "PENDING",
            "underlying": "NIFTY",
            "option_symbol": "NIFTY26DEC25000CE",
            "recommendation": {
                "record_type": "WATCHLIST",
                "client_indicator_votes_untrusted": 5,
                "evidence_trust_level": "UNTRUSTED_CLIENT_HINT",
            },
        }
        response = self.client.post(
            "/api/trading/paper/recommendations/rec_watchlist_001/apply",
            json={},
            headers={
                "Origin": "http://localhost",
                "X-Jarvis-CSRF-Token": self.csrf_token,
            },
        )
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.get_json()["decision"], "NO_TRADE")
        self.assertIn(
            "CLIENT_WATCHLIST_HINT_IS_NOT_A_SERVER_RECOMMENDATION",
            response.get_json()["blockers"],
        )
        self.store.transition_recommendation.assert_not_called()
        self.service.open_trade.assert_not_called()


    def test_risk_preview_returns_server_ledger_result_without_opening_trade(self):
        self.service.preview_trade.return_value = {
            "success": True, "approved": True, "decision": "RISK_CHECK_PASSED",
            "preview_only": True, "mode": "PAPER", "live_orders_enabled": False,
            "risk": {"estimated_max_loss": "100.00"},
        }
        response = self.client.post(
            "/api/trading/paper/risk-preview",
            json={
                "underlying": "NIFTY", "symbol": "NIFTY26DEC25000CE",
                "side": "CE", "entry_price": "100", "stop_price": "90",
                "target_price": "105", "lot_size": 10, "lots": 1,
                "entry_charges": "10", "exit_charges_estimate": "10",
                "slippage_per_unit": "0.10",
            },
            headers={"Origin": "http://localhost", "X-Jarvis-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["approved"])
        self.assertTrue(response.get_json()["preview_only"])
        self.service.preview_trade.assert_called_once()
        self.service.open_trade.assert_not_called()

    def test_combined_provider_risk_preview_rejects_cross_origin_before_provider_access(self):
        with patch.object(app_module, "_indstocks_configured", return_value=True):
            response = self.client.post(
                "/api/trading/indstocks/decision-context/NIFTY/2026-12-03",
                json={"direction": "LONG_CALL", "strike_price": 26000,
                      "lots": 1, "entry_charges": "10",
                      "exit_charges_estimate": "10", "slippage_per_unit": "0.1"},
                headers={
                    "Origin": "https://attacker.example",
                    "X-Jarvis-CSRF-Token": self.csrf_token,
                },
            )
        self.assertEqual(response.status_code, 403)
        self.assertIn("SAME_ORIGIN_REQUEST_REQUIRED", response.get_json()["blockers"])
        self.service.preview_trade.assert_not_called()

    def test_risk_preview_rejects_cross_origin(self):
        response = self.client.post(
            "/api/trading/paper/risk-preview", json={},
            headers={"Origin": "https://attacker.example", "X-Jarvis-CSRF-Token": self.csrf_token},
        )
        self.assertEqual(response.status_code, 403)
        self.service.preview_trade.assert_not_called()


    def post_research_dataset(self, payload=None, *, origin="http://localhost", csrf=None):
        headers = {}
        if origin is not None:
            headers["Origin"] = origin
        if csrf is not None:
            headers["X-Jarvis-CSRF-Token"] = csrf
        return self.client.post(
            "/api/trading/indstocks/research-dataset/NIFTY/2026-10-29",
            json=payload if payload is not None else {
                "strike_price": 26000, "option_type": "CE",
                "start_time": 1793250000000, "end_time": 1793253000000,
                "round_trip_cost": 20, "slippage_bps": 5,
            },
            headers=headers,
        )

    def test_research_dataset_rejects_cross_origin_before_provider_access(self):
        with patch.object(app_module, "_indstocks_configured", return_value=True):
            response = self.post_research_dataset(
                origin="https://attacker.example", csrf=self.csrf_token
            )
        self.assertEqual(response.status_code, 403)
        self.assertIn("SAME_ORIGIN_REQUEST_REQUIRED", response.get_json()["blockers"])

    def test_research_dataset_rejects_missing_csrf_before_provider_access(self):
        with patch.object(app_module, "_indstocks_configured", return_value=True):
            response = self.post_research_dataset(csrf=None)
        self.assertEqual(response.status_code, 403)

    def test_research_dataset_requires_explicit_cost_and_slippage(self):
        with patch.object(app_module, "_indstocks_configured", return_value=True):
            response = self.post_research_dataset(
                {"strike_price": 26000, "option_type": "CE",
                 "start_time": 1793250000000, "end_time": 1793253000000},
                csrf=self.csrf_token,
            )
        self.assertEqual(response.status_code, 400)
        self.assertTrue(any(
            item.startswith("RESEARCH_DATASET_FIELDS_MISSING:")
            for item in response.get_json()["blockers"]
        ))

    def test_research_dataset_returns_read_only_insufficient_data_without_probability(self):
        candles = {
            "underlying": "NIFTY", "expiry": "2026-10-29",
            "strike_price": 26000, "option_type": "CE",
            "trading_symbol": "NIFTY26OCT2926000CE", "lot_size": 65,
            "candles": [{"timestamp": 1793251200, "open": 100, "high": 102,
                         "low": 99, "close": 101, "volume": 50}],
        }
        dataset = {"status": "insufficient_data", "rows": [], "excluded": {}}
        with patch.object(app_module, "_indstocks_configured", return_value=True), \\
             patch.object(app_module, "_indstocks_client", return_value=MagicMock()), \\
             patch.object(app_module, "fetch_expired_option_premium_candles",
                          return_value=candles) as fetch_candles, \\
             patch.object(app_module, "build_target_before_stop_dataset",
                          return_value=dataset) as build_dataset:
            response = self.post_research_dataset(csrf=self.csrf_token)

        self.assertEqual(response.status_code, 200)
        body = response.get_json()
        self.assertEqual(body["status"], "insufficient_data")
        self.assertIsNone(body["probability"])
        self.assertFalse(body["model_training_enabled"])
        self.assertFalse(body["approval_granted"])
        self.assertEqual(body["decision"], "NO_TRADE")
        self.assertFalse(body["live_orders_enabled"])
        self.assertEqual(body["mode"], "READ_ONLY_RESEARCH")
        fetch_candles.assert_called_once()
        build_dataset.assert_called_once()
        self.assertEqual(build_dataset.call_args.kwargs["quantity"], 65)

    def test_research_dataset_rejects_window_after_expiry_before_provider_access(self):
        payload = {
            "strike_price": 26000, "option_type": "CE",
            "start_time": 1793250000000, "end_time": 1794000000000,
            "round_trip_cost": 20, "slippage_bps": 5,
        }
        with patch.object(app_module, "_indstocks_configured", return_value=True), \\
             patch.object(app_module, "fetch_expired_option_premium_candles") as fetch_candles:
            response = self.post_research_dataset(payload, csrf=self.csrf_token)
        self.assertEqual(response.status_code, 400)
        fetch_candles.assert_not_called()

    def test_recommendation_history_marks_watchlist_as_apply_locked(self):
        self.store.list_recommendations.return_value = [{
            "recommendation_id": "rec_watchlist_001",
            "status": "PENDING",
            "underlying": "NIFTY",
            "option_symbol": "NIFTY26DEC25000CE",
            "recommendation": {
                "record_type": "WATCHLIST",
                "probability": None,
                "probability_status": "unavailable_not_live_validated",
            },
        }]
        response = self.client.get("/api/trading/paper/recommendations?limit=20&offset=0")
        self.assertEqual(response.status_code, 200)
        item = response.get_json()["recommendations"][0]
        self.assertFalse(item["apply_ready"])
        self.assertIn(
            "CLIENT_WATCHLIST_HINT_IS_NOT_A_SERVER_RECOMMENDATION",
            item["apply_blockers"],
        )

if __name__ == "__main__":
    unittest.main()
