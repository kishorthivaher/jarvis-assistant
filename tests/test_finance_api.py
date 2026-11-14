"""Authenticated API tests for the expense and trading tracker."""
import os
import unittest
from unittest.mock import MagicMock, patch

with patch.dict(os.environ, {
    "SECRET_KEY": "finance-api-test-secret",
    "JARVIS_SKIP_STARTUP": "1",
}):
    import app as jarvis_app


class FinanceApiTests(unittest.TestCase):
    def setUp(self):
        self.client = jarvis_app.app.test_client()
        self.database = MagicMock()
        self.owner_id = "test-owner"
        self.auth_patches = [
            patch.object(jarvis_app, "is_server_session_valid", return_value=True),
            patch.object(jarvis_app, "get_db", return_value=self.database),
            patch.object(jarvis_app, "_device_owner_id", return_value=self.owner_id),
        ]
        for item in self.auth_patches:
            item.start()
        self.addCleanup(self._stop_patches)
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_server_token"] = "test-session-token"

    def _stop_patches(self):
        for item in reversed(self.auth_patches):
            item.stop()

    def test_list_returns_owner_entries_and_full_history_totals(self):
        rows = MagicMock()
        rows.fetchall.return_value = [{
            "entry_id": "entry-1", "entry_type": "expense",
            "amount": 500, "category": "Petrol", "note": "500 petrol",
            "entry_date": "2026-11-14", "created_at": "2026-11-14T10:00:00",
        }]
        aggregate = MagicMock()
        aggregate.fetchone.return_value = {
            "expenses": 500, "trade_profit": 2000, "trade_loss": 300,
        }
        self.database.execute.side_effect = [rows, aggregate]

        response = self.client.get("/api/finance/entries")

        self.assertEqual(response.status_code, 200)
        payload = response.get_json()
        self.assertTrue(payload["success"])
        self.assertEqual(payload["entries"][0]["entry_id"], "entry-1")
        self.assertEqual(payload["totals"]["net_trade"], 1700)
        for call in self.database.execute.call_args_list:
            self.assertIn("WHERE owner_id = ?", call.args[0])
            self.assertEqual(call.args[1], [self.owner_id])

    def test_delete_is_scoped_to_current_owner(self):
        result = MagicMock()
        result.fetchone.return_value = {"entry_id": "entry-1"}
        self.database.execute.return_value = result

        response = self.client.delete(
            "/api/finance/entries/entry-1",
            headers={"Origin": "http://localhost"},
            base_url="http://localhost",
        )

        self.assertEqual(response.status_code, 200)
        delete_call = next(
            call for call in self.database.execute.call_args_list
            if "DELETE FROM jarvis_finance_entries" in call.args[0]
        )
        sql, params = delete_call.args
        self.assertIn("entry_id = ? AND owner_id = ?", sql)
        self.assertEqual(params, ["entry-1", self.owner_id])

    def test_finance_api_requires_authenticated_session(self):
        with self.client.session_transaction() as session:
            session.clear()

        response = self.client.get("/api/finance/entries")

        self.assertEqual(response.status_code, 401)
        self.assertFalse(response.get_json()["success"])
        self.database.execute.assert_not_called()

    def test_delete_returns_not_found_for_unknown_or_other_owner_entry(self):
        result = MagicMock()
        result.fetchone.return_value = None
        self.database.execute.return_value = result

        response = self.client.delete(
            "/api/finance/entries/not-owned-entry",
            headers={"Origin": "http://localhost"},
            base_url="http://localhost",
        )

        self.assertEqual(response.status_code, 404)
        self.assertFalse(response.get_json()["success"])
        sql, params = self.database.execute.call_args.args
        self.assertIn("entry_id = ? AND owner_id = ?", sql)
        self.assertEqual(params, ["not-owned-entry", self.owner_id])

    def test_delete_rejects_cross_origin_request(self):
        response = self.client.delete(
            "/api/finance/entries/entry-1",
            headers={"Origin": "https://attacker.example"},
            base_url="http://localhost",
        )

        self.assertEqual(response.status_code, 403)
        self.database.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
