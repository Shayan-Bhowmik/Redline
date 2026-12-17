# Deploy runbook

Where Redline runs and how to deploy it. Secrets and database security are in [security-config.md](security-config.md).

## Backend on Render (P6-04)

Facts from Render's docs, read 2026-12-17 (render.com/docs/free, /pricing, /terms (modified 2026-07-10), /acceptable-use (modified 2025-08-22), /docs/docker, /web-services, /deploys, /monorepo-support, /health-checks, /environment-variables, /deploy-hooks, /build-pipeline):

- **Cost:** Hobby workspace, $0 per month, plus Free compute at $0. Overages are billed only with a payment method on file; without one, Render suspends free services or stops builds for the rest of the month instead. **Never add a payment method.** The docs do not say whether signup asks for a card: if it does, stop.
- **Free instance:** 0.1 CPU, 512 MB RAM, one instance. 750 free instance hours per workspace per month (a service awake all month uses about 744), 5 GB bandwidth per month, 500 build minutes per month.
- **Sleep:** after 15 minutes without inbound HTTP traffic; waking takes "about one minute" (Render) plus our startup. Outbound traffic (the review worker, database queries) does not keep it awake. Missed webhooks are handled in P6-08.
- **Ephemeral:** local files are lost on every restart, deploy and spin-down, and Render may restart a free service at any time. Redline keeps nothing on disk.
- **Not on free:** pre-deploy command (so migrations are run by the owner, see below), shell access, persistent disks, scaling, one-off jobs. Outbound SMTP ports are blocked (Redline sends no mail).
- **Suspension risk:** Render may suspend a free service that starts "an uncommonly high volume" of outbound traffic, naming access to an external database as an example. Redline's traffic is small (pooled connections, one worker thread).
- **Terms:** "own use only"; the free tier is for hobby projects, "not for production applications"; reselling and unauthorized commercial use are banned; users must be 16 or older. Render may suspend or terminate any account without notice. Keep-alive pinging is not addressed: Redline does not ping to stay awake (P6-09 pings once a day for the database only).
- **Region:** cannot be changed later. Must match the Supabase region: Oregon = `us-west-2`, Ohio = `us-east-2`, Virginia = `us-east-1`, Frankfurt = `eu-central-1`, Singapore = `ap-southeast-1`.

Service settings:

| Setting | Value | Why |
|---|---|---|
| Source | Public Git Repository `https://github.com/Shayan-Bhowmik/Redline`, branch `main` | Render gets no access to the GitHub account. Public-repo services deploy only manually or by deploy hook, which is what P7-04's approval gate needs anyway |
| Language | Docker | Builds `apps/backend/Dockerfile` (BuildKit) |
| Root Directory | `apps/backend` | Dockerfile path `./Dockerfile` and build context `.`, both relative to it |
| Instance type | Free | |
| Health check path | `/health` | No database, under 5 s; Render accepts 2xx/3xx within 5 s. A failing instance stops getting traffic after 15 s and is restarted after 60 s |
| Environment | `DATABASE_URL` only for now (the `redline_app` session-pooler URL with `?sslmode=require`, from P6-03) | GitHub settings arrive in P6-05 and P6-07; until then `/webhook` answers 500 (fails closed) and CORS allows no origin |

Render sets `PORT=10000`; the image listens on `$PORT`. Render also sets `WEB_CONCURRENCY` on services created after 2025-12-08, and uvicorn would start that many processes, so the image pins `--workers 1` (one process: the review worker is a thread inside it, and rate limits are kept in memory). Render passes environment variables to Docker builds as build arguments; the Dockerfile declares no `ARG`, so they never enter the image.

Migrations: there is no pre-deploy command on free, so the owner runs `alembic upgrade head` as `postgres` from their machine (P6-03 steps) before deploying code that needs a new migration. P7-04 may automate this.

Production URL: https://redline-api-b9tc.onrender.com (health: `/health`). Warm response: 0.23 s (2026-12-17). Measured cold start: 22.4 s to HTTP 200 after 20+ minutes idle (2026-12-17, one sample).
