"""Startup check of the server's settings (P6-05).

The service refuses to start while a setting is missing or malformed, instead of failing later
on the first webhook or sign-in. Messages name the setting, never its value. Every setting and
where it lives is listed in docs/security-config.md.
"""

import base64
import binascii
import os
import re
from collections.abc import Mapping

from cryptography.exceptions import UnsupportedAlgorithm
from cryptography.hazmat.primitives.serialization import load_pem_private_key

REQUIRED = (
    "DATABASE_URL",
    "GITHUB_APP_CLIENT_ID",
    "GITHUB_APP_SLUG",
    "GITHUB_APP_PRIVATE_KEY_BASE64",
    "GITHUB_WEBHOOK_SECRET",
    "GITHUB_APP_CLIENT_SECRET",
    "AUTH_TOKEN_SECRET",
    "API_PUBLIC_URL",
    "DASHBOARD_URL",
    "CORS_ALLOWED_ORIGINS",
)


def preview_origin_regex(*, branches: bool) -> str | None:
    """Vercel preview deployments of the dashboard, one project in one account (P6-06, P7-09):
    per-commit URLs `https://<project>-<9 letters/digits>-<scope>.vercel.app` and, with
    `branches`, branch URLs `<project>-git-<branch>-<scope>`. Another account whose scope ends in
    `-<scope>` could make a matching branch URL; the random 9-character part cannot be chosen.
    So branch URLs may call the API (bearer tokens only, no cookies across sites), but sign-in
    only returns to per-commit URLs. Unset (both CORS_PREVIEW_VERCEL_* empty) allows none."""
    project = os.environ.get("CORS_PREVIEW_VERCEL_PROJECT", "").strip()
    scope = os.environ.get("CORS_PREVIEW_VERCEL_SCOPE", "").strip()
    if not (project and scope):
        return None
    deployment = "(?:[a-z0-9]{9}|git-[a-z0-9-]+)" if branches else "[a-z0-9]{9}"
    return rf"https://{re.escape(project)}-{deployment}-{re.escape(scope)}\.vercel\.app"


DATABASE_SCHEMES = ("postgresql://", "postgres://", "postgresql+psycopg://", "sqlite:///")


def problems(env: Mapping[str, str] = os.environ) -> list[str]:
    def value(name: str) -> str:
        return env.get(name, "").strip()

    found = [f"{name} is not set" for name in REQUIRED if not value(name)]
    if value("DATABASE_URL") and not value("DATABASE_URL").startswith(DATABASE_SCHEMES):
        found.append("DATABASE_URL is not a postgresql:// or sqlite:/// URL")
    if value("GITHUB_APP_CLIENT_ID").isdigit():
        found.append("GITHUB_APP_CLIENT_ID is the numeric App ID; use the Client ID (Iv...)")
    if value("GITHUB_APP_PRIVATE_KEY_BASE64"):
        try:
            load_pem_private_key(base64.b64decode(value("GITHUB_APP_PRIVATE_KEY_BASE64")), None)
        except (binascii.Error, ValueError, TypeError, UnsupportedAlgorithm):
            found.append("GITHUB_APP_PRIVATE_KEY_BASE64 is not a base64-encoded PEM private key")
    if value("AUTH_TOKEN_SECRET") and len(value("AUTH_TOKEN_SECRET")) < 32:
        found.append("AUTH_TOKEN_SECRET is shorter than 32 characters")
    for name in ("API_PUBLIC_URL", "DASHBOARD_URL"):
        if value(name) and not value(name).startswith(("https://", "http://")):
            found.append(f"{name} is not an http(s) URL")
    preview = [value(n) for n in ("CORS_PREVIEW_VERCEL_PROJECT", "CORS_PREVIEW_VERCEL_SCOPE")]
    if any(preview) and not all(
        re.fullmatch(r"[a-z0-9](?:[a-z0-9-]*[a-z0-9])?", v) for v in preview
    ):
        found.append(
            "CORS_PREVIEW_VERCEL_PROJECT and CORS_PREVIEW_VERCEL_SCOPE must both be set,"
            " lowercase letters, digits and hyphens"
        )
    days = value("REVIEW_RETENTION_DAYS")  # optional, default 90
    if days and not (days.isdigit() and int(days) >= 1):
        found.append("REVIEW_RETENTION_DAYS is not a whole number of at least 1")
    return found


def check() -> None:
    """Raise with every problem at once, so one restart fixes them all."""
    found = problems()
    if found:
        raise RuntimeError("refusing to start, fix these settings: " + "; ".join(found))
