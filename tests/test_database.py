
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

    def test_accepts_secure_https_and_libsql_urls(self):
        self.assertEqual(
            TursoConnection("https://example.turso.io", "token").database_url,
            "https://example.turso.io",
        )
        self.assertEqual(
            TursoConnection("libsql://example.turso.io/", "token").database_url,
            "https://example.turso.io",
        )

    def test_rejects_insecure_or_ambiguous_database_urls(self):
        invalid_urls = (
            "http://example.turso.io",
            "ftp://example.turso.io",
            "https://user:password@example.turso.io",
            "https://example.turso.io?token=secret",
            "https://example.turso.io#fragment",
        )
        for url in invalid_urls:
            with self.subTest(url=url):
                with self.assertRaisesRegex(ValueError, "must use HTTPS"):
                    TursoConnection(url, "test-token")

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
    def test_serializes_supported_parameter_types(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [{
                "type": "ok",
                "response": {"result": {"cols": [], "rows": []}}
            }]
        }
        mock_post.return_value = mock_response
        connection = TursoConnection(
            database_url="libsql://example.turso.io/",
            auth_token="test-token"
        )

        connection.execute(
            "SELECT ?, ?, ?, ?, ?",
            [None, True, 7, 2.5, "jarvis"]
        )

        args, kwargs = mock_post.call_args
        self.assertEqual(args[0], "https://example.turso.io/v2/pipeline")
        encoded = kwargs["json"]["requests"][0]["stmt"]["args"]
        self.assertEqual(encoded, [
            {"type": "null"},
            {"type": "integer", "value": "1"},
            {"type": "integer", "value": "7"},
            {"type": "float", "value": "2.5"},
            {"type": "text", "value": "jarvis"},
        ])
        self.assertEqual(kwargs["timeout"], 15)

    @patch("database.turso.requests.post")
    def test_rejects_malformed_pipeline_response(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {"unexpected": []}
        mock_post.return_value = mock_response
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )

        with self.assertRaisesRegex(RuntimeError, "Invalid Turso pipeline"):
            connection.execute("SELECT 1")

    def test_rejects_empty_or_non_text_sql(self):
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        for sql in ("", "   ", None, 123):
            with self.subTest(sql=sql):
                with self.assertRaises(ValueError):
                    connection.execute(sql)

    def test_rejects_non_sequence_parameters(self):
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        with self.assertRaisesRegex(TypeError, "list or tuple"):
            connection.execute("SELECT ?", "not-a-parameter-list")

    def test_rejects_non_finite_float_parameters(self):
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        for value in (float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaisesRegex(ValueError, "finite"):
                    connection.execute("SELECT ?", [value])

    def test_rejects_unsupported_parameter_types(self):
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        with self.assertRaisesRegex(TypeError, "Unsupported SQL parameter"):
            connection.execute("SELECT ?", [object()])

    @patch("database.turso.requests.post")
    def test_rejects_non_list_pipeline_results(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {"results": {}}
        mock_post.return_value = mock_response
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        with self.assertRaisesRegex(RuntimeError, "Invalid Turso pipeline"):
            connection.execute("SELECT 1")

    @patch("database.turso.requests.post")
    def test_rejects_unexpected_pipeline_result_type(self, mock_post):
        mock_response = MagicMock()
        mock_response.json.return_value = {
            "results": [{
                "type": "unexpected",
                "response": {"result": {"cols": [], "rows": []}}
            }]
        }
        mock_post.return_value = mock_response
        connection = TursoConnection(
            database_url="https://example.turso.io",
            auth_token="test-token"
        )
        with self.assertRaisesRegex(RuntimeError, "Unexpected Turso pipeline"):
            connection.execute("SELECT 1")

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
