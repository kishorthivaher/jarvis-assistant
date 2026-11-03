"""Tests for immutable, active-Owner-only public-key registration."""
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
        private_key = ec.generate_private_key(ec.SECP256R1())
        der = private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.public_key = base64.b64encode(der).decode("ascii")

    def tearDown(self):
        self.db.close()

    def bind(self, **overrides):
        values = {
            "owner_id": "owner_1",
            "owner_device_id": "owner_device_1",
            "public_key_b64": self.public_key,
            "hardware_backed_verified": True,
            "now": 1000,
        }
        values.update(overrides)
        return bind_owner_public_key_after_verified_bootstrap(self.db, **values)

    def test_binds_once_to_active_owner_mobile(self):
        fingerprint = self.bind()
        self.assertEqual(len(fingerprint), 64)
        self.assertEqual(
            get_owner_public_key(
                self.db, owner_id="owner_1", owner_device_id="owner_device_1"
            ),
            self.public_key,
        )

    def test_existing_binding_cannot_be_replaced(self):
        first = self.bind()
        other_private = ec.generate_private_key(ec.SECP256R1())
        der = other_private.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        second = self.bind(public_key_b64=base64.b64encode(der).decode("ascii"))
        self.assertIsNone(second)
        self.assertEqual(
            get_owner_public_key(
                self.db, owner_id="owner_1", owner_device_id="owner_device_1"
            ),
            self.public_key,
        )
        self.assertEqual(len(first), 64)

    def test_requires_verified_hardware_backing(self):
        with self.assertRaises(OwnerKeyRegistryError):
            self.bind(hardware_backed_verified=False)

    def test_rejects_non_p256_key(self):
        private_key = ec.generate_private_key(ec.SECP384R1())
        der = private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        with self.assertRaises(OwnerKeyRegistryError):
            self.bind(public_key_b64=base64.b64encode(der).decode("ascii"))

    def test_rejects_non_owner_or_inactive_device(self):
        self.db.execute(
            "UPDATE jarvis_devices SET revoked_at = 900 WHERE device_id = ?",
            ("owner_device_1",),
        )
        self.assertIsNone(self.bind())

    def test_rejects_mismatched_device_and_owner(self):
        self.assertIsNone(self.bind(owner_id="owner_2"))

    def test_invalid_ids_are_rejected(self):
        with self.assertRaises(OwnerKeyRegistryError):
            self.bind(owner_id="owner id")


if __name__ == "__main__":
    unittest.main()
