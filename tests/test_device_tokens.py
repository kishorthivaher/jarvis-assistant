"""Tests for the device credential lifecycle primitives."""

import unittest

from security.device_tokens import (
    DEVICE_TOKEN_TTL_SECONDS,
    credential_expiry,
    credential_is_valid,
    derive_rotation_token,
    hash_device_token,
    issue_device_token,
)


class DeviceTokenTests(unittest.TestCase):
    def setUp(self):
        self.secret = "s" * 48
        self.device_id = "device-123"
        self.previous_hash = "a" * 64
        self.nonce = "n" * 32

    def test_new_token_has_sufficient_entropy_shape(self):
        token = issue_device_token()
        self.assertGreaterEqual(len(token), 40)
        self.assertNotEqual(token, issue_device_token())

    def test_hash_matches_existing_app_domain_separation(self):
        import hashlib
        import hmac

        token = "test-device-token"
        expected = hmac.new(
            self.secret.encode(),
            ("device-token:" + token).encode(),
            hashlib.sha256,
        ).hexdigest()
        self.assertEqual(hash_device_token(self.secret, token), expected)

    def test_hash_rejects_missing_secret_and_invalid_token(self):
        with self.assertRaises(ValueError):
            hash_device_token("", "token")
        with self.assertRaises(ValueError):
            hash_device_token(self.secret, "")

    def test_default_expiry_is_ninety_days(self):
        self.assertEqual(
            credential_expiry(1000),
            1000 + DEVICE_TOKEN_TTL_SECONDS,
        )

    def test_expiry_rejects_invalid_ttl(self):
        for ttl in (0, 59, DEVICE_TOKEN_TTL_SECONDS + 1, True):
            with self.subTest(ttl=ttl):
                with self.assertRaises(ValueError):
                    credential_expiry(1000, ttl)

    def test_expiry_boundary_is_strict(self):
        self.assertTrue(credential_is_valid(200, 199))
        self.assertFalse(credential_is_valid(200, 200))
        self.assertFalse(credential_is_valid(200, 201))

    def test_null_expiry_preserves_legacy_device_during_migration(self):
        self.assertTrue(credential_is_valid(None, 100))

    def test_rotation_is_retry_stable_for_same_nonce(self):
        first = derive_rotation_token(
            self.secret, self.device_id, self.previous_hash, self.nonce
        )
        retry = derive_rotation_token(
            self.secret, self.device_id, self.previous_hash, self.nonce
        )
        self.assertEqual(first, retry)
        self.assertEqual(len(first), 43)

    def test_rotation_changes_when_nonce_changes(self):
        first = derive_rotation_token(
            self.secret, self.device_id, self.previous_hash, self.nonce
        )
        second = derive_rotation_token(
            self.secret, self.device_id, self.previous_hash, "x" * 32
        )
        self.assertNotEqual(first, second)

    def test_rotation_is_bound_to_device_and_prior_credential(self):
        baseline = derive_rotation_token(
            self.secret, self.device_id, self.previous_hash, self.nonce
        )
        other_device = derive_rotation_token(
            self.secret, "another-device", self.previous_hash, self.nonce
        )
        other_credential = derive_rotation_token(
            self.secret, self.device_id, "b" * 64, self.nonce
        )
        self.assertNotEqual(baseline, other_device)
        self.assertNotEqual(baseline, other_credential)

    def test_rotation_rejects_weak_secret_and_bad_nonce(self):
        with self.assertRaises(ValueError):
            derive_rotation_token(
                "short", self.device_id, self.previous_hash, self.nonce
            )
        with self.assertRaises(ValueError):
            derive_rotation_token(
                self.secret, self.device_id, self.previous_hash, "bad nonce"
            )


if __name__ == "__main__":
    unittest.main()
