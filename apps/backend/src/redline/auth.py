"""Dashboard sign-in with GitHub (FR-24, ADR-004).

The GitHub App's own user authorization (web flow with state and PKCE) identifies the user. The
API then hands the dashboard a single-use code through a redirect, and the dashboard swaps it
for a short-lived signed token that it keeps in memory. No cookie is used for the session.
"""

import base64
import hashlib
import hmac
import logging
import math
import os
import re
import secrets
import threading
import time
from collections import deque
from datetime import UTC, datetime, timedelta
from typing import Annotated, Any
from urllib.parse import urlencode

import httpx
import jwt
from fastapi import APIRouter, Depends, Header, HTTPException, Request
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.orm import Session, sessionmaker

from redline.access import Access, fetch_access, sync_access
from redline.db import session_factory, session_scope
from redline.github_app import make_http
from redline.models import LoginCode, User
from redline.settings import preview_origin_regex

logger = logging.getLogger("redline.auth")
router = APIRouter()

AUTHORIZE_URL = "https://github.com/login/oauth/authorize"
EXCHANGE_URL = "https://github.com/login/oauth/access_token"
COOKIE = "redline_oauth"  # state and PKCE verifier, only between login and callback
RETURN_COOKIE = "redline_return"  # a per-commit preview to return to (P7-09)
FLOW_SECONDS = 600  # GitHub's code expires after 10 minutes
CODE_LIFETIME = timedelta(seconds=60)
TOKEN_LIFETIME = timedelta(hours=1)
ISSUER, AUDIENCE = "redline-api", "redline-dashboard"

SessionFactory = Annotated[sessionmaker[Session], Depends(session_factory)]


def _now() -> datetime:
    return datetime.now(UTC)


def _setting(name: str) -> str:
    value = os.environ.get(name, "")
    if not value:
        logger.error("sign-in is not configured: %s is not set", name)
        raise HTTPException(500, "sign-in is not configured")  # fail closed
    return value


def _signing_key() -> str:
    key = _setting("AUTH_TOKEN_SECRET")
    if len(key) < 32:
        logger.error("AUTH_TOKEN_SECRET is shorter than 32 characters")
        raise HTTPException(500, "sign-in is not configured")
    return key


def _callback_url() -> str:
    return _setting("API_PUBLIC_URL").rstrip("/") + "/auth/github/callback"


def _preview(origin: str | None) -> str | None:
    """`origin` if it is a per-commit preview of the dashboard, else None (production)."""
    pattern = preview_origin_regex(branches=False)
    return origin if origin and pattern and re.fullmatch(pattern, origin) else None


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


@router.get("/auth/github/login")
def login(return_to: str | None = None) -> RedirectResponse:
    """Send the browser to GitHub, remembering state and the PKCE verifier in a cookie."""
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest())
    query = {
        "client_id": _setting("GITHUB_APP_CLIENT_ID"),
        "redirect_uri": _callback_url(),
        "state": state,
        "code_challenge": challenge.decode().rstrip("="),
        "code_challenge_method": "S256",
        "allow_signup": "false",
    }
    response = RedirectResponse(f"{AUTHORIZE_URL}?{urlencode(query)}", status_code=302)
    # A first-party cookie on the API, sent back only by GitHub's top-level redirect (Lax);
    # it never carries the session.
    response.set_cookie(
        COOKIE,
        f"{state}.{verifier}",
        max_age=FLOW_SECONDS,
        path="/auth/github",
        httponly=True,
        secure=_callback_url().startswith("https://"),
        samesite="lax",
    )
    preview = _preview(return_to)
    if preview:
        response.set_cookie(
            RETURN_COOKIE,
            preview,
            max_age=FLOW_SECONDS,
            path="/auth/github",
            httponly=True,
            secure=_callback_url().startswith("https://"),
            samesite="lax",
        )
    else:  # a stale one from an earlier preview sign-in must not redirect this one
        response.delete_cookie(RETURN_COOKIE, path="/auth/github")
    return response


@router.get("/auth/github/callback")
def callback(request: Request, factory: SessionFactory) -> RedirectResponse:
    """Check state, swap GitHub's code for the user, and send the dashboard a one-time code."""
    state, _, verifier = request.cookies.get(COOKIE, "").partition(".")
    given = request.query_params.get("state", "")
    code = request.query_params.get("code", "")
    if not state or not verifier or not hmac.compare_digest(state.encode(), given.encode()):
        logger.warning("sign-in rejected: missing or wrong state")
        raise HTTPException(400, "invalid sign-in state; start again")
    if not code:
        raise HTTPException(400, "GitHub did not complete the sign-in")
    profile, access = _github_user(code, verifier)
    now = _now()
    login_code = secrets.token_urlsafe(32)
    with session_scope(factory) as session:
        user = session.scalars(select(User).where(User.github_id == profile["id"])).one_or_none()
        if user is None:
            user = User(github_id=profile["id"], created_at=now)
            session.add(user)
        user.login, user.avatar_url = profile["login"], profile.get("avatar_url")
        session.flush()
        sync_access(session, user.id, access, now)
        session.execute(delete(LoginCode).where(LoginCode.expires_at < now))  # unused leftovers
        session.add(
            LoginCode(code_hash=_hash(login_code), user_id=user.id, expires_at=now + CODE_LIFETIME)
        )
    logger.info("sign-in completed user=%s", profile["login"])
    # Checked again: the cookie came back from the browser.
    dashboard = _preview(request.cookies.get(RETURN_COOKIE)) or _setting("DASHBOARD_URL")
    target = dashboard.rstrip("/") + "/auth/callback?" + urlencode({"code": login_code})
    response = RedirectResponse(target, status_code=302)
    response.delete_cookie(COOKIE, path="/auth/github")
    response.delete_cookie(RETURN_COOKIE, path="/auth/github")
    return response


