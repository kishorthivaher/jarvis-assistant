"""Tests for action-bound, expiring, one-time Owner challenges."""
import base64
import sqlite3
import unittest

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec

from security.owner_challenges import (
    OwnerChallengeError,
    consume_owner_challenge,
    create_owner_challenge_table,
    issue_owner_challenge,
    verify_and_consume_owner_challenge,
)


class OwnerChallengeTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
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
        self.owner_id = "owner_1"
        self.device_id = "owner_device_1"
        self.db.execute("""
            INSERT INTO jarvis_devices VALUES (
                'owner_device_1', 'owner_1', 'android', 'owner', 1, NULL, NULL
            )
        """)
        create_owner_challenge_table(self.db)
        self.private_key = ec.generate_private_key(ec.SECP256R1())
        der = self.private_key.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        self.public_key_b64 = base64.b64encode(der).decode("ascii")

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

    def sign(self, payload):
        signature = self.private_key.sign(
            payload.encode("utf-8"), ec.ECDSA(hashes.SHA256())
        )
        return base64.b64encode(signature).decode("ascii")

    def verify_consume(self, challenge, signature, **overrides):
        values = {
            "public_key_b64": self.public_key_b64,
            "signature_b64": signature,
            "challenge_id": challenge.challenge_id,
            "payload": challenge.payload,
            "owner_id": self.owner_id,
            "owner_device_id": self.device_id,
            "action": "approve_request",
            "target_id": "request_123",
            "now": 1001,
        }
        values.update(overrides)
        return verify_and_consume_owner_challenge(self.db, **values)

    def test_invalid_signature_does_not_consume_challenge(self):
        challenge = self.issue()
        self.assertFalse(self.verify_consume(challenge, "not-base64!"))
        valid_signature = self.sign(challenge.payload)
        self.assertTrue(self.verify_consume(challenge, valid_signature))
        self.assertFalse(self.verify_consume(challenge, valid_signature))

    def test_signature_for_changed_payload_is_rejected_without_consumption(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.assertFalse(self.verify_consume(
            challenge, signature, payload=challenge.payload + " "
        ))
        self.assertTrue(self.verify_consume(challenge, signature))

    def test_valid_signature_with_wrong_target_does_not_consume(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.assertFalse(self.verify_consume(
            challenge, signature, target_id="other_request"
        ))
        self.assertTrue(self.verify_consume(challenge, signature))

    def test_expired_signed_challenge_is_rejected(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.assertFalse(self.verify_consume(challenge, signature, now=1090))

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


    def test_signature_from_another_p256_key_does_not_consume_challenge(self):
        challenge = self.issue()
        unrelated_key = ec.generate_private_key(ec.SECP256R1())
        signature = base64.b64encode(
            unrelated_key.sign(
                challenge.payload.encode("utf-8"),
                ec.ECDSA(hashes.SHA256()),
            )
        ).decode("ascii")

        self.assertFalse(self.verify_consume(challenge, signature))
        self.assertTrue(self.verify_consume(
            challenge, self.sign(challenge.payload)
        ))

    def test_malformed_registered_public_key_does_not_consume_challenge(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)

        self.assertFalse(self.verify_consume(
            challenge, signature, public_key_b64="not-base64!"
        ))
        self.assertTrue(self.verify_consume(challenge, signature))


    def test_revoked_owner_cannot_issue_or_consume_challenge(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.db.execute(
            "UPDATE jarvis_devices SET revoked_at = 1001 WHERE device_id = ?",
            (self.device_id,),
        )
        with self.assertRaises(OwnerChallengeError):
            self.issue(now=1002)
        self.assertFalse(self.verify_consume(challenge, signature, now=1002))

    def test_expired_owner_session_cannot_consume_existing_challenge(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.db.execute(
            "UPDATE jarvis_devices SET session_expires_at = ? WHERE device_id = ?",
            (1001, self.device_id),
        )
        self.assertFalse(self.verify_consume(challenge, signature, now=1002))

    def test_non_owner_role_cannot_consume_existing_challenge(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.db.execute(
            "UPDATE jarvis_devices SET is_owner_device = 0 WHERE device_id = ?",
            (self.device_id,),
        )
        self.assertFalse(self.verify_consume(challenge, signature, now=1002))


if __name__ == "__main__":
    unittest.main()


class _SQLiteAtomicAdapter:
    """Exercise transaction semantics locally without a live Turso database."""
    def __init__(self, connection):
        self.connection = connection

    def execute(self, sql, params=()):
        return self.connection.execute(sql, params)

    def execute_transaction(self, statements, *, require_changes=None):
        guards = require_changes or {}
        # unittest setup uses sqlite's implicit transaction; persist that
        # fixture state before opening the transaction under test.
        if self.connection.in_transaction:
            self.connection.commit()
        self.connection.execute("BEGIN IMMEDIATE")
        try:
            for index, (sql, params) in enumerate(statements):
                cursor = self.connection.execute(sql, params)
                if index in guards and cursor.rowcount != guards[index]:
                    raise RuntimeError("integer overflow: affected-row guard failed")
            self.connection.commit()
        except Exception:
            self.connection.rollback()
            raise


class OwnerChallengeAtomicMutationTests(OwnerChallengeTests):
    def setUp(self):
        super().setUp()
        from security.owner_challenges import verify_and_apply_owner_challenge
        self.apply = verify_and_apply_owner_challenge
        self.atomic_db = _SQLiteAtomicAdapter(self.db)
        self.db.execute("""
            CREATE TABLE protected_requests (
                request_id TEXT PRIMARY KEY,
                status TEXT NOT NULL
            )
        """)
        self.db.execute(
            "INSERT INTO protected_requests VALUES ('request_123', 'pending')"
        )

    def apply_challenge(self, challenge, signature, **overrides):
        values = {
            "public_key_b64": self.public_key_b64,
            "signature_b64": signature,
            "challenge_id": challenge.challenge_id,
            "payload": challenge.payload,
            "owner_id": self.owner_id,
            "owner_device_id": self.device_id,
            "action": "approve_request",
            "target_id": "request_123",
            "mutation_sql": (
                "UPDATE protected_requests SET status = 'approved' "
                "WHERE request_id = ? AND status = 'pending'"
            ),
            "mutation_params": ["request_123"],
            "now": 1001,
        }
        values.update(overrides)
        return self.apply(self.atomic_db, **values)

    def test_valid_proof_consumes_and_applies_mutation_atomically(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.assertTrue(self.apply_challenge(challenge, signature))
        self.assertEqual(
            self.db.execute(
                "SELECT status FROM protected_requests WHERE request_id = 'request_123'"
            ).fetchone()[0],
            "approved",
        )
        self.assertFalse(self.apply_challenge(challenge, signature))

    def test_stale_target_rolls_back_challenge_consumption(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.db.execute(
            "UPDATE protected_requests SET status = 'already_done'"
        )
        self.assertFalse(self.apply_challenge(challenge, signature))
        self.assertEqual(
            self.db.execute(
                "SELECT COUNT(*) FROM jarvis_owner_challenges WHERE challenge_id = ?",
                (challenge.challenge_id,),
            ).fetchone()[0],
            1,
        )

    def test_expired_or_wrongly_signed_proof_never_mutates(self):
        challenge = self.issue()
        self.assertFalse(self.apply_challenge(challenge, "invalid"))
        self.assertFalse(self.apply_challenge(
            challenge, self.sign(challenge.payload), now=1090
        ))
        self.assertEqual(
            self.db.execute(
                "SELECT status FROM protected_requests WHERE request_id = 'request_123'"
            ).fetchone()[0],
            "pending",
        )

    def test_owner_revocation_between_issue_and_apply_blocks_mutation(self):
        challenge = self.issue()
        signature = self.sign(challenge.payload)
        self.db.execute(
            "UPDATE jarvis_devices SET revoked_at = 1001 WHERE device_id = ?",
            (self.device_id,),
        )
        self.assertFalse(self.apply_challenge(challenge, signature))
        self.assertEqual(
            self.db.execute(
                "SELECT status FROM protected_requests WHERE request_id = 'request_123'"
            ).fetchone()[0],
            "pending",
        )
