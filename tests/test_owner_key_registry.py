"""Tests for one-time bootstrap and immutable Owner public-key registration."""
import base64
import sqlite3
import unittest

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec

from security.owner_key_registry import (
    OwnerKeyRegistryError,
    bind_owner_public_key_after_verified_bootstrap,
    create_owner_key_registry_table,
    get_owner_public_key,
    issue_owner_bootstrap_token,
)


class OwnerKeyRegistryTests(unittest.TestCase):
    def setUp(self):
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
        create_owner_key_registry_table(self.db)
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        self.public_key = self.public_key_for(self.private_key)

    @staticmethod
    def public_key_for(private_key):
        der = private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        return base64.b64encode(der).decode("ascii")

    def tearDown(self):
        self.db.close()

    def issue(self, **overrides):
        values = {
            "owner_id": "owner_1",
            "owner_device_id": "owner_device_1",
            "operator_authorized": True,
            "now": 1000,
            "ttl_seconds": 600,
        }
        values.update(overrides)
        return issue_owner_bootstrap_token(self.db, **values)

    def bind(self, token, **overrides):
        values = {
            "owner_id": "owner_1",
            "owner_device_id": "owner_device_1",
            "public_key_b64": self.public_key,
            "bootstrap_token": token,
            "hardware_backed_verified": True,
            "now": 1001,
        }
        values.update(overrides)
        return bind_owner_public_key_after_verified_bootstrap(self.db, **values)

    def test_binds_once_and_consumes_token_atomically(self):
        token = self.issue()
        fingerprint = self.bind(token)
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(
            get_owner_public_key(
                self.db, owner_id="owner_1", owner_device_id="owner_device_1"
            ),
            self.public_key,
        )
        self.assertIsNone(self.bind(token))

    def test_enrolled_key_cannot_be_replaced_or_rebootstrapped(self):
        token = self.issue()
        self.assertIsNotNone(self.bind(token))
        self.assertIsNone(self.issue(now=2000))
        other = ec.generate_private_key(ec.SECP256R1())
        self.assertIsNone(self.bind(
            token, public_key_b64=self.public_key_for(other)
        ))
        self.assertEqual(
            get_owner_public_key(
                self.db, owner_id="owner_1", owner_device_id="owner_device_1"
            ),
            self.public_key,
        )

    def test_requires_trusted_operator_for_bootstrap_issue(self):
        with self.assertRaises(OwnerKeyRegistryError):
            self.issue(operator_authorized=False)

    def test_bootstrap_token_is_hashed_not_stored(self):
        token = self.issue()
        row = self.db.execute(
            "SELECT bootstrap_token_hash FROM jarvis_owner_keys"
        ).fetchone()
        self.assertNotEqual(row["bootstrap_token_hash"], token)
        self.assertEqual(len(row["bootstrap_token_hash"]), 64)

    def test_expired_token_is_rejected(self):
        token = self.issue()
        self.assertIsNone(self.bind(token, now=1600))

    def test_expired_pending_token_can_be_reissued_once(self):
        first = self.issue()
        second = self.issue(now=1600)
        self.assertIsNotNone(second)
        self.assertNotEqual(first, second)
        self.assertIsNone(self.bind(first, now=1601))
        self.assertIsNotNone(self.bind(second, now=1601))

    def test_wrong_token_and_wrong_owner_device_are_rejected(self):
        token = self.issue()
        self.assertIsNone(self.bind(token + "x"))
        self.assertIsNone(self.bind(token, owner_id="owner_2"))
        self.assertIsNone(self.bind(token, owner_device_id="other_device"))
        self.assertIsNotNone(self.bind(token))

    def test_requires_server_verified_hardware_attestation(self):
        token = self.issue()
        with self.assertRaises(OwnerKeyRegistryError):
            self.bind(token, hardware_backed_verified=False)
        self.assertIsNotNone(self.bind(token))

    def test_rejects_non_p256_key(self):
        token = self.issue()
        other = ec.generate_private_key(ec.SECP384R1())
        with self.assertRaises(OwnerKeyRegistryError):
            self.bind(token, public_key_b64=self.public_key_for(other))
        self.assertIsNotNone(self.bind(token))

    def test_revoked_or_non_owner_device_cannot_enroll(self):
        token = self.issue()
        self.db.execute(
            "UPDATE jarvis_devices SET revoked_at = 1000 WHERE device_id = ?",
            ("owner_device_1",),
        )
        self.assertIsNone(self.bind(token))

    def test_bootstrap_ttl_is_bounded(self):
        with self.assertRaises(OwnerKeyRegistryError):
            self.issue(ttl_seconds=901)
        with self.assertRaises(OwnerKeyRegistryError):
            self.issue(ttl_seconds=0)

    def test_invalid_ids_are_rejected(self):
        with self.assertRaises(OwnerKeyRegistryError):
            self.issue(owner_id="owner id")


    def test_bootstrap_is_not_issued_for_expired_or_revoked_owner_device(self):
        self.db.execute(
            "UPDATE jarvis_devices SET session_expires_at = ? WHERE device_id = ?",
            (999, "owner_device_1"),
        )
        self.assertIsNone(self.issue(now=1000))
        self.db.execute(
            "UPDATE jarvis_devices SET session_expires_at = NULL, revoked_at = ? WHERE device_id = ?",
            (1000, "owner_device_1"),
        )
        self.assertIsNone(self.issue(now=1001))

    def test_bootstrap_cannot_be_moved_to_a_different_owner_device(self):
        first = self.issue()
        self.db.execute("""
            INSERT INTO jarvis_devices VALUES (
                'owner_device_2', 'owner_1', 'android', 'owner', 1, NULL, NULL
            )
        """)
        self.assertIsNone(self.issue(
            owner_device_id="owner_device_2", now=1600
        ))
        self.assertIsNotNone(self.bind(first, now=1001))

    def test_bootstrap_expiry_boundary_is_exclusive(self):
        token = self.issue()
        self.assertIsNone(self.bind(token, now=1600))
        self.assertIsNotNone(self.bind(token, now=1599))

    def test_owner_device_session_must_still_be_active_when_key_is_bound(self):
        token = self.issue()
        self.db.execute(
            "UPDATE jarvis_devices SET session_expires_at = ? WHERE device_id = ?",
            (1000, "owner_device_1"),
        )
        self.assertIsNone(self.bind(token, now=1001))


    def test_registered_key_is_not_returned_for_revoked_owner_device(self):
        token = self.issue()
        self.assertIsNotNone(self.bind(token))
        self.db.execute(
            "UPDATE jarvis_devices SET revoked_at = 1000 WHERE device_id = ?",
            ("owner_device_1",),
        )
        self.assertIsNone(get_owner_public_key(
            self.db, owner_id="owner_1", owner_device_id="owner_device_1"
        ))

    def test_registered_key_is_not_returned_after_owner_session_expiry(self):
        token = self.issue()
        self.assertIsNotNone(self.bind(token))
        self.db.execute(
            "UPDATE jarvis_devices SET session_expires_at = ? WHERE device_id = ?",
            (1, "owner_device_1"),
        )
        self.assertIsNone(get_owner_public_key(
            self.db, owner_id="owner_1", owner_device_id="owner_device_1"
        ))

    def test_registered_key_is_not_returned_if_owner_device_role_changes(self):
        token = self.issue()
        self.assertIsNotNone(self.bind(token))
        self.db.execute(
            "UPDATE jarvis_devices SET is_owner_device = 0 WHERE device_id = ?",
            ("owner_device_1",),
        )
        self.assertIsNone(get_owner_public_key(
            self.db, owner_id="owner_1", owner_device_id="owner_device_1"
        ))


if __name__ == "__main__":
    unittest.main()
