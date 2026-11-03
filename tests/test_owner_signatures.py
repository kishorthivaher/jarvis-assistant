"""Tests for JARVIS Owner Mobile P-256 signature primitives."""
import base64
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from security.owner_signatures import (
    OwnerSignatureError,
    load_owner_public_key,
    public_key_fingerprint,
    verify_owner_signature,
)


def _b64(value: bytes) -> str:
    return base64.b64encode(value).decode("ascii")


class OwnerSignatureTests(unittest.TestCase):
    def setUp(self):
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        der = self.private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.public_key = _b64(der)
        self.challenge = "jarvis-owner-v1|approve|request_123|nonce_456|expires_2000000000"
        self.signature = _b64(self.private_key.sign(
            self.challenge.encode("utf-8"), ec.ECDSA(hashes.SHA256())
        ))

    def test_accepts_valid_p256_signature(self):
        self.assertTrue(verify_owner_signature(
            self.public_key, self.challenge, self.signature
        ))

    def test_rejects_signature_for_modified_challenge(self):
        self.assertFalse(verify_owner_signature(
            self.public_key, self.challenge + "|changed", self.signature
        ))

    def test_rejects_signature_from_another_key(self):
        other = ec.generate_private_key(ec.SECP256R1())
        der = other.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.assertFalse(verify_owner_signature(
            _b64(der), self.challenge, self.signature
        ))

    def test_rejects_non_p256_curve(self):
        other = ec.generate_private_key(ec.SECP384R1())
        der = other.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        with self.assertRaises(OwnerSignatureError):
            load_owner_public_key(_b64(der))

    def test_rejects_rsa_public_key(self):
        from cryptography.hazmat.primitives.asymmetric import rsa
        other = rsa.generate_private_key(public_exponent=65537, key_size=2048)
        der = other.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        with self.assertRaises(OwnerSignatureError):
            load_owner_public_key(_b64(der))

    def test_rejects_malformed_base64_and_oversized_input(self):
        with self.assertRaises(OwnerSignatureError):
            load_owner_public_key("not base64!")
        with self.assertRaises(OwnerSignatureError):
            verify_owner_signature(self.public_key, self.challenge, "x" * 300)

    def test_rejects_empty_or_oversized_challenge(self):
        with self.assertRaises(OwnerSignatureError):
            verify_owner_signature(self.public_key, "", self.signature)
        with self.assertRaises(OwnerSignatureError):
            verify_owner_signature(self.public_key, "x" * 2049, self.signature)

    def test_fingerprint_is_stable_and_sha256_sized(self):
        fingerprint = public_key_fingerprint(self.public_key)
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(fingerprint, public_key_fingerprint(self.public_key))



class OwnerChallengeTests(unittest.TestCase):
    def setUp(self):
        import sqlite3
        from security.owner_challenges import (
            create_owner_challenge_table, issue_owner_challenge,
        )
        self.db = sqlite3.connect(":memory:")
        self.db.row_factory = sqlite3.Row
        self.db.execute("""
            CREATE TABLE jarvis_devices (
                device_id TEXT PRIMARY KEY,
                owner_id TEXT NOT NULL,
                platform TEXT NOT NULL,
                session_type TEXT NOT NULL,
                is_owner_device INTEGER NOT NULL,
                revoked_at INTEGER,
                session_expires_at INTEGER
            )
        """)
        self.db.execute("""
            INSERT INTO jarvis_devices VALUES (
                'owner_device_1', 'owner_1', 'android', 'owner', 1, NULL, NULL
            )
        """)
        create_owner_challenge_table(self.db)
        self.challenge = issue_owner_challenge(
            self.db, owner_id="owner_1", owner_device_id="owner_device_1",
            action="device.approve", target_id="request_1", now=1_000,
            ttl_seconds=90,
        )

    def tearDown(self):
        self.db.close()

    def _consume(self, **overrides):
        from security.owner_challenges import consume_owner_challenge
        args = {
            "challenge_id": self.challenge.challenge_id,
            "payload": self.challenge.payload,
            "owner_id": "owner_1",
            "owner_device_id": "owner_device_1",
            "action": "device.approve",
            "target_id": "request_1",
            "now": 1_001,
        }
        args.update(overrides)
        return consume_owner_challenge(self.db, **args)

    def test_challenge_is_single_use(self):
        self.assertTrue(self._consume())
        self.assertFalse(self._consume())

    def test_challenge_is_bound_to_owner_device_action_and_target(self):
        self.assertFalse(self._consume(owner_device_id="other_device"))
        self.assertFalse(self._consume(action="device.reject"))
        self.assertFalse(self._consume(target_id="other_request"))

    def test_challenge_rejects_tampering_expiry_and_pre_issue_use(self):
        self.assertFalse(self._consume(payload=self.challenge.payload + " "))
        self.assertFalse(self._consume(now=self.challenge.expires_at))
        self.assertFalse(self._consume(now=999))

    def test_challenge_rejects_invalid_ttl_and_identifiers(self):
        from security.owner_challenges import OwnerChallengeError, issue_owner_challenge
        with self.assertRaises(OwnerChallengeError):
            issue_owner_challenge(
                self.db, owner_id="owner_1", owner_device_id="owner_device_1",
                action="device.approve", target_id="request_2", now=1_000,
                ttl_seconds=121,
            )
        with self.assertRaises(OwnerChallengeError):
            issue_owner_challenge(
                self.db, owner_id="owner/1", owner_device_id="owner_device_1",
                action="device.approve", target_id="request_2", now=1_000,
            )


if __name__ == "__main__":
    unittest.main()
