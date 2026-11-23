import base64
import unittest
from unittest.mock import Mock, patch

from trading.brokers.indstocks_auth import (
    INDstocksTokenGenerationError,
    generate_access_token,
    generate_totp,
)


class INDstocksTotpTests(unittest.TestCase):
    def test_rfc6238_six_digit_sha1_vector(self):
        # RFC 6238 SHA-1 test secret, Base32 encoded.
        secret = base64.b32encode(b"12345678901234567890").decode("ascii").rstrip("=")
        self.assertEqual(generate_totp(secret, timestamp=59), "287082")

    def test_rejects_missing_or_invalid_secret(self):
        with self.assertRaises(ValueError):
            generate_totp("")
        with self.assertRaises(ValueError):
            generate_totp("not base32!")

    def test_token_generation_uses_documented_headers_and_payload(self):
        session = Mock()
        response = Mock(ok=True, status_code=200)
        response.json.return_value = {"token": "issued-token"}
        session.post.return_value = response
        with patch("trading.brokers.indstocks_auth._last_generation_at", 0):
            result = generate_access_token(
                client_id="client-id", mpin="1234",
                totp_secret="GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
                session=session, clock=lambda: 1_800_000_000,
            )
        self.assertEqual(result["token"], "issued-token")
        self.assertEqual(result["expires_at"] - result["generated_at"], 86400)
        kwargs = session.post.call_args.kwargs
        self.assertEqual(kwargs["headers"]["x-api-key"], "client-id")
        self.assertEqual(kwargs["json"]["mpin"], "1234")
        self.assertRegex(kwargs["json"]["totp"], r"^\d{6}$")
        self.assertNotIn("Authorization", kwargs["headers"])
        self.assertIs(kwargs["allow_redirects"], False)

    def test_missing_credentials_fail_before_network(self):
        session = Mock()
        with self.assertRaises(ValueError):
            generate_access_token(client_id="", mpin="1", totp_secret="GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ", session=session)
        session.post.assert_not_called()

    def test_provider_failure_is_sanitized_and_not_retried(self):
        session = Mock()
        response = Mock(ok=False, status_code=403)
        session.post.return_value = response
        with patch("trading.brokers.indstocks_auth._last_generation_at", 0):
            with self.assertRaises(INDstocksTokenGenerationError) as caught:
                generate_access_token(
                    client_id="private-client", mpin="private-pin",
                    totp_secret="GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ",
                    session=session, clock=lambda: 1_800_000_000,
                )
        self.assertNotIn("private-client", str(caught.exception))
        self.assertNotIn("private-pin", str(caught.exception))
        session.post.assert_called_once()


if __name__ == "__main__":
    unittest.main()
