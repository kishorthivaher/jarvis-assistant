"""HTTP cookie and response-header security regression tests."""

import os
import re
import unittest
from unittest.mock import patch
from csrf_test_client import csrf_test_client

try:
    with patch.dict(os.environ, {
        "SECRET_KEY": "jarvis-http-security-test-secret",
        "JARVIS_SKIP_STARTUP": "1",
    }):
        import app as jarvis_app
except ModuleNotFoundError as error:
    if error.name == "flask":
        jarvis_app = None
    else:
        raise


@unittest.skipIf(jarvis_app is None, "Flask is required for HTTP security tests")
class HttpSecurityTests(unittest.TestCase):

    def setUp(self):
        self.client = csrf_test_client(jarvis_app.app)

    def test_session_cookie_is_secure_httponly_samesite_and_persistent(self):
        original_secure = jarvis_app.app.config["SESSION_COOKIE_SECURE"]
        original_httponly = jarvis_app.app.config["SESSION_COOKIE_HTTPONLY"]
        original_samesite = jarvis_app.app.config["SESSION_COOKIE_SAMESITE"]
        jarvis_app.app.config.update({
            "SESSION_COOKIE_SECURE": True,
            "SESSION_COOKIE_HTTPONLY": True,
            "SESSION_COOKIE_SAMESITE": "Lax",
        })
        try:
            with (
                patch.object(jarvis_app, "login_lock_status", return_value=(False, 0)),
                patch.object(jarvis_app, "current_auth_epoch", return_value=1),
                patch.object(jarvis_app, "verify_pin", return_value=True),
                patch.object(jarvis_app, "clear_login_attempts", return_value=True),
                patch.object(
                    jarvis_app, "shared_conversation_id",
                    return_value="cookie-security-test-session",
                ),
                patch.object(
                    jarvis_app, "create_server_session",
                    return_value="cookie-security-server-token",
                ),
                patch.object(jarvis_app, "log_audit"),
            ):
                response = self.client.post(
                    "/auth/login",
                    json={"pin": "123456"},
                )
        finally:
            jarvis_app.app.config.update({
                "SESSION_COOKIE_SECURE": original_secure,
                "SESSION_COOKIE_HTTPONLY": original_httponly,
                "SESSION_COOKIE_SAMESITE": original_samesite,
            })

        self.assertEqual(response.status_code, 200)
        cookie_headers = response.headers.getlist("Set-Cookie")
        session_cookie = next(
            (value for value in cookie_headers if value.startswith("session=")),
            "",
        )
        self.assertTrue(session_cookie)
        self.assertIn("Secure", session_cookie)
        self.assertIn("HttpOnly", session_cookie)
        self.assertIn("SameSite=Lax", session_cookie)
        self.assertIn("Expires=", session_cookie)

    def test_sensitive_responses_are_not_cached(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        self.assertIn("no-store", response.headers.get("Cache-Control", ""))

    def test_hsts_is_enabled_only_for_render_deployments(self):
        with patch.dict(os.environ, {"RENDER": "true"}):
            render_response = self.client.get("/login")
        self.assertEqual(
            render_response.headers.get("Strict-Transport-Security"),
            "max-age=31536000",
        )

        with patch.dict(os.environ, {"RENDER": "false"}):
            local_response = self.client.get("/login")
        self.assertIsNone(
            local_response.headers.get("Strict-Transport-Security")
        )

    def test_login_page_uses_external_assets_without_inline_code(self):
        response = self.client.get("/login")
        self.assertEqual(response.status_code, 200)
        html = response.get_data(as_text=True)
        self.assertIn('/static/css/login.css', html)
        self.assertIn('/static/js/login.js', html)
        self.assertNotRegex(html, re.compile(r"<script\\b(?![^>]*\\bsrc=)[^>]*>", re.IGNORECASE))
        self.assertNotRegex(html, re.compile(r"\\son[a-z]+\\s*=", re.IGNORECASE))
        self.assertNotRegex(html, re.compile(r"\\sstyle\\s*=", re.IGNORECASE))

    def test_android_voice_access_uses_external_css_for_csp(self):
        project_root = os.path.dirname(os.path.dirname(__file__))
        activity_path = os.path.join(
            project_root,
            "android", "app", "src", "main", "java", "com", "jarvis",
            "assistant", "MainActivity.kt",
        )
        stylesheet_path = os.path.join(
            project_root, "static", "css", "voice-mode.css"
        )
        with open(activity_path, encoding="utf-8") as source_file:
            activity_source = source_file.read()
        with open(stylesheet_path, encoding="utf-8") as stylesheet_file:
            stylesheet = stylesheet_file.read()

        self.assertIn(
            "document.documentElement.classList.add('jarvis-android-voice-only')",
            activity_source,
        )
        self.assertNotIn("style.textContent", activity_source)
        self.assertIn("html.jarvis-android-voice-only", stylesheet)
        self.assertIn("body.jarvis-android-voice-only", stylesheet)

    def test_android_webview_enables_safe_browsing_and_blocks_third_party_cookies(self):
        project_root = os.path.dirname(os.path.dirname(__file__))
        activity_path = os.path.join(
            project_root,
            "android", "app", "src", "main", "java", "com", "jarvis",
            "assistant", "MainActivity.kt",
        )
        with open(activity_path, encoding="utf-8") as activity_file:
            activity_source = activity_file.read()

        self.assertIn("settings.safeBrowsingEnabled = true", activity_source)
        self.assertIn("pendingWebPermissionRequest !== request", activity_source)
        self.assertIn("onRelease = { view ->", activity_source)
        self.assertIn('WebViewCompat.removeWebMessageListener(view, "JarvisAndroid")', activity_source)
        self.assertIn("view.stopLoading()", activity_source)
        self.assertIn("view.destroy()", activity_source)
        self.assertIn(
            "CookieManager.getInstance().setAcceptThirdPartyCookies(this, false)",
            activity_source,
        )

    def test_service_worker_notification_click_stays_same_origin(self):
        project_root = os.path.dirname(os.path.dirname(__file__))
        worker_path = os.path.join(
            project_root, "static", "service-worker.js"
        )
        with open(worker_path, encoding="utf-8") as worker_file:
            worker_source = worker_file.read()

        self.assertIn("candidate.origin === self.location.origin", worker_source)
        self.assertIn("clientOrigin === self.location.origin", worker_source)
        self.assertIn("let target = self.location.origin + '/'", worker_source)

    def test_device_agent_responses_are_never_cached(self):
        response = self.client.get("/api/device-agent/permissions")
        self.assertEqual(response.status_code, 401)
        self.assertEqual(response.headers.get("Cache-Control"), "no-store")
        self.assertEqual(response.headers.get("Pragma"), "no-cache")
        self.assertEqual(response.headers.get("Expires"), "0")

    def test_baseline_browser_security_headers_are_present(self):
        response = self.client.get("/login")
        self.assertEqual(response.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(
            response.headers.get("Content-Security-Policy"),
            "default-src 'self'; base-uri 'self'; object-src 'none'; "
            "frame-ancestors 'none'; form-action 'self'; script-src 'self'; "
            "style-src 'self' https://fonts.googleapis.com; "
            "font-src 'self' https://fonts.gstatic.com; "
            "img-src 'self' data: blob:; media-src 'self' blob:; "
            "connect-src 'self'; worker-src 'self' blob:",
        )
        self.assertEqual(response.headers.get("X-Frame-Options"), "DENY")
        self.assertEqual(
            response.headers.get("Referrer-Policy"),
            "strict-origin-when-cross-origin",
        )
        self.assertEqual(
            response.headers.get("X-Permitted-Cross-Domain-Policies"),
            "none",
        )
        self.assertEqual(
            response.headers.get("Permissions-Policy"),
            "microphone=(self), camera=(), geolocation=()",
        )


if __name__ == "__main__":
    unittest.main()
