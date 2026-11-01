"""Generate VAPID credentials for browser push notifications."""
import base64
import secrets
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec


def b64url(value):
    return base64.urlsafe_b64encode(value).decode("ascii").rstrip("=")


def main():
    key = ec.generate_private_key(ec.SECP256R1())
    private_value = key.private_numbers().private_value.to_bytes(32, "big")
    public_value = key.public_key().public_bytes(
        serialization.Encoding.X962,
        serialization.PublicFormat.UncompressedPoint,
    )
    print("VAPID_PUBLIC_KEY=" + b64url(public_value))
    print("VAPID_PRIVATE_KEY=" + b64url(private_value))
    print("AUTOMATION_DISPATCH_TOKEN=" + secrets.token_urlsafe(40))
    print("VAPID_SUBJECT=mailto:your-email@example.com")


if __name__ == "__main__":
    main()
