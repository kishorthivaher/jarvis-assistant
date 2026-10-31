
"""JARVIS Turso database connection module."""

import os
import requests


class TursoCursor:
    def __init__(self, data):
        self.cols = [
            col["name"] for col in data.get("cols", [])
        ]
        self.rows = data.get("rows", [])

    def fetchall(self):
        output = []

        for row in self.rows:
            item = {}

            for index, value in enumerate(row):
                name = self.cols[index]
                value_type = value.get("type")
                raw_value = value.get("value")

                if raw_value is None:
                    parsed_value = None
                elif value_type == "integer":
                    parsed_value = int(raw_value)
                elif value_type == "float":
                    parsed_value = float(raw_value)
                else:
                    parsed_value = raw_value

                item[name] = parsed_value

            output.append(item)

        return output

    def fetchone(self):
        rows = self.fetchall()
        return rows[0] if rows else None


class TursoConnection:
    def __init__(self, database_url=None, auth_token=None):
        self.database_url = (
            database_url or os.environ.get("TURSO_DATABASE_URL", "")
        ).replace("libsql://", "https://").rstrip("/")

        self.auth_token = (
            auth_token or os.environ.get("TURSO_AUTH_TOKEN", "")
        )

    def execute(self, sql, params=None):
        if not self.database_url or not self.auth_token:
            raise RuntimeError("Turso credentials missing.")

        if params is None:
            params = []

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
                formatted_params.append({
                    "type": "float",
                    "value": str(value)
                })
            else:
                formatted_params.append({
                    "type": "text",
                    "value": str(value)
                })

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

        result = response.json()["results"][0]

        if result.get("type") == "error":
            raise RuntimeError(
                result.get("error", {}).get(
                    "message", "Unknown Turso SQL error"
                )
            )

        return TursoCursor(result["response"]["result"])


def get_db():
    return TursoConnection()
