"""Cryptographic primitives for JARVIS Owner Mobile proof-of-possession.

This module deliberately contains no Flask routes or enrollment policy. It only
validates and verifies P-256 ECDSA public keys/signatures. Callers must still
bind a challenge to an owner, action, target, and expiry, and consume it once
inside an atomic database operation.
"""
from __future__ import annotations

import base64
import binascii

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec


MAX_PUBLIC_KEY_B64_LENGTH = 2048
MAX_SIGNATURE_B64_LENGTH = 256
MAX_CHALLENGE_BYTES = 2048


class OwnerSignatureError(ValueError):
    """Raised when an Owner public key or signature is malformed."""


def _decode_b64(value: str, *, maximum: int, field: str) -> bytes:
    if not isinstance(value, str) or not value or len(value) > maximum:
        raise OwnerSignatureError(f"Invalid {field}.")
    try:
        return base64.b64decode(value, validate=True)
    except (binascii.Error, ValueError) as exc:
        raise OwnerSignatureError(f"Invalid {field} encoding.") from exc


def load_owner_public_key(public_key_b64: str) -> ec.EllipticCurvePublicKey:
    """Load a DER SubjectPublicKeyInfo key and require exactly NIST P-256."""
    der = _decode_b64(
        public_key_b64,
        maximum=MAX_PUBLIC_KEY_B64_LENGTH,
        field="Owner public key",
    )
    try:
        key = serialization.load_der_public_key(der)
    except (TypeError, ValueError) as exc:
        raise OwnerSignatureError("Invalid Owner public key.") from exc

    if not isinstance(key, ec.EllipticCurvePublicKey):
        raise OwnerSignatureError("Owner key must be an EC signing key.")
    if not isinstance(key.curve, ec.SECP256R1):
        raise OwnerSignatureError("Owner key must use the P-256 curve.")
    return key


def verify_owner_signature(
    public_key_b64: str,
    challenge: str,
    signature_b64: str,
) -> bool:
    """Verify Android SHA256withECDSA signature over the exact UTF-8 challenge.

    The challenge must already be a server-generated, action-bound,
    short-lived opaque value. This function does not provide replay protection.
    """
    if not isinstance(challenge, str):
        raise OwnerSignatureError("Invalid Owner challenge.")
    challenge_bytes = challenge.encode("utf-8")
    if not challenge_bytes or len(challenge_bytes) > MAX_CHALLENGE_BYTES:
        raise OwnerSignatureError("Invalid Owner challenge length.")

    key = load_owner_public_key(public_key_b64)
    signature = _decode_b64(
        signature_b64,
        maximum=MAX_SIGNATURE_B64_LENGTH,
        field="Owner signature",
    )
    try:
        key.verify(signature, challenge_bytes, ec.ECDSA(hashes.SHA256()))
    except InvalidSignature:
        return False
    except (TypeError, ValueError) as exc:
        raise OwnerSignatureError("Malformed Owner signature.") from exc
    return True


def public_key_fingerprint(public_key_b64: str) -> str:
    """Return a stable SHA-256 fingerprint of the validated DER public key."""
    der = _decode_b64(
        public_key_b64,
        maximum=MAX_PUBLIC_KEY_B64_LENGTH,
        field="Owner public key",
    )
    # Validate the key/curve before deriving a fingerprint.
    load_owner_public_key(public_key_b64)
    digest = hashes.Hash(hashes.SHA256())
    digest.update(der)
    return digest.finalize().hex()
