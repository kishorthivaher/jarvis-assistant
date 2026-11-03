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


if __name__ == "__main__":
    unittest.main()
