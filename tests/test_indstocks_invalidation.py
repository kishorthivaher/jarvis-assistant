"""Regression tests for invalidating rejected INDstocks bearer tokens."""
import unittest
from unittest.mock import Mock

from trading.brokers.indstocks import INDstocksAPIError, INDstocksReadOnlyClient


class INDstocksTokenInvalidationTests(unittest.TestCase):
    def make_client(self, status_code, invalidator=None):
        response = Mock()
        response.status_code = status_code
        response.ok = False
        session = Mock()
        session.get.return_value = response
        client = INDstocksReadOnlyClient(
            token_provider=lambda: "cached-token",
            token_invalidator=invalidator,
            session=session,
            min_request_interval=0.2,
        )
        return client, session

    def test_401_invalidates_exact_token_used_by_request(self):
        invalidator = Mock(return_value=True)
        client, session = self.make_client(401, invalidator)

        with self.assertRaises(INDstocksAPIError) as raised:
            client._get("/user/profile")

        self.assertEqual(raised.exception.status_code, 401)
        invalidator.assert_called_once_with("cached-token")
        self.assertEqual(
            session.get.call_args.kwargs["headers"]["Authorization"],
            "cached-token",
        )

    def test_403_invalidates_exact_token_used_by_request(self):
        invalidator = Mock(return_value=True)
        client, _ = self.make_client(403, invalidator)

        with self.assertRaises(INDstocksAPIError) as raised:
            client._get("/user/profile")

        self.assertEqual(raised.exception.status_code, 403)
        invalidator.assert_called_once_with("cached-token")

    def test_rate_limit_does_not_invalidate_token(self):
        invalidator = Mock(return_value=True)
        client, _ = self.make_client(429, invalidator)

        with self.assertRaises(INDstocksAPIError) as raised:
            client._get("/user/profile")

        self.assertEqual(raised.exception.status_code, 429)
        invalidator.assert_not_called()

    def test_invalidation_storage_failure_does_not_leak_or_mask_auth_error(self):
        invalidator = Mock(side_effect=RuntimeError("private database detail"))
        client, _ = self.make_client(401, invalidator)

        with self.assertRaises(INDstocksAPIError) as raised:
            client._get("/user/profile")

        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn("private database detail", str(raised.exception))
        self.assertIn("invalid, expired, or revoked", str(raised.exception))


if __name__ == "__main__":
    unittest.main()
