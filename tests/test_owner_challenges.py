"""Tests for action-bound, expiring, one-time Owner challenges."""
import sqlite3
import unittest

from security.owner_challenges import (
    OwnerChallengeError,
    consume_owner_challenge,
    create_owner_challenge_table,
    issue_owner_challenge,
)


class OwnerChallengeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        create_owner_challenge_table(self.db)
        self.owner_id = "owner_1"
        self.device_id = "owner_device_1"

    def tearDown(self):
        self.db.close()

    def issue(self, **overrides):
        values = {
            "owner_id": self.owner_id,
            "owner_device_id": self.device_id,
            "action": "approve_request",
            "target_id": "request_123",
            "now": 1000,
            "ttl_seconds": 90,
        }
        values.update(overrides)
        return issue_owner_challenge(self.db, **values)

    def consume(self, challenge, **overrides):
        values = {
            "challenge_id": challenge.challenge_id,
            "payload": challenge.payload,
            "owner_id": self.owner_id,
            "owner_device_id": self.device_id,
            "action": "approve_request",
            "target_id": "request_123",
            "now": 1001,
        }
        values.update(overrides)
        return consume_owner_challenge(self.db, **values)

    def test_issue_returns_canonical_bound_payload(self):
        challenge = self.issue()
        self.assertEqual(challenge.expires_at, 1090)
        self.assertIn('"action":"approve_request"', challenge.payload)
        self.assertIn('"owner_device_id":"owner_device_1"', challenge.payload)

    def test_valid_challenge_consumes_once(self):
        challenge = self.issue()
        self.assertTrue(self.consume(challenge))
        self.assertFalse(self.consume(challenge))

    def test_expired_challenge_is_rejected(self):
        challenge = self.issue()
        self.assertFalse(self.consume(challenge, now=1090))

    def test_action_device_owner_and_target_are_bound(self):
        for field, value in (
            ("action", "reject_request"),
            ("owner_device_id", "other_device"),
            ("owner_id", "other_owner"),
            ("target_id", "other_request"),
        ):
            challenge = self.issue()
            self.assertFalse(self.consume(challenge, **{field: value}))

    def test_modified_payload_is_rejected(self):
        challenge = self.issue()
        self.assertFalse(self.consume(
            challenge, payload=challenge.payload + " "
        ))

    def test_challenge_cannot_be_consumed_before_expiry_or_after_wrong_binding(self):
        challenge = self.issue()
        self.assertFalse(self.consume(challenge, now=999))
        self.assertTrue(self.consume(challenge, now=1001))

    def test_ttl_is_bounded(self):
        with self.assertRaises(OwnerChallengeError):
            self.issue(ttl_seconds=121)
        with self.assertRaises(OwnerChallengeError):
            self.issue(ttl_seconds=0)

    def test_invalid_identifiers_are_rejected(self):
        with self.assertRaises(OwnerChallengeError):
            self.issue(owner_id="bad owner id")


if __name__ == "__main__":
    unittest.main()
