"""P6-05: the startup settings check, and no secret in logs."""

import base64
import hashlib
import hmac
import logging
import os
import subprocess
import sys
from pathlib import Path

import pytest
from conftest import BACKEND
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker

from redline.main import app
from redline.settings import REQUIRED, problems

REPO = BACKEND.parents[1]


def test_valid_settings_pass(valid_settings: dict[str, str]) -> None:
    assert problems({**valid_settings, "DATABASE_URL": "postgresql://u:p@h/db"}) == []


def test_every_missing_setting_is_named_at_once() -> None:
    assert problems({}) == [f"{name} is not set" for name in REQUIRED]


def test_malformed_settings_are_named_without_their_values(
    valid_settings: dict[str, str],
) -> None:
    secret_ish = {
        "DATABASE_URL": "mysql://user:db-password-XYZ@host/db",
        "GITHUB_APP_CLIENT_ID": "123456",
        "GITHUB_APP_PRIVATE_KEY_BASE64": base64.b64encode(b"not-a-key-XYZ").decode(),
        "AUTH_TOKEN_SECRET": "short-secret-XYZ",
        "API_PUBLIC_URL": "ftp://api-XYZ",
        "DASHBOARD_URL": "dashboard-XYZ",
        "REVIEW_RETENTION_DAYS": "0",
    }
    found = problems({**valid_settings, **secret_ish})
    assert found == [
        "DATABASE_URL is not a postgresql:// or sqlite:/// URL",
        "GITHUB_APP_CLIENT_ID is the numeric App ID; use the Client ID (Iv...)",
        "GITHUB_APP_PRIVATE_KEY_BASE64 is not a base64-encoded PEM private key",
        "AUTH_TOKEN_SECRET is shorter than 32 characters",
        "API_PUBLIC_URL is not an http(s) URL",
        "DASHBOARD_URL is not an http(s) URL",
        "REVIEW_RETENTION_DAYS is not a whole number of at least 1",
    ]
    assert "XYZ" not in " ".join(found)
    assert problems(
        {**valid_settings, "DATABASE_URL": "sqlite:///x.db", "REVIEW_RETENTION_DAYS": "abc"}
    ) == ["REVIEW_RETENTION_DAYS is not a whole number of at least 1"]


def test_server_refuses_to_start_and_says_why(
    valid_settings: dict[str, str], tmp_path: Path
) -> None:
    env = {**os.environ, **valid_settings, "DATABASE_URL": f"sqlite:///{tmp_path / 'x.db'}"}
    del env["GITHUB_WEBHOOK_SECRET"]
    result = subprocess.run(  # noqa: S603 - fixed arguments, the server under test
        [sys.executable, "-m", "uvicorn", "redline.main:app", "--port", "0"],
        capture_output=True,
        text=True,
        env=env,
        timeout=60,
        check=False,
    )
    output = result.stdout + result.stderr
    assert result.returncode != 0
    assert "refusing to start, fix these settings: GITHUB_WEBHOOK_SECRET is not set" in output
    assert "Application startup failed" in output
    for name, value in valid_settings.items():
        assert value not in output, name


def test_no_secret_in_logs_from_startup_and_a_webhook(
    migrated_factory: sessionmaker[Session],
    valid_settings: dict[str, str],
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    body = b'{"zen": "secret check"}'
    signature = hmac.new(
        valid_settings["GITHUB_WEBHOOK_SECRET"].encode(), body, hashlib.sha256
    ).hexdigest()
    with TestClient(app) as client:
        response = client.post(
            "/webhook",
            content=body,
            headers={
                "X-GitHub-Event": "ping",
                "X-GitHub-Delivery": "p6-05-logs",
                "X-Hub-Signature-256": "sha256=" + signature,
            },
        )
    assert response.status_code == 200
    assert "webhook ignored delivery=p6-05-logs" in caplog.text
    for name in (
        "GITHUB_WEBHOOK_SECRET",
        "GITHUB_APP_CLIENT_SECRET",
        "AUTH_TOKEN_SECRET",
        "GITHUB_APP_PRIVATE_KEY_BASE64",
    ):
        assert valid_settings[name] not in caplog.text, name
    assert signature not in caplog.text


def test_every_setting_is_documented() -> None:
    example = (REPO / ".env.example").read_text(encoding="utf-8")
    security = (REPO / "docs" / "security-config.md").read_text(encoding="utf-8")
    for name in REQUIRED:
        assert f"\n{name}=" in example, f"{name} missing from .env.example"
        assert f"`{name}`" in security, f"{name} missing from docs/security-config.md"


@pytest.mark.parametrize(
    ("project", "scope", "ok"),
    [
        ("redline-dashboard", "shayan-bhowmiks-projects", True),
        ("", "", True),  # previews off
        ("redline-dashboard", "", False),  # only one set
        ("Redline", "shayan-bhowmiks-projects", False),  # Vercel slugs are lowercase
        ("redline-dashboard", ".*", False),
    ],
)
def test_preview_settings(
    valid_settings: dict[str, str], project: str, scope: str, ok: bool
) -> None:
    env = {
        **valid_settings,
        "DATABASE_URL": "sqlite:///x.db",
        "CORS_PREVIEW_VERCEL_PROJECT": project,
        "CORS_PREVIEW_VERCEL_SCOPE": scope,
    }
    assert (problems(env) == []) is ok
