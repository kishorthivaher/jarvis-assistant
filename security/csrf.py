"""Small, constant-time helpers for session-bound CSRF validation."""

import hmac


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
