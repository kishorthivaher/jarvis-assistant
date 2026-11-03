"""JARVIS Turso database connection module."""

import math
import os
from urllib.parse import urlsplit

import requests


class TursoCursor:
    def __init__(self, data):
        if not isinstance(data, dict):
            raise ValueError("Invalid Turso result: expected an object.")

        columns = data.get("cols", [])
        rows = data.get("rows", [])

        if not isinstance(columns, list) or not isinstance(rows, list):
            raise ValueError("Invalid Turso result: cols and rows must be lists.")

        try:
            self.cols = [column["name"] for column in columns]
        except (KeyError, TypeError) as error:
            raise ValueError("Invalid Turso result: column name is missing.") from error

        if any(not isinstance(name, str) for name in self.cols):
            raise ValueError("Invalid Turso result: column names must be text.")

        self.rows = rows

    def fetchall(self):
        output = []

        for row in self.rows:
            if not isinstance(row, list) or len(row) != len(self.cols):
                raise ValueError("Invalid Turso result: row does not match columns.")

            item = {}
            for index, value in enumerate(row):
                if not isinstance(value, dict):
                    raise ValueError("Invalid Turso result: cell must be an object.")

                value_type = value.get("type")
                raw_value = value.get("value")

                try:
                    if raw_value is None or value_type == "null":
                        parsed_value = None
                    elif value_type == "integer":
                        parsed_value = int(raw_value)
                    elif value_type == "float":
                        parsed_value = float(raw_value)
                    else:
                        parsed_value = raw_value
                except (TypeError, ValueError) as error:
                    raise ValueError("Invalid Turso result: invalid numeric cell.") from error

                item[self.cols[index]] = parsed_value

            output.append(item)

        return output

    def fetchone(self):
        rows = self.fetchall()
        return rows[0] if rows else None


