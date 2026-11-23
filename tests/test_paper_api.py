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


if __name__ == "__main__":
    unittest.main()
