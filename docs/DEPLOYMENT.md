# Deployment

## What it needs

| Part | Requirement |
|---|---|
| API | A container host with at least 2 GB of memory. The models take about 1.2 GB once loaded, so 512 MB plans do not work. |
| Database | PostgreSQL 15 or later with the `vector` extension. The first migration creates the extension. |
| Redis | Optional. Needed for a separate worker (`JOB_BACKEND=rq`), and for rate limits shared between API processes. |
| Frontend | Any static host that can proxy `/api` to the API |

The frontend and the API must share an origin from the browser's point of view. The refresh token
is a `SameSite=Strict` cookie, so the static host forwards `/api/*` instead of the browser calling
another domain. The files here do that for Vercel, nginx and the Vite development server.

## Docker Compose, on one machine

```bash
cp .env.example .env
```

Set `JWT_SECRET` in `.env`, and `POSTGRES_PASSWORD` if the machine is not only yours. Then:

```bash
docker compose up --build --wait
```

Open http://localhost:8080. Check the whole path from sign-up to a cited answer with:

```bash
python3 scripts/smoke.py http://localhost:8080
```

For a public server, put a TLS proxy in front of port 8080 and set `ENVIRONMENT=production`, which
makes cookies `Secure` and refuses to start without a strong secret. nginx passes on the address of
whatever connects to it, so behind another proxy, all visitors share one sign-in limit per address. Raise
`AUTH_RATE_LIMIT` to suit, or set the header from your proxy in `frontend/nginx.conf.template`.

## Render and Vercel

1. **API and database.** In Render, choose New, then Blueprint, and select this repository.
   `render.yaml` creates the API and a Postgres database. The first build takes several minutes
   because the models are stored in the image. Migrations run on start.
2. Wait for `https://<your-api>.onrender.com/api/v1/health/ready` to return `"status":"ok"`.
3. **Frontend.** In `frontend/vercel.json`, replace `YOUR-API-HOST` with the API's host name and
   commit the change.
4. In Vercel, import the repository and set the root directory to `frontend`. The framework is
   detected from `vercel.json`. No environment variables are needed.
5. Check the result:

```bash
python3 scripts/smoke.py https://<your-app>.vercel.app
```

Set `TRUST_PROXY=true` only if every request reaches the API through a proxy that sets
`X-Forwarded-For` itself. Without it, sign-in attempts are limited per proxy address and per account.

### Other hosts

The image in `backend/Dockerfile` runs anywhere that provides `PORT`, `DATABASE_URL` and
`JWT_SECRET`. For Railway, Fly.io or Cloud Run, point the service at that Dockerfile with the
repository root as the build context. Neon and Supabase both offer Postgres with pgvector.
`postgres://` addresses are accepted.

## A separate worker

With `JOB_BACKEND=thread`, documents are processed inside the API process. To keep ingestion from
slowing requests, set `JOB_BACKEND=rq` and `REDIS_URL` on the API, and run a second container from
the same image with:

```bash
python -m app.worker
```

## Answer writers

| `LLM_PROVIDER` | Needs | Notes |
|---|---|---|
| `extractive` | nothing | Quotes your sources. The default. |
| `local` | `LOCAL_LLM_MODEL`, about 4 GB more memory for a 1.5B model, and `HF_HUB_OFFLINE=0` for the first download | Seconds per answer on a CPU |
| `anthropic` | `ANTHROPIC_API_KEY`, `ANTHROPIC_MODEL` | [Available models](https://platform.claude.com/docs/en/about-claude/models) |
| `openai` | `OPENAI_API_KEY`, `OPENAI_MODEL`, and `OPENAI_BASE_URL` for anything other than OpenAI | Works with Ollama, vLLM and others |

Users can choose among the configured writers in Settings. External writers receive the question
and the passages found for it, and nothing else.

## Migrations

The container applies them on start. To run them by hand, from `backend/`:

```bash
alembic upgrade head
```

To create one after changing `app/db/models.py`:

```bash
alembic revision --autogenerate -m "describe the change"
```

## Operating it

* `/api/v1/health` shows the process is up. `/api/v1/health/ready` also checks the database and Redis.
* Logs are one JSON object per line in production, each with a `request_id` that is also returned in
  the `X-Request-ID` header. Document text and questions are not logged.
* All state is in Postgres, uploaded files included, so a database backup is a full backup.
* Rotating `JWT_SECRET` signs everyone out of their current access token. They get a new one from
  their refresh cookie.
