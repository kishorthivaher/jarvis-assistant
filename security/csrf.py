"""Small, constant-time helpers for session-bound CSRF validation."""

import hmac
from urllib.parse import urlsplit


def csrf_token_is_valid(expected, supplied):
    """Return True only when both CSRF token values are non-empty strings."""
    return (
        isinstance(expected, str)
        and bool(expected)
        and isinstance(supplied, str)
        and bool(supplied)
        and expected.isascii()
        and supplied.isascii()
        and hmac.compare_digest(expected, supplied)
    )


def same_origin_request_is_valid(origin, host, expected_scheme, fetch_site=None):
    """Fail closed unless browser Origin and Fetch Metadata prove same-origin."""
    if not isinstance(fetch_site, str):
        fetch_site = ""
    if fetch_site.strip().lower() == "cross-site" or not isinstance(origin, str) or not origin:
        return False
    if not isinstance(host, str) or not host or not isinstance(expected_scheme, str):
        return False
    try:
        parsed = urlsplit(origin)
    except ValueError:
        return False
    return (
        parsed.scheme == expected_scheme
        and parsed.netloc.lower() == host.lower()
        and parsed.username is None
        and parsed.password is None
        and not parsed.path
        and not parsed.query
        and not parsed.fragment
    )


def csrf_request_requires_token(method, path):
    """Only browser-session unsafe methods require a CSRF token."""
    return (
        isinstance(method, str)
        and method.upper() in {"POST", "PUT", "PATCH", "DELETE"}
        and not (isinstance(path, str) and path.startswith("/api/device-agent/"))
    )
