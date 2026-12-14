# Receiving GitHub webhooks locally

During development, GitHub sends pull request events for the **Redline Gate Dev** app to a smee.io channel, and the smee client forwards them to the backend on your machine.

```
GitHub --HTTPS--> smee.io channel --SSE--> smee client (your PC) --HTTP--> 127.0.0.1:8000/webhook
```

## Why smee.io

| | smee.io | Cloudflare Quick Tunnel |
|---|---|---|
| Account | None | None |
| Install | Nothing global; `npx` runs a pinned `smee-client` (needs Node 20.18+ or 22+) | The `cloudflared` binary |
| URL | Stable per channel, so the app's webhook URL is set once | New random hostname on every run, so the app's webhook URL must be edited each session |
| Exposure | Only forwards to the one target URL; your server is not reachable from the internet | Your whole local server is reachable by anyone with the URL |
| Used by GitHub docs | Yes, in GitHub's "Building a GitHub App that responds to webhook events" tutorial | Not mentioned there |

Sources, read 2026-12-14: smee.io home page, `probot/smee-client` README, npm `smee-client` 5.0.0 (ISC license), Cloudflare's Quick Tunnels page ("for testing and development", 200 in-flight requests, hostname changes each time), GitHub's tutorial above ("You should not use Smee.io to forward your webhooks in production").

## Run it

Two terminals, both from the repository root.

1. Backend (first time, and after pulling new migrations, apply them: `uv run --directory apps/backend --env-file ../../.env alembic upgrade head`):

   ```bash
   uv run --directory apps/backend --env-file ../../.env uvicorn redline.main:app --host 127.0.0.1 --port 8000
   ```

   `--env-file` loads `GITHUB_WEBHOOK_SECRET` from the root `.env` (the path is relative to `apps/backend`). Without it every delivery gets 500.

2. Forwarder (replace the channel URL with yours):

   ```bash
   npx --yes smee-client@5.0.0 -u https://smee.io/<your-channel> -t http://127.0.0.1:8000/webhook
   ```

The backend logs one line per delivery:

- `webhook accepted for review delivery=<uuid> event=pull_request` (202): a pull request was opened, pushed to (`synchronize`) or reopened, is not a draft, and was not caused by Redline's own bot. A `review` job is stored with the delivery; the webhook returns without doing the work.
- `review fetched N files ...` then `job <id> review done` (`redline.worker`): the background worker picked the job up, usually within 2 seconds. A failure logs `job <id> review failed attempt N, retry at ...`; after 5 attempts `... dead after 5 attempts`.
- `webhook ignored delivery=<uuid> reason=...` (200): any other event or action, a draft, or the app's own activity.
- `webhook duplicate ignored ...` (200): a redelivery of an ID already stored.
- `webhook rejected: ...` (401 bad signature, 400 missing ID or non-JSON body).

## Security trade-offs

- **The channel URL is the only protection on the smee side.** smee.io has no account and its home page states no terms, limits or retention. Treat the channel URL like a password: anyone who has it can watch events as they pass through the channel and can post fake events into it. Do not paste it in issues or docs.
- **Fake events are rejected by signature verification (P1-03).** smee forwards GitHub's headers, including `X-Hub-Signature-256`, so the backend verifies every request with the webhook secret and answers 401 to anything that did not come from GitHub.
- **Payloads pass through a third party.** Webhook payloads contain repository, pull request and installation metadata, not code contents or secrets. The development app is installed only on the public `redline-sandbox` repository, so nothing private passes through smee.
- **Development only.** GitHub's docs say not to use smee.io in production. Production webhooks go straight to the Render URL (P6-07).
- **The server stays local.** uvicorn binds to `127.0.0.1`, so nothing on your network or the internet can reach it directly; only the smee client on the same machine talks to it.
- **Supply chain.** `smee-client` is pinned to 5.0.0 and fetched from npm by `npx`. It is maintained by the Probot organization.
- **If the channel URL leaks:** create a new channel at https://smee.io/new, update the app's webhook URL, and stop using the old one. Rotate the webhook secret if you suspect it leaked too.
