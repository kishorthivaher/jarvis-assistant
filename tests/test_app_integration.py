"""Flask-level integration tests for the /chat endpoint.

These tests use Flask's real test client but replace external services and
persistence helpers so no live Turso, Groq, or Brevo service is contacted.
"""

import os
import unittest
from unittest.mock import MagicMock, call, patch
from csrf_test_client import csrf_test_client

try:
    # Keep test-only settings scoped to the import; do not leak SECRET_KEY
    # into unrelated unit tests in the same test process.
    with patch.dict(os.environ, {
        "SECRET_KEY": "jarvis-integration-test-secret",
        "JARVIS_SKIP_STARTUP": "1",
    }):
        import app as jarvis_app
except ModuleNotFoundError as error:
    if error.name == "flask":
        jarvis_app = None
    else:
        raise


@unittest.skipIf(jarvis_app is None, "Flask is required for /chat integration tests")
class ChatRouteIntegrationTests(unittest.TestCase):

    def setUp(self):
        self.client = csrf_test_client(jarvis_app.app)
        self.patches = {
            "save_message": patch.object(jarvis_app, "save_message"),
            "shared_conversation_id": patch.object(
                jarvis_app, "shared_conversation_id",
                return_value="integration-test-session"
            ),
            "log_audit": patch.object(jarvis_app, "log_audit"),
            "is_server_session_valid": patch.object(
                jarvis_app, "is_server_session_valid", return_value=True
            ),
            "extract_preference": patch.object(
                jarvis_app, "extract_preference", return_value=None
            ),
            "preference_question": patch.object(
                jarvis_app, "preference_question", return_value=None
            ),
            "calculator_command": patch.object(
                jarvis_app, "calculator_command", return_value=None
            ),
            "local_command": patch.object(
                jarvis_app, "local_command", return_value=None
            ),
            "get_memories": patch.object(
                jarvis_app, "get_memories", return_value={}
            ),
            "ask_groq": patch.object(
                jarvis_app, "ask_groq", return_value="Hello Boss!"
            ),
        }
        self.mocks = {
            name: mocked.start() for name, mocked in self.patches.items()
        }
        with self.client.session_transaction() as session:
            session["jarvis_authenticated"] = True
            session["jarvis_session_id"] = "integration-test-session"

    def tearDown(self):
        for mocked in reversed(list(self.patches.values())):
            mocked.stop()

    def test_render_login_rate_limit_uses_validated_cloudflare_client_ip(self):
        with patch.dict(os.environ, {"RENDER": "true"}):
            with jarvis_app.app.test_request_context(
                "/auth/login",
                environ_base={"REMOTE_ADDR": "10.0.0.8"},
                headers={
                    "CF-Connecting-IP": "203.0.113.25",
                    "X-Forwarded-For": "198.51.100.77, 203.0.113.25",
                },
            ):
                self.assertEqual(
                    jarvis_app.client_ip_address(), "203.0.113.25"
                )

    def test_render_login_rate_limit_ignores_spoofable_x_forwarded_for(self):
        with patch.dict(os.environ, {"RENDER": "true"}):
            with jarvis_app.app.test_request_context(
                "/auth/login",
                environ_base={"REMOTE_ADDR": "10.0.0.8"},
                headers={
                    "X-Forwarded-For": "198.51.100.77",
                },
            ):
                self.assertEqual(
                    jarvis_app.client_ip_address(), "10.0.0.8"
                )

    def test_render_login_rate_limit_rejects_malformed_cloudflare_ip(self):
        with patch.dict(os.environ, {"RENDER": "true"}):
            with jarvis_app.app.test_request_context(
                "/auth/login",
                environ_base={"REMOTE_ADDR": "10.0.0.8"},
                headers={"CF-Connecting-IP": "not-an-ip"},
            ):
                self.assertEqual(
                    jarvis_app.client_ip_address(), "10.0.0.8"
                )

    def test_local_login_rate_limit_uses_transport_peer(self):
        with patch.dict(os.environ, {"RENDER": "false"}):
            with jarvis_app.app.test_request_context(
                "/auth/login",
                environ_base={"REMOTE_ADDR": "127.0.0.1"},
                headers={"CF-Connecting-IP": "203.0.113.25"},
            ):
                self.assertEqual(
                    jarvis_app.client_ip_address(), "127.0.0.1"
                )

    def test_login_rejects_non_object_json_payload_without_server_error(self):
        client = csrf_test_client(jarvis_app.app)
        response = client.post("/auth/login", json=["123456"])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["success"])

    def test_otp_verification_rejects_non_object_json_payload(self):
        client = csrf_test_client(jarvis_app.app)
        response = client.post("/auth/verify-otp", json=["123456"])
        self.assertEqual(response.status_code, 400)
        self.assertFalse(response.get_json()["success"])

    def test_successful_otp_verification_creates_single_use_reset_grant(self):
        client = csrf_test_client(jarvis_app.app)
        with patch.object(jarvis_app, "verify_otp_code", return_value=True), \
             patch.object(
                 jarvis_app, "create_pin_reset_authorization",
                 return_value="opaque-reset-grant"
             ) as create_grant:
            response = client.post("/auth/verify-otp", json={"otp": "123456"})
        self.assertEqual(response.status_code, 200)
        create_grant.assert_called_once_with()
        with client.session_transaction() as session:
            self.assertEqual(
                session["pin_reset_authorization"], "opaque-reset-grant"
            )

    def test_login_creates_server_side_session_record(self):
        client = csrf_test_client(jarvis_app.app)
        with patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)), \
             patch.object(jarvis_app, "current_auth_epoch", return_value=1), \
             patch.object(jarvis_app, "verify_pin", return_value=True), \
             patch.object(jarvis_app, "clear_login_attempts"), \
             patch.object(jarvis_app, "create_server_session", return_value="opaque-token") as create:
            response = client.post("/auth/login", json={"pin": "123456"})
        self.assertEqual(response.status_code, 200)
        create.assert_called_once()
        with client.session_transaction() as login_session:
            self.assertTrue(login_session["jarvis_authenticated"])
            self.assertEqual(login_session["jarvis_server_token"], "opaque-token")
            self.assertEqual(login_session["jarvis_session_id"], create.call_args.args[0])

    def test_login_rejects_pin_change_during_verification(self):
        client = csrf_test_client(jarvis_app.app)
        with patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)), \
             patch.object(
                 jarvis_app, "current_auth_epoch", side_effect=[1, 2]
             ), \
             patch.object(jarvis_app, "verify_pin", return_value=True), \
             patch.object(jarvis_app, "clear_login_attempts"), \
             patch.object(jarvis_app, "create_server_session") as create:
            response = client.post("/auth/login", json={"pin": "123456"})
        self.assertEqual(response.status_code, 409)
        self.assertIn("PIN changed", response.get_json()["message"])
        create.assert_not_called()

    def test_logout_revokes_server_session_before_clearing_cookie(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "logout-token"
        with patch.object(jarvis_app, "revoke_server_session", return_value=True) as revoke:
            response = client.post("/auth/logout")
        self.assertEqual(response.status_code, 200)
        revoke.assert_called_once_with("logout-token")
        with client.session_transaction() as login_session:
            self.assertNotIn("jarvis_authenticated", login_session)

    def test_logout_preserves_cookie_when_server_revocation_fails(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "logout-token"
        with patch.object(jarvis_app, "revoke_server_session", return_value=False):
            response = client.post("/auth/logout")
        self.assertEqual(response.status_code, 503)
        with client.session_transaction() as login_session:
            self.assertTrue(login_session["jarvis_authenticated"])

    def test_session_validation_fails_closed_on_database_error(self):
        self.patches["is_server_session_valid"].stop()
        with patch.object(
            jarvis_app, "get_db",
            side_effect=RuntimeError("database unavailable")
        ):
            self.assertFalse(jarvis_app.is_server_session_valid("some-token"))

    def test_server_session_validation_queries_hash_and_expiry(self):
        self.patches["is_server_session_valid"].stop()
        db = MagicMock()
        db.execute.return_value.fetchone.return_value = {"token_hash": "digest"}
        with patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "unix_time", return_value=1234):
            self.assertTrue(jarvis_app.is_server_session_valid("opaque-token"))
        sql, params = db.execute.call_args.args
        self.assertIn("SET last_activity = ?, expires_at = ?", sql)
        self.assertIn("expires_at > ?", sql)
        self.assertIn("COALESCE(sessions.last_activity, sessions.created_at) > ?", sql)
        self.assertIn("revoked_at IS NULL", sql)
        self.assertIn("SELECT auth_epoch FROM jarvis_security", sql)
        self.assertNotEqual(params[2], "opaque-token")
        self.assertEqual(params, [
            1234,
            1234 + 3600,
            jarvis_app._session_token_hash("opaque-token"),
            1234,
            1234 - 3600,
        ])

    def test_server_session_is_invalidated_when_pin_auth_epoch_changes(self):
        self.patches["is_server_session_valid"].stop()
        import sqlite3
        database = sqlite3.connect(":memory:")
        database.row_factory = sqlite3.Row
        database.execute("""
            CREATE TABLE jarvis_security (
                id INTEGER PRIMARY KEY,
                auth_epoch INTEGER NOT NULL
            )
        """)
        database.execute("""
            CREATE TABLE jarvis_sessions (
                token_hash TEXT PRIMARY KEY,
                session_id TEXT NOT NULL,
                created_at INTEGER NOT NULL,
                expires_at INTEGER NOT NULL,
                last_activity INTEGER,
                revoked_at INTEGER,
                auth_epoch INTEGER NOT NULL
            )
        """)
        token = "session-from-old-pin"
        token_hash = jarvis_app._session_token_hash(token)
        database.execute(
            "INSERT INTO jarvis_security (id, auth_epoch) VALUES (1, 2)"
        )
        database.execute("""
            INSERT INTO jarvis_sessions (
                token_hash, session_id, created_at, expires_at,
                revoked_at, auth_epoch
            ) VALUES (?, ?, ?, ?, NULL, 1)
        """, (token_hash, "shared-session", 1000, 9999))
        database.commit()
        try:
            with patch.object(jarvis_app, "get_db", return_value=database), \
                 patch.object(jarvis_app, "unix_time", return_value=1234):
                self.assertFalse(
                    jarvis_app.is_server_session_valid(token)
                )
                database.execute(
                    "UPDATE jarvis_sessions SET auth_epoch = 2 WHERE token_hash = ?",
                    (token_hash,),
                )
                database.commit()
                self.assertTrue(
                    jarvis_app.is_server_session_valid(token)
                )
        finally:
            database.close()

    def test_create_server_session_stores_current_auth_epoch(self):
        db = MagicMock()
        db.execute.side_effect = [
            MagicMock(fetchone=MagicMock(return_value={"auth_epoch": 7})),
            MagicMock(),
            MagicMock(fetchone=MagicMock(return_value={"auth_epoch": 7})),
        ]
        with patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "unix_time", return_value=1234), \
             patch.object(jarvis_app, "cleanup_server_sessions", return_value=True), \
             patch.object(jarvis_app, "_session_token_hash", return_value="token-digest"):
            token = jarvis_app.create_server_session("shared-session")
        self.assertIsInstance(token, str)
        insert_sql, params = db.execute.call_args_list[1].args
        self.assertIn("auth_epoch", insert_sql)
        self.assertEqual(params, [
            "token-digest", "shared-session", 1234,
            1234 + int(jarvis_app.app.permanent_session_lifetime.total_seconds()),
            1234, 7,
        ])

    def test_session_cleanup_removes_only_expired_or_revoked_rows(self):
        db = MagicMock()
        with patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "unix_time", return_value=1234):
            self.assertTrue(jarvis_app.cleanup_server_sessions())
        sql, params = db.execute.call_args.args
        self.assertIn("DELETE FROM jarvis_sessions", sql)
        self.assertIn("expires_at <= ?", sql)
        self.assertIn("revoked_at IS NOT NULL", sql)
        self.assertEqual(params, [1234])

    def test_session_cleanup_failure_does_not_break_future_login(self):
        with patch.object(
            jarvis_app, "get_db",
            side_effect=RuntimeError("database unavailable")
        ):
            self.assertFalse(jarvis_app.cleanup_server_sessions())

    def test_server_session_revocation_updates_only_active_token_hash(self):
        db = MagicMock()
        with patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "unix_time", return_value=1234):
            self.assertTrue(jarvis_app.revoke_server_session("opaque-token"))
        sql, params = db.execute.call_args.args
        self.assertIn("revoked_at IS NULL", sql)
        self.assertEqual(params[0], 1234)
        self.assertNotEqual(params[1], "opaque-token")

    def test_pin_recovery_rejects_cross_site_browser_requests(self):
        with patch.object(jarvis_app, "create_and_send_otp") as send_otp:
            response = self.client.post(
                "/auth/forgot",
                headers={"Sec-Fetch-Site": "cross-site"},
            )
        self.assertEqual(response.status_code, 403)
        send_otp.assert_not_called()

    def test_pin_recovery_rejects_mismatched_origin(self):
        with patch.object(jarvis_app, "create_and_send_otp") as send_otp:
            response = self.client.post(
                "/auth/forgot",
                headers={"Origin": "https://attacker.example"},
            )
        self.assertEqual(response.status_code, 403)
        send_otp.assert_not_called()

    def test_audit_log_oversized_details_remain_valid_json(self):
        self.patches["log_audit"].stop()
        import json
        db = MagicMock()
        with patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "current_time", return_value=jarvis_app.current_time()):
            self.assertTrue(
                jarvis_app.log_audit(
                    "test_event",
                    details={"payload": "x" * 5000},
                )
            )
        sql, params = db.execute.call_args.args
        self.assertIn("INSERT INTO jarvis_audit_log", sql)
        self.assertEqual(json.loads(params[3]), {
            "truncated": True,
            "reason": "details_exceeded_storage_limit",
        })

    def test_sensitive_pages_include_browser_security_headers(self):
        with self.client.session_transaction() as login_session:
            login_session.clear()
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.headers.get("X-Content-Type-Options"), "nosniff"
        )
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            response.headers.get("Referrer-Policy"),
            "strict-origin-when-cross-origin",
        )
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")

    def test_login_page_redirects_only_when_server_session_is_valid(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-token"

        with patch.object(
            jarvis_app, "is_server_session_valid", return_value=True
        ) as validate:
            response = client.get("/login")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/"))
        validate.assert_called_once_with("active-token")

    def test_login_page_clears_revoked_session_without_redirect_loop(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "revoked-token"

        with patch.object(
            jarvis_app, "is_server_session_valid", return_value=False
        ) as validate:
            response = client.get("/login")

        self.assertEqual(response.status_code, 200)
        self.assertIn(b"JARVIS", response.data)
        validate.assert_called_once_with("revoked-token")
        with client.session_transaction() as login_session:
            self.assertNotIn("jarvis_authenticated", login_session)
            self.assertNotIn("jarvis_server_token", login_session)

    def test_android_app_launch_revokes_previous_session_and_requires_pin(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "cold-start-session-token"
            login_session["csrf_token"] = "cold-start-csrf-token"

        with patch.object(
            jarvis_app, "revoke_server_session", return_value=True
        ) as revoke:
            response = client.get("/auth/app-launch")

        self.assertEqual(response.status_code, 302)
        self.assertTrue(response.headers["Location"].endswith("/login"))
        revoke.assert_called_once_with("cold-start-session-token")
        with client.session_transaction() as login_session:
            self.assertNotIn("jarvis_authenticated", login_session)
            self.assertNotIn("jarvis_server_token", login_session)
            self.assertNotIn("csrf_token", login_session)

    def test_android_app_launch_fails_closed_when_old_session_cannot_be_revoked(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "unrevoked-session-token"

        with patch.object(
            jarvis_app, "revoke_server_session", return_value=False
        ) as revoke:
            response = client.get("/auth/app-launch")

        self.assertEqual(response.status_code, 503)
        revoke.assert_called_once_with("unrevoked-session-token")
        with client.session_transaction() as login_session:
            self.assertTrue(login_session.get("jarvis_authenticated"))
            self.assertEqual(
                login_session.get("jarvis_server_token"),
                "unrevoked-session-token",
            )

    def test_dashboard_loads_external_frontend_assets(self):
        response = self.client.get("/")
        self.assertEqual(response.status_code, 200)
        page = response.get_data(as_text=True)
        self.assertIn('/static/css/jarvis.css', page)
        self.assertIn('/static/js/jarvis.js', page)
        self.assertNotIn("<style", page.lower())
        self.assertNotIn("<script>", page.lower())

        css_response = self.client.get("/static/css/jarvis.css")
        js_response = self.client.get("/static/js/jarvis.js")
        self.assertEqual(css_response.status_code, 200)
        self.assertEqual(js_response.status_code, 200)
        self.assertIn("color-scheme", css_response.get_data(as_text=True))
        self.assertIn("INITIAL DASHBOARD AND CONVERSATION LOAD", js_response.get_data(as_text=True))

    def test_frontend_shows_server_error_and_quota_messages(self):
        response = self.client.get("/static/js/jarvis.js")
        self.assertEqual(response.status_code, 200)
        source = response.get_data(as_text=True)
        self.assertIn("typeof data.reply === 'string'", source)
        self.assertIn("response.status === 429", source)
        self.assertIn("loadUsage();", source)
        self.assertIn("Server error (' + response.status + ')", source)

    def test_frontend_dashboard_sanitizes_non_finite_usage_values(self):
        response = self.client.get("/static/js/jarvis.js")
        self.assertEqual(response.status_code, 200)
        source = response.get_data(as_text=True)
        self.assertIn("Number.isFinite(value)", source)
        self.assertIn("Math.max(0, value)", source)
        self.assertIn("Number.isFinite(rawPercentage)", source)
        self.assertIn("Math.min(100, percentage)", source)

    def test_frontend_assets_require_no_inline_event_handlers(self):
        response = self.client.get("/")
        page = response.get_data(as_text=True).lower()
        self.assertNotRegex(page, r"\son[a-z]+\s*=")
        self.assertNotRegex(page, r"\sstyle\s*=")

    def test_history_route_returns_shared_conversation_in_chronological_order(self):
        expected = [
            {"role": "user", "content": "Hello"},
            {"role": "assistant", "content": "Vanakkam Boss!"},
        ]
        with patch.object(
            jarvis_app, "get_session_id",
            return_value="integration-test-session"
        ), patch.object(
            jarvis_app, "get_history", return_value=expected
        ) as get_history:
            response = self.client.get("/history")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"messages": expected})
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        get_history.assert_called_once_with("integration-test-session")

    def test_history_route_requires_authentication(self):
        client = csrf_test_client(jarvis_app.app)
        response = client.get("/history")
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers.get("Location", ""))

    def test_chat_requires_authentication(self):
        client = csrf_test_client(jarvis_app.app)
        response = client.post("/chat", json={"message": "Hello"})
        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers.get("Location", ""))

    def test_public_health_endpoint_returns_minimal_status_only(self):
        with patch.object(
            jarvis_app, "get_db",
            return_value=MagicMock(
                execute=MagicMock(
                    return_value=MagicMock(
                        fetchone=MagicMock(return_value={"ok": 1})
                    )
                )
            )
        ):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"status": "healthy"})

    def test_public_health_endpoint_hides_database_failure_details(self):
        with patch.object(
            jarvis_app, "get_db",
            side_effect=RuntimeError("internal database connection detail")
        ):
            response = self.client.get("/health")
        self.assertEqual(response.status_code, 503)
        self.assertEqual(response.get_json(), {"status": "unhealthy"})
        self.assertNotIn(
            "internal database connection detail",
            response.get_data(as_text=True)
        )

    def test_pin_reset_authorization_is_single_use_and_expires(self):
        import sqlite3
        database = sqlite3.connect(":memory:")
        database.row_factory = sqlite3.Row
        database.execute("""
            CREATE TABLE jarvis_reset_authorizations (
                id INTEGER PRIMARY KEY CHECK (id = 1),
                token_hash TEXT NOT NULL,
                expires_at INTEGER NOT NULL
            )
        """)
        try:
            with patch.object(jarvis_app, "get_db", return_value=database), \
                 patch.object(jarvis_app, "unix_time", return_value=1000):
                token = jarvis_app.create_pin_reset_authorization()
                self.assertTrue(
                    jarvis_app.consume_pin_reset_authorization(token)
                )
                self.assertFalse(
                    jarvis_app.consume_pin_reset_authorization(token)
                )

                expired_token = jarvis_app.create_pin_reset_authorization()
            with patch.object(jarvis_app, "get_db", return_value=database), \
                 patch.object(jarvis_app, "unix_time", return_value=1300):
                self.assertFalse(
                    jarvis_app.consume_pin_reset_authorization(expired_token)
                )
        finally:
            database.close()

    def test_reset_pin_revokes_all_existing_device_sessions(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as session:
            session["pin_reset_authorization"] = "test-reset-grant"
        with patch.object(jarvis_app, "consume_pin_reset_authorization", return_value=True), \
             patch.object(jarvis_app, "update_pin", return_value=True), \
             patch.object(jarvis_app, "revoke_all_server_sessions", return_value=True) as revoke:
            response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 200)
        revoke.assert_called_once_with()

    def test_reset_pin_reports_when_device_session_revocation_fails(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as session:
            session["pin_reset_authorization"] = "test-reset-grant"
        with patch.object(jarvis_app, "consume_pin_reset_authorization", return_value=True), \
             patch.object(jarvis_app, "update_pin", return_value=True), \
             patch.object(jarvis_app, "revoke_all_server_sessions", return_value=False):
            response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("PIN updated", response.get_json()["message"])

    def test_unconfirmed_pin_reset_revokes_sessions_and_clears_authorization(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as session:
            session["pin_reset_authorization"] = "test-reset-grant"
        with patch.object(jarvis_app, "consume_pin_reset_authorization", return_value=True), \
             patch.object(jarvis_app, "update_pin", return_value=False), \
             patch.object(
                 jarvis_app, "revoke_all_server_sessions", return_value=True
             ) as revoke:
            response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 503)
        self.assertIn("sessions were revoked", response.get_json()["message"])
        revoke.assert_called_once_with()
        with client.session_transaction() as session:
            self.assertNotIn("pin_reset_authorization", session)

    def test_shared_conversation_id_is_persisted_and_independent_of_secret_key(self):
        # This test must exercise the real shared_conversation_id function,
        # not the per-test session-ID stub installed by setUp().
        self.patches["shared_conversation_id"].stop()
        jarvis_app._shared_conversation_id_cache = None
        try:
            with patch.object(
                jarvis_app, "_get_or_create_shared_conversation_id",
                return_value="owner-stable-test-id"
            ) as load_id, patch.object(
                jarvis_app, "SECRET_KEY", "rotated-test-secret"
            ):
                first_id = jarvis_app.shared_conversation_id()
                jarvis_app._shared_conversation_id_cache = None
                second_id = jarvis_app.shared_conversation_id()

            self.assertEqual(first_id, "owner-stable-test-id")
            self.assertEqual(first_id, second_id)
            self.assertEqual(load_id.call_count, 2)
        finally:
            # Restore the common test fixture for tearDown and any later checks.
            self.mocks["shared_conversation_id"] = (
                self.patches["shared_conversation_id"].start()
            )

    def test_reset_pin_rejects_missing_or_expired_otp_authorization(self):
        client = csrf_test_client(jarvis_app.app)
        with patch.object(jarvis_app, "unix_time", return_value=1000):
            response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 401)

    def test_reset_pin_rejects_malformed_session_expiry_without_server_error(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as session:
            session["pin_reset_authorization"] = 12345
        response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 401)

    def test_reset_pin_authorization_expires_at_exact_boundary(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as session:
            session["pin_reset_authorization"] = "expired-reset-grant"
        with patch.object(
            jarvis_app, "consume_pin_reset_authorization", return_value=False
        ):
            response = client.post("/auth/reset-pin", json={"pin": "654321"})
        self.assertEqual(response.status_code, 401)

    def test_chat_rejects_empty_message_without_calling_ai(self):
        response = self.client.post("/chat", json={"message": "   "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {
            "reply": "Please type a message, Boss."
        })
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_rejects_message_over_limit(self):
        response = self.client.post("/chat", json={"message": "x" * 10001})
        self.assertEqual(response.status_code, 400)
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_rejects_oversized_http_body_before_json_parsing(self):
        response = self.client.post(
            "/chat",
            data=b"x" * (64 * 1024 + 1),
            content_type="application/json",
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(
            response.get_json(),
            {"success": False, "error": "Request body is too large."},
        )
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_accepts_message_at_exact_limit(self):
        message = "x" * 10000
        response = self.client.post("/chat", json={"message": message})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Hello Boss!"})
        self.mocks["ask_groq"].assert_called_once_with(
            message, "integration-test-session"
        )

    def test_chat_sends_normal_message_to_groq_and_saves_reply(self):
        response = self.client.post("/chat", json={"message": "Hello"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Hello Boss!"})
        self.mocks["ask_groq"].assert_called_once_with(
            "Hello", "integration-test-session"
        )
        self.mocks["save_message"].assert_any_call(
            "integration-test-session", "user", "Hello"
        )
        self.mocks["save_message"].assert_any_call(
            "integration-test-session", "assistant", "Hello Boss!"
        )

    def test_chat_saves_preference_without_calling_groq(self):
        self.mocks["extract_preference"].return_value = ("favorite_food", "Dosa")
        with patch.object(jarvis_app, "save_memory", return_value=True):
            response = self.client.post(
                "/chat", json={"message": "My favourite food is Dosa"}
            )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Dosa", response.get_json()["reply"])
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_handles_groq_failure_with_safe_reply(self):
        self.mocks["ask_groq"].side_effect = RuntimeError("provider unavailable")
        response = self.client.post("/chat", json={"message": "Hello"})
        self.assertEqual(response.status_code, 200)
        self.assertIn("AI connection", response.get_json()["reply"])
        self.mocks["save_message"].assert_any_call(
            "integration-test-session", "assistant",
            response.get_json()["reply"]
        )

    def test_chat_trims_message_before_saving_and_sending_to_groq(self):
        response = self.client.post("/chat", json={"message": "  Hello Boss  "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Hello Boss!"})
        self.mocks["ask_groq"].assert_called_once_with(
            "Hello Boss", "integration-test-session"
        )
        self.mocks["save_message"].assert_any_call(
            "integration-test-session", "user", "Hello Boss"
        )

    def test_chat_returns_server_error_when_preference_save_fails(self):
        self.mocks["extract_preference"].return_value = (
            "favorite_food", "Dosa"
        )
        with patch.object(jarvis_app, "save_memory", return_value=False):
            response = self.client.post(
                "/chat", json={"message": "My favourite food is Dosa"}
            )
        self.assertEqual(response.status_code, 500)
        self.assertIn("couldn't save", response.get_json()["reply"])
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_answers_saved_preference_question_without_groq(self):
        self.mocks["preference_question"].return_value = "favorite_food"
        self.mocks["get_memories"].return_value = {"favorite_food": "Dosa"}
        response = self.client.post(
            "/chat", json={"message": "What is my favourite food?"}
        )
        self.assertEqual(response.status_code, 200)
        self.assertIn("Dosa", response.get_json()["reply"])
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_uses_calculator_without_calling_groq(self):
        self.mocks["calculator_command"].return_value = "2 + 2 = 4"
        response = self.client.post("/chat", json={"message": "2 + 2"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "2 + 2 = 4"})
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_uses_local_command_without_calling_groq(self):
        self.mocks["local_command"].return_value = "Local command handled"
        response = self.client.post("/chat", json={"message": "open settings"})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Local command handled"})
        self.mocks["ask_groq"].assert_not_called()

    def test_chat_treats_non_json_request_as_empty_message(self):
        response = self.client.post(
            "/chat", data="not-json", content_type="text/plain"
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.get_json(), {"reply": "Please type a message, Boss."}
        )
        self.mocks["ask_groq"].assert_not_called()

    def test_ai_fallback_uses_orchestrator_and_preserves_single_groq_call(self):
        with patch.object(
            jarvis_app, "JarvisOrchestrator",
            wraps=jarvis_app.JarvisOrchestrator
        ) as orchestrator_class:
            response = self.client.post(
                "/chat", json={"message": "Explain photosynthesis"}
            )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Hello Boss!"})
        orchestrator_class.assert_called_once()
        self.mocks["ask_groq"].assert_called_once_with(
            "Explain photosynthesis", "integration-test-session"
        )

    def test_explicit_task_plan_uses_one_groq_call_and_returns_proposed_steps(self):
        import json

        self.mocks["ask_groq"].return_value = json.dumps({
            "goal": "Organize a study schedule",
            "steps": [
                {
                    "step": 1,
                    "action": "List the subjects",
                    "requires_confirmation": True
                },
                {
                    "step": 2,
                    "action": "Allocate study sessions",
                    "requires_confirmation": False
                }
            ]
        })

        response = self.client.post(
            "/chat", json={"message": "Make a plan for my study schedule"}
        )

        self.assertEqual(response.status_code, 200)
        reply = response.get_json()["reply"]
        self.assertIn("Organize a study schedule", reply)
        self.assertIn("List the subjects", reply)
        self.assertIn("\n1.", reply)
        self.assertNotIn("\\n1.", reply)
        self.assertIn("confirmation required", reply)
        self.assertIn("no actions have been executed", reply)
        self.mocks["ask_groq"].assert_called_once()
        self.assertIn(
            "system_prompt_extra",
            self.mocks["ask_groq"].call_args.kwargs
        )

    def test_ordinary_chat_does_not_activate_task_planner(self):
        response = self.client.post(
            "/chat", json={"message": "Can you explain photosynthesis?"}
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.get_json(), {"reply": "Hello Boss!"})
        self.mocks["ask_groq"].assert_called_once_with(
            "Can you explain photosynthesis?", "integration-test-session"
        )


    def test_chat_returns_rate_limit_response_when_daily_quota_is_exhausted(self):
        with patch.object(
            jarvis_app,
            "run_chat_orchestrator",
            side_effect=jarvis_app.UsageLimitExceeded(
                "Daily request limit reached. Please try again tomorrow."
            ),
        ):
            response = self.client.post(
                "/chat", json={"message": "Explain photosynthesis"}
            )

        self.assertEqual(response.status_code, 429)
        self.assertIn("Daily request limit reached", response.get_json()["reply"])
        self.mocks["save_message"].assert_called_with(
            "integration-test-session",
            "assistant",
            response.get_json()["reply"],
        )
        self.mocks["log_audit"].assert_called_with(
            "usage_limit", target="groq", status="blocked"
        )


    def test_email_send_requires_explicit_owner_approval(self):
        with patch.object(jarvis_app, "send_email") as send:
            response = self.client.post(
                "/api/email/send",
                json={
                    "to": "boss@example.com",
                    "subject": "Test",
                    "body": "Hello",
                    "approved": False,
                },
                headers={"Origin": "http://localhost"},
            )
        self.assertEqual(response.status_code, 400)
        send.assert_not_called()

    def test_email_send_blocks_cross_origin_request(self):
        with patch.object(
            jarvis_app, "_same_origin_device_request", return_value=False
        ), patch.object(jarvis_app, "send_email") as send:
            response = self.client.post(
                "/api/email/send",
                json={
                    "to": "boss@example.com",
                    "subject": "Test",
                    "body": "Hello",
                    "approved": True,
                },
            )
        self.assertEqual(response.status_code, 403)
        send.assert_not_called()

    def test_email_send_calls_provider_only_after_owner_approval(self):
        with patch.object(
            jarvis_app,
            "send_email",
            return_value={"success": True, "message": "Email accepted by Brevo."},
        ) as send:
            response = self.client.post(
                "/api/email/send",
                json={
                    "to": "boss@example.com",
                    "subject": "Test",
                    "body": "Hello",
                    "approved": True,
                },
                headers={"Origin": "http://localhost"},
            )
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        send.assert_called_once_with(
            "boss@example.com", "Test", "Hello", approved=True
        )


    def test_owner_recovery_requires_fresh_pin_and_revokes_only_current_owner_device(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"

        db = MagicMock()
        db.execute.return_value.fetchone.return_value = {"device_id": "owner-android-1"}
        with patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)), \
             patch.object(jarvis_app, "current_auth_epoch", return_value=7), \
             patch.object(jarvis_app, "verify_pin", return_value=True) as verify, \
             patch.object(jarvis_app, "clear_login_attempts") as clear_attempts, \
             patch.object(jarvis_app, "record_failed_login") as failed_attempt, \
             patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "_device_owner_id", return_value="owner-id"), \
             patch.object(jarvis_app, "_session_token_hash", return_value="session-hash"), \
             patch.object(jarvis_app, "unix_time", return_value=5000), \
             patch.object(jarvis_app, "log_audit") as audit:
            response = client.post(
                "/api/devices/owner-android-1/owner-recovery",
                json={"pin": "123456"},
            )

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.get_json()["success"])
        verify.assert_called_once_with("123456")
        clear_attempts.assert_called_once_with()
        failed_attempt.assert_not_called()
        sql, params = db.execute.call_args.args
        self.assertIn("UPDATE jarvis_devices", sql)
        self.assertIn("is_owner_device = 1", sql)
        self.assertIn("FROM jarvis_sessions", sql)
        self.assertIn("security.auth_epoch = ?", sql)
        self.assertIn("RETURNING device_id", sql)
        self.assertNotIn("123456", str(params))
        self.assertEqual(params, [
            5000, "owner-android-1", "owner-id", "session-hash",
            5000, 1400, 7, 7,
        ])
        audit.assert_called_once()

    def test_owner_recovery_rejects_incorrect_pin_without_revoking_device(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"

        with patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)), \
             patch.object(jarvis_app, "verify_pin", return_value=False), \
             patch.object(jarvis_app, "record_failed_login") as failed_attempt, \
             patch.object(jarvis_app, "get_db") as get_db, \
             patch.object(jarvis_app, "log_audit"):
            response = client.post(
                "/api/devices/owner-android-1/owner-recovery",
                json={"pin": "000000"},
            )

        self.assertEqual(response.status_code, 401)
        failed_attempt.assert_called_once_with()
        # The current PIN epoch is read before PIN verification so a PIN
        # change racing this request cannot authorize a stale recovery.
        get_db.assert_called_once_with()
        db_calls = get_db.return_value.execute.call_args_list
        self.assertEqual(len(db_calls), 1)
        self.assertIn(
            "SELECT auth_epoch FROM jarvis_security WHERE id = 1",
            db_calls[0].args[0],
        )

    def test_owner_recovery_fails_closed_when_session_or_pin_epoch_changed(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"

        db = MagicMock()
        db.execute.return_value.fetchone.return_value = None
        with patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)), \
             patch.object(jarvis_app, "current_auth_epoch", return_value=8), \
             patch.object(jarvis_app, "verify_pin", return_value=True), \
             patch.object(jarvis_app, "clear_login_attempts") as clear_attempts, \
             patch.object(jarvis_app, "get_db", return_value=db), \
             patch.object(jarvis_app, "_device_owner_id", return_value="owner-id"), \
             patch.object(jarvis_app, "_session_token_hash", return_value="session-hash"), \
             patch.object(jarvis_app, "unix_time", return_value=5000), \
             patch.object(jarvis_app, "log_audit"):
            response = client.post(
                "/api/devices/owner-android-1/owner-recovery",
                json={"pin": "123456"},
            )

        self.assertEqual(response.status_code, 409)
        self.assertFalse(response.get_json()["success"])
        clear_attempts.assert_not_called()

    def test_owner_recovery_obeys_login_rate_limit_before_pin_verification(self):
        client = csrf_test_client(jarvis_app.app)
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"

        with patch.object(jarvis_app, "login_lock_status", return_value=(True, 120)), \
             patch.object(jarvis_app, "verify_pin") as verify, \
             patch.object(jarvis_app, "get_db") as get_db, \
             patch.object(jarvis_app, "log_audit"):
            response = client.post(
                "/api/devices/owner-android-1/owner-recovery",
                json={"pin": "123456"},
            )

        self.assertEqual(response.status_code, 429)
        verify.assert_not_called()
        get_db.assert_not_called()

    def test_owner_recovery_blocks_cross_origin_requests(self):
        client = csrf_test_client(jarvis_app.app, origin="http://attacker.example")
        with client.session_transaction() as login_session:
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"

        with patch.object(jarvis_app, "verify_pin") as verify:
            response = client.post(
                "/api/devices/owner-android-1/owner-recovery",
                json={"pin": "123456"},
            )

        self.assertEqual(response.status_code, 403)
        verify.assert_not_called()

    def test_owner_recovery_requires_csrf_token(self):
        client = jarvis_app.app.test_client()
        with client.session_transaction() as login_session:
            login_session["csrf_token"] = "jarvis-test-csrf-token-" + ("x" * 32)
            login_session["jarvis_authenticated"] = True
            login_session["jarvis_server_token"] = "active-owner-session"
        response = client.post(
            "/api/devices/owner-android-1/owner-recovery",
            json={"pin": "123456"},
            headers={"Origin": "http://localhost"},
        )
        self.assertEqual(response.status_code, 403)


@unittest.skipIf(jarvis_app is None, "Flask is required for schema migration tests")
class DeviceCredentialSchemaMigrationTests(unittest.TestCase):
    def test_rotation_columns_are_added_without_changing_existing_tokens(self):
        connection = MagicMock()

        jarvis_app._ensure_device_credential_schema(connection)

        statements = [
            call.args[0] for call in connection.execute.call_args_list
        ]
        expected_columns = {
            "credential_expires_at": "INTEGER",
            "pending_rotation_nonce_hash": "TEXT",
            "pending_rotation_token_hash": "TEXT",
            "pending_rotation_expires_at": "INTEGER",
        }
        self.assertEqual(len(statements), len(expected_columns))
        for column, definition in expected_columns.items():
            self.assertTrue(any(
                f"ADD COLUMN {column} {definition}" in sql
                for sql in statements
            ))
        self.assertTrue(all(sql.startswith("ALTER TABLE jarvis_devices") for sql in statements))
        self.assertFalse(any(
            sql.lstrip().upper().startswith(("UPDATE ", "DELETE ", "DROP "))
            for sql in statements
        ))

    def test_duplicate_column_migration_is_idempotent(self):
        connection = MagicMock()
        connection.execute.side_effect = [
            Exception("duplicate column name: credential_expires_at"),
            None,
            Exception("duplicate column name: pending_rotation_token_hash"),
            None,
        ]

        jarvis_app._ensure_device_credential_schema(connection)

        self.assertEqual(connection.execute.call_count, 4)

    def test_unexpected_migration_database_error_is_not_suppressed(self):
        connection = MagicMock()
        connection.execute.side_effect = RuntimeError("database unavailable")

        with self.assertRaisesRegex(RuntimeError, "database unavailable"):
            jarvis_app._ensure_device_credential_schema(connection)


if __name__ == "__main__":
    unittest.main()
