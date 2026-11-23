"""Read-only INDstocks adapter contract tests.

No live broker credentials or network requests are used.
"""
import unittest
from unittest.mock import Mock

from trading.brokers.indstocks import INDstocksAPIError, INDstocksReadOnlyClient


class INDstocksReadOnlyClientTests(unittest.TestCase):
    def response(self, status=200, payload=None):
        result = Mock()
        result.status_code = status
        result.ok = 200 <= status < 300
        result.json.return_value = payload if payload is not None else {"data": {}}
        return result

    def test_profile_connection_uses_read_only_get_and_discards_profile(self):
        session = Mock()
        session.get.return_value = self.response(payload={"data": {"email": "private@example.com"}})
        client = INDstocksReadOnlyClient("private-token", session=session)

        result = client.test_connection()

        self.assertEqual(result, {"connected": True})
        session.get.assert_called_once()
        args, kwargs = session.get.call_args
        self.assertEqual(args[0], "https://api.indstocks.com/user/profile")
        self.assertEqual(kwargs["headers"]["Authorization"], "private-token")
        self.assertFalse(kwargs["allow_redirects"])

    def test_token_provider_is_used_without_browser_supplied_credentials(self):
        session = Mock()
        session.get.return_value = self.response(payload={"data": {"live_price": 123.4}})
        provider = Mock(return_value="server-token")
        client = INDstocksReadOnlyClient(token_provider=provider, session=session)

        client._get("/market/quotes/full", {"scrip-codes": "NSE_1"})

        provider.assert_called_once_with()
        self.assertEqual(session.get.call_args.kwargs["headers"]["Authorization"], "server-token")

    def test_auth_rejection_invalidates_exact_token_and_returns_sanitized_error(self):
        session = Mock()
        session.get.return_value = self.response(
            status=401, payload={"message": "token private-token rejected"}
        )
        invalidator = Mock()
        client = INDstocksReadOnlyClient(
            token_provider=lambda: "private-token",
            token_invalidator=invalidator,
            session=session,
        )

        with self.assertRaises(INDstocksAPIError) as raised:
            client.test_connection()

        self.assertEqual(raised.exception.status_code, 401)
        self.assertNotIn("private-token", str(raised.exception))
        invalidator.assert_called_once_with("private-token")

    def test_redirects_are_not_followed(self):
        session = Mock()
        session.get.return_value = self.response(status=302)
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(INDstocksAPIError):
            client.test_connection()

        self.assertFalse(session.get.call_args.kwargs["allow_redirects"])

    def test_unsupported_underlying_is_rejected_before_network_call(self):
        session = Mock()
        client = INDstocksReadOnlyClient("private-token", session=session)

        with self.assertRaises(ValueError):
            client.list_expiries("UNKNOWN")

        session.get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
