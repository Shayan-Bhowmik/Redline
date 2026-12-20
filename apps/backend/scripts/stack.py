"""Start, stop or reset the local stack (P8-07): Postgres, migrations and the API in Docker.

From the repository root:
    uv run --directory apps/backend python scripts/stack.py start  # make .env, build, wait
    uv run --directory apps/backend python scripts/stack.py stop   # stop, keep the database
    uv run --directory apps/backend python scripts/stack.py reset  # delete the database, start

`start` fills every empty local-only setting in .env (creating it from .env.example) with a
random value made on this machine. It never changes a value that is already set and never
prints one. The generated GitHub values match no real app: the API starts and accepts locally
signed webhooks, but sign-in and real GitHub events need the development app's values
(docs/local-webhooks.md).
"""

import base64
import re
import secrets
import string
import subprocess
import sys
import time
import urllib.request
from collections.abc import Callable
from pathlib import Path

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

ROOT = Path(__file__).resolve().parents[3]
ENV, EXAMPLE = ROOT / ".env", ROOT / ".env.example"
HEALTH = "http://127.0.0.1:8000/health"
WAIT_SECONDS = 180  # the first build downloads the base images


def _private_key() -> str:
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    )
    return base64.b64encode(pem).decode()


LOCAL_VALUES: dict[str, Callable[[], str]] = {
    # Letters and digits only: compose puts it in a URL.
    "POSTGRES_PASSWORD": lambda: "".join(
        secrets.choice(string.ascii_letters + string.digits) for _ in range(24)
    ),
    "AUTH_TOKEN_SECRET": lambda: secrets.token_urlsafe(48),
    "GITHUB_WEBHOOK_SECRET": lambda: secrets.token_hex(32),
    "GITHUB_APP_PRIVATE_KEY_BASE64": _private_key,
    "GITHUB_APP_CLIENT_ID": lambda: "Iv-local-only",
    "GITHUB_APP_CLIENT_SECRET": lambda: "local-only",
}


def fill_env(text: str) -> tuple[str, list[str]]:
    """`text` with every empty LOCAL_VALUES setting filled in, and the names filled."""
    filled: list[str] = []

    def fill(match: re.Match[str]) -> str:
        filled.append(match[1])
        return f"{match[1]}={LOCAL_VALUES[match[1]]()}"

    pattern = rf"^({'|'.join(LOCAL_VALUES)})=[ \t]*$"
    return re.sub(pattern, fill, text, flags=re.MULTILINE), filled


def ensure_env() -> None:
    created = not ENV.exists()
    text = EXAMPLE.read_text(encoding="utf-8") if created else ENV.read_text(encoding="utf-8")
    text, filled = fill_env(text)
    if created or filled:
        ENV.write_text(text, encoding="utf-8", newline="\n")
    if created:
        print("created .env from .env.example")
    if filled:
        print("filled local-only values for: " + ", ".join(filled))


def compose(*args: str) -> None:
    subprocess.run(["docker", "compose", *args], cwd=ROOT, check=True)  # noqa: S603, S607


def wait_for_health() -> None:
    deadline = time.monotonic() + WAIT_SECONDS
    while time.monotonic() < deadline:
        try:
            with urllib.request.urlopen(HEALTH, timeout=5) as response:  # noqa: S310 - fixed local URL
                print(f"API is up: {HEALTH} -> {response.read().decode()}")
                return
        except OSError:
            time.sleep(3)
    compose("logs", "--tail", "30", "api")
    sys.exit(f"the API did not answer {HEALTH} within {WAIT_SECONDS} s; its log is above")


def start() -> None:
    ensure_env()
    compose("up", "--build", "--detach")
    wait_for_health()
    print("Dashboard: cd apps/dashboard; npm ci; npm run dev  (http://localhost:3000)")


def main() -> None:
    command = sys.argv[1] if len(sys.argv) == 2 else ""
    if command == "start":
        start()
    elif command == "stop":
        compose("down")
    elif command == "reset":
        compose("down", "--volumes")
        start()
    else:
        sys.exit("usage: stack.py start | stop | reset")


if __name__ == "__main__":
    main()
