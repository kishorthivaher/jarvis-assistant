
"""Tests for JARVIS email tool safety."""

import unittest
from unittest.mock import patch

from tools.email import send_email


class EmailSafetyTests(unittest.TestCase):

    @patch("tools.email.requests.post")
    def test_email_blocked_without_approval(self, mock_post):
        send_email(
            "test@example.com",
            "Test",
            "Hello Boss",
            approved=False
        )

        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_email_blocked_without_api_key(self, mock_post):
        with patch.dict(
            "os.environ",
            {
                "BREVO_API_KEY": "",
                "BREVO_SENDER_EMAIL": ""
            }
        ):
            send_email(
                "test@example.com",
                "Test",
                "Hello Boss",
                approved=True
            )

        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_invalid_email_not_sent(self, mock_post):
        send_email(
            "invalid-email",
            "Test",
            "Hello Boss",
            approved=True
        )

        mock_post.assert_not_called()


if __name__ == "__main__":
    unittest.main()
