import base64
import os
import threading
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import httpx
import jwt

API_URL = "https://api.github.com"
API_HEADERS = {"Accept": "application/vnd.github+json", "X-GitHub-Api-Version": "2026-03-10"}
# Installation tokens live 1 hour; refresh this long before expiry so a request never
# starts with a token that dies mid-review.
REFRESH_MARGIN = timedelta(minutes=5)

Clock = Callable[[], datetime]


def _utcnow() -> datetime:
    return datetime.now(UTC)


class GraphQLError(RuntimeError):
    """GitHub's GraphQL API answered with errors."""


class GitHubApp:
    """Authenticates as the GitHub App. Tokens are held in memory only and never logged."""

    def __init__(
        self, client_id: str, private_key: str, http: httpx.Client, clock: Clock = _utcnow
    ) -> None:
        self._client_id = client_id
        self._private_key = private_key
        self._http = http
        self._clock = clock
        self._tokens: dict[int, tuple[str, datetime]] = {}
        self._lock = threading.Lock()

    @classmethod
    def from_env(cls, http: httpx.Client) -> "GitHubApp":
        client_id = os.environ.get("GITHUB_APP_CLIENT_ID", "")
        key_b64 = os.environ.get("GITHUB_APP_PRIVATE_KEY_BASE64", "")
        if not client_id or not key_b64:
            raise RuntimeError("GITHUB_APP_CLIENT_ID and GITHUB_APP_PRIVATE_KEY_BASE64 must be set")
        return cls(client_id, base64.b64decode(key_b64).decode(), http)

    def app_jwt(self) -> str:
        """A JWT proving we are the app; GitHub accepts it for at most 10 minutes."""
        issued = int(self._clock().timestamp()) - 60  # GitHub's advice against clock drift
        claims = {"iat": issued, "exp": issued + 600, "iss": self._client_id}
        return jwt.encode(claims, self._private_key, algorithm="RS256")

    def installation_token(self, installation_id: int) -> str:
        """A token for one installation, reused until REFRESH_MARGIN before it expires."""
        with self._lock:
            cached = self._tokens.get(installation_id)
            if cached and cached[1] - REFRESH_MARGIN > self._clock():
                return cached[0]
            response = self._http.post(
                f"/app/installations/{installation_id}/access_tokens",
                headers={"Authorization": f"Bearer {self.app_jwt()}"},
            )
            response.raise_for_status()
            data = response.json()
            token: str = data["token"]
            self._tokens[installation_id] = (token, datetime.fromisoformat(data["expires_at"]))
            return token

    def get(self, path: str, bearer: str, params: dict[str, str] | None = None) -> Any:
        """GET one JSON resource."""
        response = self._http.get(
            path, params=params, headers={"Authorization": f"Bearer {bearer}"}
        )
        response.raise_for_status()
        return response.json()

    def post(self, path: str, bearer: str, body: dict[str, Any]) -> Any:
        """POST a JSON body; an error status raises httpx.HTTPStatusError."""
        response = self._http.post(path, json=body, headers={"Authorization": f"Bearer {bearer}"})
        response.raise_for_status()
        return response.json()

    def graphql(self, query: str, variables: dict[str, Any], bearer: str) -> Any:
        """Run one GraphQL query or mutation and return its `data`; any error raises."""
        body = self.post("/graphql", bearer, {"query": query, "variables": variables})
        if body.get("errors"):  # GraphQL can report errors with a success status
            raise GraphQLError(str(body["errors"])[:300])
        return body["data"]

    def get_all(self, path: str, bearer: str, key: str | None = None) -> list[Any]:
        return get_all(self._http, path, bearer, key)


def get_all(http: httpx.Client, path: str, bearer: str, key: str | None = None) -> list[Any]:
    """GET every page of a list endpoint. `key` picks the list out of wrapped responses. Also
    used with a signed-in user's token, which is not the app's."""
    items: list[Any] = []
    url: str | None = path
    params: dict[str, int] | None = {"per_page": 100}
    while url:
        response = http.get(url, params=params, headers={"Authorization": f"Bearer {bearer}"})
        response.raise_for_status()
        body = response.json()
        items.extend(body[key] if key else body)
        url = response.links.get("next", {}).get("url")
        params = None  # the "next" URL already carries the query string
    return items


def make_http() -> httpx.Client:
    return httpx.Client(base_url=API_URL, headers=API_HEADERS, timeout=10)
