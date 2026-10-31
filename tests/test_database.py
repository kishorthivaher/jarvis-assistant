
"""Automated tests for JARVIS Turso database module."""

import unittest
from unittest.mock import patch, MagicMock

from database.turso import TursoCursor, TursoConnection


class TursoCursorTests(unittest.TestCase):

    def test_fetchall(self):
        cursor = TursoCursor({
            "cols": [
                {"name": "id"},
                {"name": "name"}
            ],
            "rows": [
                [
                    {"type": "integer", "value": "1"},
                    {"type": "text", "value": "Boss"}
                ]
            ]
        })

        rows = cursor.fetchall()

        self.assertEqual(rows[0]["id"], 1)
        self.assertEqual(rows[0]["name"], "Boss")

    def test_fetchone(self):
        cursor = TursoCursor({
            "cols": [{"name": "name"}],
            "rows": [
                [{"type": "text", "value": "JARVIS"}]
            ]
        })

        self.assertEqual(cursor.fetchone()["name"], "JARVIS")

    def test_fetchone_empty(self):
        cursor = TursoCursor({
            "cols": [{"name": "name"}],
            "rows": []
        })

        self.assertIsNone(cursor.fetchone())

    def test_rejects_row_with_wrong_column_count(self):
        cursor = TursoCursor({
            "cols": [{"name": "id"}, {"name": "name"}],
            "rows": [[{"type": "integer", "value": "1"}]]
        })

        with self.assertRaisesRegex(ValueError, "row does not match"):
            cursor.fetchall()

    def test_rejects_missing_column_name(self):
        with self.assertRaisesRegex(ValueError, "column name is missing"):
            TursoCursor({"cols": [{}], "rows": []})

    def test_rejects_invalid_integer_cell(self):
        cursor = TursoCursor({
            "cols": [{"name": "id"}],
            "rows": [[{"type": "integer", "value": "not-an-integer"}]]
        })

        with self.assertRaisesRegex(ValueError, "invalid numeric cell"):
            cursor.fetchall()


class TursoConnectionTests(unittest.TestCase):

    def test_missing_credentials(self):
        connection = TursoConnection(
            database_url="",
            auth_token=""
        )

        with self.assertRaises(RuntimeError):
            connection.execute("SELECT 1")

    @patch("database.turso.requests.post")
    def test_execute_success(self, mock_post):
        mock_response = MagicMock()

        mock_response.json.return_value = {
            "results": [
                {
                    "type": "ok",
                    "response": {
                        "result": {
                            "cols": [{"name": "value"}],
                            "rows": [
                                [
                                    {
                                        "type": "integer",
                                        "value": "123"
                                    }
                                ]
                            ]
                        }
                    }
                }
            ]
        }

        mock_post.return_value = mock_response

        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )

        cursor = connection.execute(
            "SELECT ? AS value",
            [123]
        )

        mock_response.raise_for_status.assert_called_once()
        self.assertEqual(cursor.fetchone()["value"], 123)

    @patch("database.turso.requests.post")
    def test_sql_error(self, mock_post):
        mock_response = MagicMock()

        mock_response.json.return_value = {
            "results": [
                {
                    "type": "error",
                    "error": {
                        "message": "SQL test error"
                    }
                }
            ]
        }

        mock_post.return_value = mock_response

        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "SQL test error"
        ):
            connection.execute("INVALID SQL")


if __name__ == "__main__":
    unittest.main()
