"""Tests for JARVIS email validation, approval, and provider handling."""

import unittest
from unittest.mock import Mock, patch

from tools.email import send_email


class EmailSafetyTests(unittest.TestCase):

    @patch("tools.email.requests.post")
    def test_email_blocked_without_approval(self, mock_post):
        result = send_email(
            "test@example.com", "Test", "Hello Boss", approved=False
        )
        self.assertFalse(result["success"])
        self.assertIn("approval", result["message"].lower())
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_truthy_non_boolean_approval_is_rejected(self, mock_post):
        result = send_email(
            "test@example.com", "Test", "Hello Boss", approved="yes"
        )
        self.assertFalse(result["success"])
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_email_blocked_without_api_configuration(self, mock_post):
        with patch.dict(
            "os.environ",
            {
                "BREVO_API_KEY": "",
                "BREVO_SENDER_EMAIL": "",
                "BREVO_SENDER_NAME": "JARVIS",
            },
        ):
            result = send_email(
                "test@example.com", "Test", "Hello Boss", approved=True
            )
        self.assertFalse(result["success"])
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_invalid_recipient_is_not_sent(self, mock_post):
        result = send_email(
            "invalid-email", "Test", "Hello Boss", approved=True
        )
        self.assertFalse(result["success"])
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_subject_header_injection_is_rejected(self, mock_post):
        result = send_email(
            "test@example.com", "Hello\\nBcc: victim@example.com",
            "Hello Boss", approved=True
        )
        self.assertFalse(result["success"])
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_email_body_length_is_bounded(self, mock_post):
        result = send_email(
            "test@example.com", "Test", "x" * 10001, approved=True
        )
        self.assertFalse(result["success"])
        mock_post.assert_not_called()

    @patch("tools.email.requests.post")
    def test_approved_email_is_sent_as_plain_text(self, mock_post):
        mock_post.return_value = Mock(status_code=201)
        with patch.dict(
            "os.environ",
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
                "BREVO_SENDER_NAME": "JARVIS",
            },
        ):
            result = send_email(
                "test@example.com", "Hello", "Hello Boss", approved=True
            )
        self.assertTrue(result["success"])
        kwargs = mock_post.call_args.kwargs
        self.assertEqual(kwargs["json"]["to"], [{"email": "test@example.com"}])
        self.assertEqual(kwargs["json"]["textContent"], "Hello Boss")
        self.assertEqual(kwargs["timeout"], 15)

    @patch("tools.email.requests.post")
    def test_provider_failure_does_not_expose_response_body(self, mock_post):
        mock_post.return_value = Mock(
            status_code=500, text="private provider detail"
        )
        with patch.dict(
            "os.environ",
            {
                "BREVO_API_KEY": "test-key",
                "BREVO_SENDER_EMAIL": "sender@example.com",
                "BREVO_SENDER_NAME": "JARVIS",
            },
        ):
            result = send_email(
                "test@example.com", "Hello", "Hello Boss", approved=True
            )
        self.assertFalse(result["success"])
        self.assertNotIn("private provider detail", str(result))


if __name__ == "__main__":
    unittest.main()
