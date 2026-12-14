import base64
import logging
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta

import httpx
import jwt
import pytest
import respx
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from redline.github_app import API_URL, GitHubApp, make_http

NOW = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
CLIENT_ID = "Iv23liTESTCLIENTID"
TOKEN_URL = f"{API_URL}/app/installations/42/access_tokens"


class FakeClock:
    def __init__(self) -> None:
        self.now = NOW

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture(scope="module")
def key_pair() -> tuple[str, rsa.RSAPublicKey]:
    """A throwaway RSA key generated per test run; no real key is ever used in tests."""
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.TraditionalOpenSSL,
        serialization.NoEncryption(),
    ).decode()
    return pem, key.public_key()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def app(key_pair: tuple[str, rsa.RSAPublicKey], clock: FakeClock) -> Iterator[GitHubApp]:
    with make_http() as http:
        yield GitHubApp(CLIENT_ID, key_pair[0], http, clock=clock)


def token_response(token: str, expires_at: datetime) -> httpx.Response:
    return httpx.Response(201, json={"token": token, "expires_at": expires_at.isoformat()})


def test_jwt_has_github_claims_and_rs256(
    app: GitHubApp, key_pair: tuple[str, rsa.RSAPublicKey]
) -> None:
    token = app.app_jwt()
    assert jwt.get_unverified_header(token)["alg"] == "RS256"
    claims = jwt.decode(token, key_pair[1], algorithms=["RS256"], options={"verify_exp": False})
    now = int(NOW.timestamp())
    assert claims == {"iat": now - 60, "exp": now + 540, "iss": CLIENT_ID}
    assert claims["exp"] - now <= 600  # GitHub rejects JWTs over 10 minutes ahead


@respx.mock
def test_token_requested_with_jwt_and_cached(app: GitHubApp) -> None:
    route = respx.post(TOKEN_URL).mock(
        return_value=token_response("ghs_one", NOW + timedelta(hours=1))
    )
    assert app.installation_token(42) == "ghs_one"
    assert app.installation_token(42) == "ghs_one"
    assert route.call_count == 1
    auth = route.calls[0].request.headers["Authorization"]
    assert auth.startswith("Bearer ") and auth != "Bearer ghs_one"
    assert route.calls[0].request.headers["X-GitHub-Api-Version"] == "2026-03-10"


@respx.mock
@pytest.mark.parametrize(
    ("advance", "refreshed"),
    [
        (timedelta(minutes=54, seconds=59), False),  # 5m01s left: still cached
        (timedelta(minutes=55), True),  # exactly the 5-minute margin: refresh
        (timedelta(hours=2), True),  # long expired: refresh
    ],
)
def test_token_refreshed_shortly_before_expiry(
    app: GitHubApp, clock: FakeClock, advance: timedelta, refreshed: bool
) -> None:
    route = respx.post(TOKEN_URL).mock(
        side_effect=[
            token_response("ghs_one", NOW + timedelta(hours=1)),
            token_response("ghs_two", NOW + advance + timedelta(hours=1)),
        ]
    )
    app.installation_token(42)
    clock.now = NOW + advance
    assert app.installation_token(42) == ("ghs_two" if refreshed else "ghs_one")
    assert route.call_count == (2 if refreshed else 1)


@respx.mock
def test_tokens_cached_per_installation(app: GitHubApp) -> None:
    expiry = NOW + timedelta(hours=1)
    respx.post(TOKEN_URL).mock(return_value=token_response("ghs_42", expiry))
    respx.post(f"{API_URL}/app/installations/7/access_tokens").mock(
        return_value=token_response("ghs_7", expiry)
    )
    assert app.installation_token(42) == "ghs_42"
    assert app.installation_token(7) == "ghs_7"


@respx.mock
def test_github_error_raises_and_caches_nothing(app: GitHubApp) -> None:
    route = respx.post(TOKEN_URL).mock(
        side_effect=[
            httpx.Response(401, json={"message": "Bad credentials"}),
            token_response("ghs_ok", NOW + timedelta(hours=1)),
        ]
    )
    with pytest.raises(httpx.HTTPStatusError):
        app.installation_token(42)
    assert app.installation_token(42) == "ghs_ok"
    assert route.call_count == 2


@respx.mock
def test_tokens_never_logged(app: GitHubApp, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    respx.post(TOKEN_URL).mock(return_value=token_response("ghs_secret", NOW + timedelta(hours=1)))
    respx.get(f"{API_URL}/installation/repositories").mock(
        return_value=httpx.Response(200, json={"total_count": 0, "repositories": []})
    )
    token = app.installation_token(42)
    app.get_all("/installation/repositories", token, key="repositories")
    assert "ghs_secret" not in caplog.text
    assert app.app_jwt() not in caplog.text


@respx.mock
def test_get_all_follows_link_header(app: GitHubApp) -> None:
    page2 = f"{API_URL}/installation/repositories?per_page=100&page=2"
    route = respx.get(f"{API_URL}/installation/repositories").mock(
        side_effect=[
            httpx.Response(
                200,
                json={"repositories": [{"full_name": "a/one"}]},
                headers={"Link": f'<{page2}>; rel="next"'},
            ),
            httpx.Response(200, json={"repositories": [{"full_name": "a/two"}]}),
        ]
    )
    repos = app.get_all("/installation/repositories", "ghs_x", key="repositories")
    assert [r["full_name"] for r in repos] == ["a/one", "a/two"]
    assert route.calls[0].request.url.params["per_page"] == "100"
    assert route.calls[1].request.url.params["page"] == "2"


def test_from_env_requires_settings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GITHUB_APP_CLIENT_ID", raising=False)
    monkeypatch.delenv("GITHUB_APP_PRIVATE_KEY_BASE64", raising=False)
    with make_http() as http, pytest.raises(RuntimeError, match="must be set"):
        GitHubApp.from_env(http)


def test_from_env_decodes_base64_key(
    monkeypatch: pytest.MonkeyPatch, key_pair: tuple[str, rsa.RSAPublicKey]
) -> None:
    monkeypatch.setenv("GITHUB_APP_CLIENT_ID", CLIENT_ID)
    monkeypatch.setenv(
        "GITHUB_APP_PRIVATE_KEY_BASE64", base64.b64encode(key_pair[0].encode()).decode()
    )
    with make_http() as http:
        token = GitHubApp.from_env(http).app_jwt()
    assert jwt.decode(token, key_pair[1], algorithms=["RS256"], options={"verify_exp": False})
