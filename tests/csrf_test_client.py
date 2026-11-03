"""Shared Flask test client defaults for browser-session CSRF coverage."""

CSRF_TEST_TOKEN = "jarvis-test-csrf-token-" + ("x" * 32)


def csrf_test_client(flask_app, origin="http://localhost"):
    """Create a test client with a session token and same-origin browser headers."""
    client = flask_app.test_client()
    client.environ_base["HTTP_X_JARVIS_CSRF"] = CSRF_TEST_TOKEN
    if origin is not None:
        client.environ_base["HTTP_ORIGIN"] = origin
    with client.session_transaction() as session:
        session["csrf_token"] = CSRF_TEST_TOKEN
    return client