def _github_user(code: str, verifier: str) -> tuple[dict[str, Any], Access]:
    """GitHub's user for an authorization code, with the installations and repositories they
    can access. The user token is used for these reads only and never kept."""
    try:
        exchanged = httpx.post(
            EXCHANGE_URL,
            data={
                "client_id": _setting("GITHUB_APP_CLIENT_ID"),
                "client_secret": _setting("GITHUB_APP_CLIENT_SECRET"),
                "code": code,
                "redirect_uri": _callback_url(),
                "code_verifier": verifier,
            },
            headers={"Accept": "application/json"},
            timeout=10,
        )
        exchanged.raise_for_status()
        user_token = exchanged.json().get("access_token")
        if not user_token:
            # GitHub answers 200 with an error field, for example bad_verification_code.
            logger.warning("sign-in rejected by GitHub: %s", exchanged.json().get("error"))
            raise HTTPException(400, "GitHub rejected the sign-in; start again")
        with make_http() as http:
            response = http.get("/user", headers={"Authorization": f"Bearer {user_token}"})
            response.raise_for_status()
            profile: dict[str, Any] = response.json()
            access = fetch_access(http, user_token)
    except httpx.HTTPError as exc:
        logger.warning("sign-in failed talking to GitHub: %s", type(exc).__name__)
        raise HTTPException(502, "could not reach GitHub; try again") from exc
    return profile, access


class CodeIn(BaseModel):
    code: str


class TokenOut(BaseModel):
    token: str
    token_type: str = "Bearer"  # noqa: S105 - the OAuth token type name, not a secret
    expires_in: int


@router.post("/auth/token")
def token(body: CodeIn, factory: SessionFactory) -> TokenOut:
    """Swap the one-time code for a signed token. The code works once, for 60 seconds."""
    now = _now()
    with session_scope(factory) as session:
        found = session.get(LoginCode, _hash(body.code))
        if found is None:
            raise HTTPException(400, "invalid or used sign-in code")
        session.delete(found)  # single use, even when it turns out expired
        expires = found.expires_at.replace(tzinfo=found.expires_at.tzinfo or UTC)
        if expires < now:
            raise HTTPException(400, "sign-in code expired; sign in again")
        user_id = found.user_id
    claims = {
        "sub": str(user_id),
        "iss": ISSUER,
        "aud": AUDIENCE,
        "iat": now,
        "exp": now + TOKEN_LIFETIME,
    }
    signed = jwt.encode(claims, _signing_key(), algorithm="HS256")
    return TokenOut(token=signed, expires_in=int(TOKEN_LIFETIME.total_seconds()))


def current_user(
    factory: SessionFactory, authorization: Annotated[str | None, Header()] = None
) -> User:
    """The signed-in user, from `Authorization: Bearer <token>`; 401 for anything else."""
    scheme, _, value = (authorization or "").partition(" ")
    if scheme.lower() != "bearer" or not value:
        raise HTTPException(401, "sign in required", headers={"WWW-Authenticate": "Bearer"})
    try:
        claims = jwt.decode(
            value,
            _signing_key(),
            algorithms=["HS256"],  # pinned: never trust the token's own alg header
            audience=AUDIENCE,
            issuer=ISSUER,
            options={"require": ["sub", "exp", "iat", "iss", "aud"]},
        )
    except jwt.InvalidTokenError as exc:
        raise HTTPException(
            401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"}
        ) from exc
    with session_scope(factory) as session:
        user = session.get(User, int(claims["sub"]))
    if user is None:  # deleted since the token was issued
        raise HTTPException(401, "invalid or expired token", headers={"WWW-Authenticate": "Bearer"})
    wait = _limiter.wait(user.id, time.monotonic())
    if wait:
        logger.warning("rate limited user=%s", user.login)
        raise HTTPException(429, "too many requests", headers={"Retry-After": str(wait)})
    return user


class RateLimiter:
    """At most `limit` requests per user in any `window` seconds (a sliding window).

    shortcut: kept in this process's memory, right for the one Render instance; move it to the
    database or Redis if the API ever runs on more than one instance.
    """

    def __init__(self, limit: int, window: float) -> None:
        self.limit, self.window = limit, window
        self._seen: dict[int, deque[float]] = {}
        self._lock = threading.Lock()  # sync dependencies run in a thread pool

    def wait(self, key: int, now: float) -> int:
        """0 if the request may go ahead (and counts it), else whole seconds to wait."""
        with self._lock:
            seen = self._seen.setdefault(key, deque())
            while seen and seen[0] <= now - self.window:
                seen.popleft()
            if len(seen) >= self.limit:
                return max(1, math.ceil(seen[0] + self.window - now))
            seen.append(now)
            return 0


RATE_LIMIT = 120  # requests per user per minute; a dashboard page makes a handful
_limiter = RateLimiter(RATE_LIMIT, 60)


class Me(BaseModel):
    id: int
    login: str
    avatar_url: str | None


@router.get("/me")
def me(user: Annotated[User, Depends(current_user)]) -> Me:
    return Me(id=user.id, login=user.login, avatar_url=user.avatar_url)
