"""Unit tests for atomic Turso HTTP batch transactions."""

import unittest
from unittest.mock import Mock, patch

from database.turso import TursoConnection


class TursoTransactionTests(unittest.TestCase):
    def setUp(self):
        self.connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token",
        )

    @staticmethod
    def response(step_results, step_errors):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {
            "baton": None,
            "base_url": None,
            "results": [
                {
                    "type": "ok",
                    "response": {
                        "type": "batch",
                        "result": {
                            "step_results": step_results,
                            "step_errors": step_errors,
                        },
                    },
                },
                {"type": "ok", "response": {"type": "close"}},
            ],
        }
        return response

    def test_success_uses_one_conditional_batch_and_closes_stream(self):
        empty_result = {"cols": [], "rows": []}
        with patch(
            "database.turso.requests.post",
            return_value=self.response(
                [empty_result, empty_result, empty_result, empty_result, None],
                [None, None, None, None, None],
            ),
        ) as post:
            cursors = self.connection.execute_transaction([
                ("UPDATE devices SET revoked_at = ? WHERE device_id = ?", [123, "d1"]),
                ("INSERT INTO audit_events (event) VALUES (?)", ["revoked"]),
            ])

        self.assertEqual(len(cursors), 2)
        self.assertEqual(cursors[0].fetchall(), [])
        kwargs = post.call_args.kwargs
        self.assertTrue(kwargs["url"].endswith("/v2/pipeline"))
        self.assertEqual(len(kwargs["json"]["requests"]), 2)
        batch = kwargs["json"]["requests"][0]["batch"]["steps"]
        self.assertEqual(batch[0]["stmt"]["sql"], "BEGIN IMMEDIATE")
        self.assertEqual(batch[1]["condition"], {"type": "ok", "step": 0})
        self.assertEqual(batch[1]["stmt"]["args"][0], {
            "type": "integer", "value": "123"
        })
        self.assertEqual(batch[2]["condition"], {"type": "ok", "step": 1})
        self.assertEqual(batch[3]["condition"], {"type": "ok", "step": 2})
        self.assertEqual(
            batch[4]["condition"],
            {"type": "not", "cond": {"type": "ok", "step": 3}},
        )
        self.assertEqual(batch[4]["stmt"]["sql"], "ROLLBACK")
        self.assertEqual(kwargs["timeout"], 15)

    def test_statement_failure_raises_after_guarded_rollback(self):
        error = {"message": "constraint failed", "code": "SQLITE_CONSTRAINT"}
        with patch(
            "database.turso.requests.post",
            return_value=self.response(
                [{"cols": [], "rows": []}, None, None, None],
                [None, error, None, None],
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "constraint failed"):
                self.connection.execute_transaction([
                    ("INSERT INTO t (id) VALUES (?)", [1]),
                ])

    def test_commit_failure_is_not_reported_as_success(self):
        error = {"message": "commit failed"}
        with patch(
            "database.turso.requests.post",
            return_value=self.response(
                [{"cols": [], "rows": []}, {"cols": [], "rows": []}, None, None],
                [None, None, error, None],
            ),
        ):
            with self.assertRaisesRegex(RuntimeError, "commit failed"):
                self.connection.execute_transaction([
                    ("UPDATE t SET value = ?", ["x"]),
                ])

    def test_rejects_empty_or_malformed_transactions_before_network(self):
        with patch("database.turso.requests.post") as post:
            with self.assertRaises(ValueError):
                self.connection.execute_transaction([])
            with self.assertRaises(TypeError):
                self.connection.execute_transaction(["not-a-statement"])
            with self.assertRaises(ValueError):
                self.connection.execute_transaction([
                    ("SELECT ?", [float("nan")]),
                ])
            post.assert_not_called()

    def test_rejects_incomplete_batch_response(self):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = {"results": []}
        with patch("database.turso.requests.post", return_value=response):
            with self.assertRaisesRegex(RuntimeError, "Invalid or incomplete"):
                self.connection.execute_transaction([
                    ("UPDATE t SET value = ?", ["x"]),
                ])


if __name__ == "__main__":
    unittest.main()
