# ADR-004: Dashboard sign-in and API tokens

- **Status:** Accepted
- **Date:** 2026-12-15

## Context

The dashboard is a static export on Vercel; the API runs on Render, on a different site. Users sign in with GitHub (FR-24). The PRD rules out cross-site cookies and asks for a short-lived signed token that the dashboard keeps in memory. P4-04 has to know which installations each user may see, so tenant isolation (FR-25) can be enforced.

GitHub's docs (read 2026-12-15) say: "In general, GitHub Apps are preferred over OAuth apps". A GitHub App can run the same web flow, with state and PKCE (S256), and the endpoint that lists a user's installations of the app is built for GitHub App user tokens. GitHub's authorization code expires after 10 minutes.

## Decision

1. **Sign in through the existing GitHub App, not a separate OAuth app.** This deviates from the ticket's wording; the owner decided it on 2026-12-15. The app's client ID is reused, plus a client secret and a callback URL in the app's settings (the settings page labels it "Redirect URI", under "Identifying and authorizing users"). No OAuth scopes are requested.
2. **Web flow with state and PKCE.**
   - `GET /auth/github/login` creates a random `state` (32 bytes) and a PKCE verifier (48 bytes). It stores both in a cookie on the API: HttpOnly, SameSite=Lax, path `/auth/github`, 10 minutes, Secure on HTTPS. Then it redirects to GitHub with an S256 challenge and `allow_signup=false`.
   - The callback compares `state` with the cookie in constant time. A mismatch is rejected with 400 before GitHub is called.
   - The callback exchanges the code with the client secret and the verifier, reads `GET /user`, and stores the user. The GitHub user token is used once and not stored. P4-04 decides whether installations are synced at sign-in.
3. **The handoff is a one-time code, never the token in a URL.**
   - The callback redirects to `DASHBOARD_URL/auth/callback?code=…`. The code is 32 random bytes, works once, and lasts 60 seconds. Only its SHA-256 is stored, in `login_codes`.
   - The dashboard posts the code to `POST /auth/token`. The row is deleted on first use, even when the code has expired.
4. **The session is a 1-hour HS256 JWT signed with `AUTH_TOKEN_SECRET`** (at least 32 characters, or the API answers 500).
   - The claims are `sub` (user ID), `iss`, `aud`, `iat` and `exp`. All are required.
   - Verification pins the algorithm to HS256, so `alg: none` and algorithm swaps fail. A token for a user who no longer exists is rejected.
   - There is no refresh token: after an hour the user signs in again, which is one click while they are still signed in to GitHub.
5. **The dashboard keeps the token in memory only**: not in localStorage, sessionStorage or a cookie. It sends the token as `Authorization: Bearer`. Signing out means dropping the token.

## Why not the alternatives

- **A session cookie.** The API and dashboard are on different sites. A cookie would need `SameSite=None`, which browsers increasingly block as third-party, and it would bring CSRF exposure. The PRD forbids it.
- **The token in the redirect URL (query or fragment).** It would sit in browser history, and a query string can also reach server logs. The one-time code is useless after one use or 60 seconds.
- **A separate OAuth app.** It cannot use the endpoint that lists a user's installations of the GitHub App, so P4-04 would have to guess access from repositories or org memberships.
- **Opaque server-side sessions.** Every request would need a database lookup, and the backend is a sleeping free instance. A signed token is checked without the database, apart from the user-exists check.

## Consequences and XSS mitigations

A token in memory can still be read by script running on the dashboard page. XSS is therefore the main risk, and these limit it:

- The token lives 1 hour and is never written to storage, so it does not survive a reload or reach other tabs.
- The dashboard will ship a strict Content Security Policy (P5 and P8): no inline scripts, `connect-src` limited to the API, no third-party scripts.
- React escapes output by default. Raw HTML rendering (`dangerouslySetInnerHTML`) is not used for data from GitHub, and finding messages are shown as text.
- The API accepts only the dashboard's origins (CORS allowlist, P4-08) and gives the token no power beyond the user's own installations (P4-04, P4-08).
- The OAuth flow cookie is HttpOnly and holds only the state and the verifier, never a session.

**Revocation:** a stolen token stays valid until it expires, at most 1 hour. Rotating `AUTH_TOKEN_SECRET` signs everyone out at once. Deleting a user makes their tokens fail.

**Reloads:** reloading the dashboard loses the token, and the user signs in again. This is accepted for a personal dashboard.

**Dashboard side (P5-03):** the token lives in a module variable (`apps/dashboard/src/lib/session.ts`) and is dropped 30 seconds before it expires. Pages under `/app` redirect to `/login` without it. The only thing kept in `sessionStorage` is the path to return to after sign-in, which is checked to be an `/app` path so it cannot send the user to another site. The callback page removes the one-time code from the address bar and sends it once.

**Ticket:** P4-03. The settings are in [security-config.md](../security-config.md).