class TursoConnection:
    def __init__(self, database_url=None, auth_token=None):
        raw_url = database_url or os.environ.get("TURSO_DATABASE_URL", "")
        if raw_url.startswith("libsql://"):
            raw_url = "https://" + raw_url[len("libsql://"):]
        raw_url = raw_url.strip().rstrip("/")

        if raw_url:
            parsed_url = urlsplit(raw_url)
            if (
                parsed_url.scheme != "https"
                or not parsed_url.hostname
                or parsed_url.username is not None
                or parsed_url.password is not None
                or parsed_url.query
                or parsed_url.fragment
            ):
                raise ValueError(
                    "Turso database URL must use HTTPS (or libsql://) "
                    "and must not contain credentials, query, or fragment."
                )

        self.database_url = raw_url
        self.auth_token = (
            auth_token or os.environ.get("TURSO_AUTH_TOKEN", "")
        )

    def execute(self, sql, params=None):
        if not self.database_url or not self.auth_token:
            raise RuntimeError("Turso credentials missing.")

        if not isinstance(sql, str) or not sql.strip():
            raise ValueError("SQL must be a non-empty string.")

        if params is None:
            params = []
        elif not isinstance(params, (list, tuple)):
            raise TypeError("SQL parameters must be a list or tuple.")

        formatted_params = []

        for value in params:
            if value is None:
                formatted_params.append({"type": "null"})
            elif isinstance(value, bool):
                formatted_params.append({
                    "type": "integer",
                    "value": "1" if value else "0"
                })
            elif isinstance(value, int):
                formatted_params.append({
                    "type": "integer",
                    "value": str(value)
                })
            elif isinstance(value, float):
                if not math.isfinite(value):
                    raise ValueError("SQL float parameters must be finite.")
                formatted_params.append({
                    "type": "float",
                    "value": str(value)
                })
            elif isinstance(value, str):
                formatted_params.append({
                    "type": "text",
                    "value": value
                })
            else:
                raise TypeError(
                    "Unsupported SQL parameter type: "
                    f"{type(value).__name__}"
                )

        payload = {
            "requests": [
                {
                    "type": "execute",
                    "stmt": {
                        "sql": sql,
                        "args": formatted_params
                    }
                },
                {"type": "close"}
            ]
        }

        response = requests.post(
            f"{self.database_url}/v2/pipeline",
            json=payload,
            headers={
                "Authorization": f"Bearer {self.auth_token}",
                "Content-Type": "application/json"
            },
            timeout=15
        )

        response.raise_for_status()

        try:
            body = response.json()
            if not isinstance(body, dict):
                raise TypeError("Pipeline body must be an object.")
            results = body["results"]
            if not isinstance(results, list) or not results:
                raise TypeError("Pipeline results must be a non-empty list.")
            result = results[0]
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Invalid Turso pipeline response.") from error

        if not isinstance(result, dict):
            raise RuntimeError("Invalid Turso pipeline result.")

        if result.get("type") == "error":
            error_data = result.get("error")
            message = (
                error_data.get("message", "Unknown Turso SQL error")
                if isinstance(error_data, dict)
                else "Unknown Turso SQL error"
            )
            raise RuntimeError(message)

        if result.get("type") != "ok":
            raise RuntimeError("Unexpected Turso pipeline result type.")

        try:
            response_data = result["response"]
            if not isinstance(response_data, dict):
                raise TypeError("Turso response must be an object.")
            result_data = response_data["result"]
        except (KeyError, TypeError) as error:
            raise RuntimeError("Invalid Turso SQL result response.") from error

        return TursoCursor(result_data)


    def execute_transaction(self, statements, *, require_changes=None):
        """Run SQL statements atomically in one conditional Turso batch.

        require_changes maps zero-based user-statement indexes to exact
        SQLite changes() counts. A failed count check raises inside the batch,
        preventing COMMIT and causing the guarded ROLLBACK. Checked statements
        must not use RETURNING because row-returning changes() semantics are
        unsuitable for this guard.
        """
        if not isinstance(statements, (list, tuple)) or not statements:
            raise ValueError("A transaction requires at least one statement.")
        if len(statements) > 100:
            raise ValueError("A transaction may contain at most 100 statements.")
        if require_changes is None:
            require_changes = {}
        if not isinstance(require_changes, dict):
            raise TypeError("require_changes must map statement indexes to counts.")
        for index, count in require_changes.items():
            if isinstance(index, bool) or not isinstance(index, int) or not 0 <= index < len(statements):
                raise ValueError("require_changes contains an invalid statement index.")
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise ValueError("Required change counts must be non-negative integers.")

        steps = [{"stmt": {"sql": "BEGIN IMMEDIATE"}}]
        user_steps = []
        last_step = 0

        for index, item in enumerate(statements):
            if not isinstance(item, (list, tuple)) or len(item) != 2:
                raise TypeError("Each transaction statement must be (sql, params).")
            sql, params = item
            if not isinstance(sql, str) or not sql.strip():
                raise ValueError("Transaction SQL must be non-empty.")
            if not isinstance(params, (list, tuple)):
                raise TypeError("Transaction parameters must be a list or tuple.")

            formatted_params = []
            for value in params:
                if value is None:
                    formatted_params.append({"type": "null"})
                elif isinstance(value, bool):
                    formatted_params.append({"type": "integer", "value": "1" if value else "0"})
                elif isinstance(value, int):
                    formatted_params.append({"type": "integer", "value": str(value)})
                elif isinstance(value, float):
                    if not math.isfinite(value):
                        raise ValueError("SQL float parameters must be finite.")
                    formatted_params.append({"type": "float", "value": str(value)})
                elif isinstance(value, str):
                    formatted_params.append({"type": "text", "value": value})
                else:
                    raise TypeError("Unsupported SQL parameter type: " f"{type(value).__name__}")

            user_step = len(steps)
            steps.append({
                "condition": {"type": "ok", "step": last_step},
                "stmt": {"sql": sql, "args": formatted_params},
            })
            user_steps.append(user_step)
            last_step = user_step

            if index in require_changes:
                guard_step = len(steps)
                steps.append({
                    "condition": {"type": "ok", "step": user_step},
                    "stmt": {
                        "sql": (
                            "SELECT CASE WHEN changes() = ? THEN 1 "
                            "ELSE abs(-9223372036854775808) END"
                        ),
                        "args": [{
                            "type": "integer",
                            "value": str(require_changes[index]),
                        }],
                    },
                })
                last_step = guard_step

        commit_step = len(steps)
        steps.append({
            "condition": {"type": "ok", "step": last_step},
            "stmt": {"sql": "COMMIT"},
        })
        steps.append({
            "condition": {"type": "not", "cond": {"type": "ok", "step": commit_step}},
            "stmt": {"sql": "ROLLBACK"},
        })

        if not self.database_url or not self.auth_token:
            raise RuntimeError("Turso credentials missing.")

        response = requests.post(
            f"{self.database_url}/v2/pipeline",
            json={
                "baton": None,
                "requests": [
                    {"type": "batch", "batch": {"steps": steps}},
                    {"type": "close"},
                ],
            },
            headers={
                "Authorization": f"Bearer {self.auth_token}",
                "Content-Type": "application/json",
            },
            timeout=15,
        )
        response.raise_for_status()

        try:
            body = response.json()
            results = body["results"]
            batch_result = results[0]["response"]["result"]
            step_results = batch_result["step_results"]
            step_errors = batch_result["step_errors"]
            if len(results) != 2 or results[0].get("type") != "ok":
                raise ValueError("Batch request did not succeed.")
            if results[1].get("type") != "ok":
                raise ValueError("Turso stream did not close cleanly.")
            if len(step_results) != len(steps) or len(step_errors) != len(steps):
                raise ValueError("Turso returned an incomplete batch result.")
        except (ValueError, KeyError, IndexError, TypeError) as error:
            raise RuntimeError("Invalid or incomplete Turso transaction response.") from error

        if any(error is not None for error in step_errors):
            failed = next(index for index, error in enumerate(step_errors) if error is not None)
            detail = step_errors[failed]
            message = detail.get("message", "Unknown Turso transaction error") if isinstance(detail, dict) else "Unknown Turso transaction error"
            raise RuntimeError(f"Turso transaction failed at step {failed}: {message}")

        if any(step_results[index] is None for index in range(1, commit_step)):
            raise RuntimeError("Turso transaction did not execute every statement.")

        return [TursoCursor(step_results[index]) for index in user_steps]


def get_db():
    return TursoConnection()
