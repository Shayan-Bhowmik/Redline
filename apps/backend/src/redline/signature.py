import hashlib
import hmac

PREFIX = "sha256="


def is_valid_signature(secret: str, body: bytes, header: str | None) -> bool:
    """Check X-Hub-Signature-256: "sha256=" + hex HMAC-SHA256 of the raw body."""
    if not secret or not header or not header.startswith(PREFIX):
        return False
    expected = PREFIX + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
    # Bytes, because compare_digest raises on non-ASCII str and the header is untrusted.
    return hmac.compare_digest(expected.encode(), header.encode())
