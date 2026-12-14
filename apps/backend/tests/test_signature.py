import pytest

from redline.signature import is_valid_signature

# Test vector from GitHub's "Validating webhook deliveries" docs.
SECRET = "It's a Secret to Everybody"
BODY = b"Hello, World!"
GOOD = "sha256=757107ea0eb2509fc211221cce984b8a37570b6d7586c22c46f4379c8b043e17"


def test_github_documented_vector() -> None:
    assert is_valid_signature(SECRET, BODY, GOOD)


@pytest.mark.parametrize(
    ("secret", "body", "header"),
    [
        ("wrong secret", BODY, GOOD),  # forged: signed with another secret
        (SECRET, b"Hello, World?", GOOD),  # tampered body
        (SECRET, BODY, None),  # missing header
        (SECRET, BODY, ""),  # empty header
        (SECRET, BODY, GOOD.removeprefix("sha256=")),  # no prefix
        (SECRET, BODY, "sha1=" + GOOD.removeprefix("sha256=")),  # wrong algorithm
        (SECRET, BODY, GOOD.upper()),  # GitHub sends lowercase hex
        (SECRET, BODY, GOOD[:-1]),  # truncated
        (SECRET, BODY, GOOD + "0"),  # extended
        (SECRET, BODY, "sha256=é" + "0" * 63),  # non-ASCII must not raise
        ("", BODY, GOOD),  # unset secret never validates
    ],
)
def test_rejects(secret: str, body: bytes, header: str | None) -> None:
    assert not is_valid_signature(secret, body, header)
