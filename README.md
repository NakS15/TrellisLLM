<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="./dashboard/public/brand/logo-dark.png">
    <source media="(prefers-color-scheme: light)" srcset="./dashboard/public/brand/logo-light.png">
    <img src="./dashboard/public/brand/logo-color.png" width="72" alt="TrellisLLM Logo" />
  </picture>
</p>

# TrellisLLM

An in-progress OpenAI-compatible gateway for free-tier providers. It includes local guardrails,
complexity routing and rate-limit/outage failover, Redis and pgvector caching, tenant-bound keys, telemetry,
evaluations, and a Next.js metrics dashboard.

**Production hardening is in progress.** Regex, entropy, and embedding guardrails are best-effort,
not a guarantee that sensitive data or injection attempts are detected. This deployment is intended
for non-sensitive data only. Free model availability, quotas, and pricing can change; simulated
savings are not actual billing. A production deployment still requires the operational checks below.

## Local setup

```bash
cp .env.example .env
# Add your own provider keys and unique tenant keys to .env; never commit them.
docker compose up -d --build
curl http://127.0.0.1:8000/healthz
```

Services bind to loopback. If the default host ports are occupied, set `API_PORT`, `POSTGRES_PORT`
and `REDIS_PORT` in `.env`, or prefix **every** Compose command with the same overrides:

```bash
API_PORT=18080 POSTGRES_PORT=15432 REDIS_PORT=16379 docker compose up -d --build
curl http://127.0.0.1:18080/healthz
```

The health endpoint reports `degraded` when no provider key is configured. The first semantic-cache
or embedding-guardrail request downloads the configured fastembed model; subsequent embedding runs
are local. PostgreSQL must have the `vector` extension enabled, including on hosted databases.

For the dashboard, from `dashboard/`:

```bash
npm ci
NEXT_PUBLIC_GATEWAY_URL=http://127.0.0.1:8000 npm run build
npm start
```

Open `http://localhost:3000` and add your tenant key under **Settings**. **Playground** is a chat
view that renders Markdown answers and labels each with its provider, model, cache status, latency,
and guardrail flags; **Metrics** shows the tenant summary with provider and cache breakdowns. The
console supports light, dark, and system themes. "Remember in this tab" keeps the key in
`sessionStorage` until the tab closes; it is off by default. If you changed the API port, change the build-time URL too. Set
`CORS_ALLOW_ORIGINS` to the dashboard origin. The dashboard keeps the entered key in page memory
only; use HTTPS for remote deployments and never expose provider keys in frontend configuration.

## Authentication and tenant isolation

Set `TENANT_API_KEYS` to a JSON object mapping tenant IDs to arrays of distinct API keys, for example
`{"team-a":["replace-with-a-random-key"]}`. Supply a key as `Authorization: Bearer <key>`. Its
tenant is inferred; a supplied `X-Tenant-ID` must match. Legacy `GATEWAY_API_KEYS` are restricted to
`DEFAULT_TENANT_ID`. With no keys, local development permits anyone to select any tenant. Production
configuration requires tenant keys. Use a TLS-terminating reverse proxy and appropriate operational
security before considering deployment.

## Managed production configuration

Deploy one API process behind an HTTPS ingress and set `ENVIRONMENT=production`. The app rejects
unsafe production configurations at startup:

- Set `TENANT_API_KEYS` through your platform's secret manager. Each key must be at least 32 bytes;
  generate it with a cryptographically secure random generator. Legacy `GATEWAY_API_KEYS` are disabled.
- Use a PostgreSQL connection URL with `sslmode=verify-full` and a trusted CA, and a Redis `rediss://`
  URL with certificate and hostname verification. The Docker image sets `PGSSLROOTCERT` to the system CA
  bundle, which public providers such as Neon use; override it for a private CA. Enable `pgvector` and grant the app permissions
  to create its tables and indexes. Validate your provider's pooler compatibility.
- Configure explicit HTTPS `CORS_ALLOW_ORIGINS` for the dashboard and HTTPS provider base URLs.
- Keep tenant rate limiting, telemetry, the embedding guardrail, and enforced guardrails enabled.
  Requests for audit mode are rejected in production unless
  `ALLOW_GUARDRAIL_AUDIT_IN_PRODUCTION=true` is explicitly set.

Configure ingress liveness to use `/healthz` and readiness to use `/readyz`. Readiness returns 503
until Postgres/pgvector, Redis, table creation, configured provider keys, telemetry, and the warmed
embedding model are ready, the evaluation worker is healthy, and retention cleanup has succeeded.
The model download requires network
access on startup. Readiness does not probe provider availability or verify provider credentials; telemetry permission
checks do not guarantee that an insert will succeed (for example, when storage is full).
Keep HTTP request logs free of authorization headers and request bodies.

On platforms that health-check continuously against a serverless database (for example Render
with Neon), use `/healthz` as the platform health check: `/readyz` queries PostgreSQL and would keep
the database from scaling to zero. Check `/readyz` manually after each deploy. The engine pre-pings
pooled connections so the first query after the database sleeps reconnects instead of failing.

### Public live demo

The console's **Try Live Demo** button uses `NEXT_PUBLIC_DEMO_GATEWAY_KEY`. Every `NEXT_PUBLIC_`
value is embedded in the public JavaScript, so treat the demo key as **public**:

1. Generate a separate key and add it to `TENANT_API_KEYS` under its own tenant, for example
   `{"team-a":["your-key"],"demo":["demo-key"]}`. Never reuse a real tenant's key.
2. Limit it on the API: `TENANT_RATE_LIMITS={"demo":5}` and `EVAL_DISABLED_TENANTS=demo`.
   Evaluation jobs make several model calls per sample, so they are disabled for the demo.
3. Set `NEXT_PUBLIC_DEMO_GATEWAY_KEY=demo-key` on the dashboard host and redeploy it.

Demo visitors share the demo tenant's cache and metrics, so one visitor can receive an answer
cached from another visitor's similar prompt. The demo key is kept in page memory only and never
saved. Anyone can still copy it and call the API directly, within the demo tenant's limit; there is
no shared upstream-provider cap, so keep the demo limit low and rotate the key if it is abused.
`NEXT_PUBLIC_REPO_URL` sets the console's GitHub link.

### Keeping a free-tier host awake

[keep-alive.yml](.github/workflows/keep-alive.yml) pings `/healthz` every 10 minutes so Render's
free tier does not sleep. Set the repository variable `GATEWAY_URL` (Settings → Secrets and
variables → Actions → Variables) to the API URL, then run the workflow once manually. GitHub may
delay scheduled runs, so the service can still occasionally sleep, and GitHub disables schedules in
public repositories after 60 days without repository activity. An always-on free instance uses
almost all of Render's monthly free instance hours.

The request body limit defaults to 1 MiB (`MAX_REQUEST_BODY_BYTES`, maximum 10 MiB) and applies
to chunked requests too. Configure ingress timeouts and limits as an additional defense. The tenant
limiter is shared by chat and eval requests. There is **no shared upstream-provider RPM cap**;
combined tenant traffic and evaluations may exceed a free-tier quota. Set tenant and judge limits
for your usage, monitor provider quotas, and disable paid billing where the provider allows it.

## Chat endpoint

`POST /v1/chat/completions` accepts `"model": "auto"` or a model ID configured in a tier.
The local heuristic selects a fast or reasoning model. An upstream HTTP 429, 502, 503, or 504, or a timeout
(`UPSTREAM_TIMEOUT_SECONDS`, 30 by default), causes one configured fallback attempt, including for
explicit models, so the slowest failed request takes about twice the timeout. Other upstream errors
are not retried. Credentials
for the selected provider must be present. Streaming is **buffered**: the full answer is scanned
before OpenAI-compatible SSE is emitted.

`X-Cache-Policy` accepts `bypass`, `exact`, or `semantic`. Exact keys include tenant, provider,
model, messages, and request parameters. Semantic matching also requires identical preceding context
and parameters, a final plain-text user message, and cosine similarity at or above the configured
threshold. Fallback responses are not cached under the original model. Cached responses can be
semantically similar rather than equivalent; use bypass where exactness matters.

`X-Guardrails-Mode` accepts `enforce` or `audit`. Enforce blocks detected injections; audit flags
them but still redacts detected PII and secrets. Both modes redact detected output secrets. Non-text
message parts are rejected because they cannot be screened. The selected output policy is secret
redaction only; there is no general content-policy classifier. Disabling the embedding injection
detector requires `ALLOW_UNGUARDED_REQUESTS=true` and is limited to development.

Response headers report cache status, selected provider/model, tier, latency, simulated savings, and
guardrail flags. Semantic cache hits also include `X-Cache-Similarity`, the cosine similarity of the
matched entry. Savings use the configured benchmark token prices, not provider billing.

## Evaluations and metrics

`POST /v1/evals/run` accepts inline `samples` or a JSONL filename inside `data/golden`. Each sample
has `id`, `question`, `contexts`, `ground_truth`, and optionally `answer`. Contexts are required for
faithfulness and context recall; ground truth is required for context recall. Missing answers are
generated. `example.jsonl` contains two non-sensitive examples. The endpoint returns **202** with
a queued `run_id` after persisting the sanitized samples. Poll `GET /v1/evals/runs/{run_id}` with
the same tenant credentials for queued, running, completed, or failed status and partial results.
Polling shares the tenant rate limit with chat and submissions.

Submitting a job starts the worker immediately. When idle, it checks the database only every
`EVAL_WORKER_IDLE_POLL_SECONDS` (an hour by default) and at startup, so a serverless database can
scale to zero. The worker checkpoints each completed sample and uses a database lease to resume
interrupted jobs.
A clean shutdown releases the lease; after an abrupt crash, recovery can take about a minute. Provider
calls are **at least once**: interruption can repeat an in-flight call. Retrying a submission creates
a separate job; there is no submission idempotency key. Large batches can take minutes. The judge
uses process-local RPM spacing and retry/backoff, **not a shared provider limit**. Run one API worker
when relying on the judge RPM setting. Judge scores are model estimates, not ground truth.
The worker requires PostgreSQL write access; setting `EVAL_WORKER_ENABLED=false` is for development
only and leaves submitted jobs queued.

`GET /v1/metrics/summary` returns metrics only for the authenticated tenant, including recent
evaluation regression information. When telemetry is enabled, chat traces are committed to PostgreSQL
before the response starts, including for errors and buffered streams. If persistence fails or times
out, the gateway returns 503 rather than the generated response. A provider call may already have
occurred, and a database commit or client connection failure can leave an ambiguous outcome; retries
may therefore duplicate traces or provider calls. Trace latency is measured before the telemetry
commit and response transmission. This is not a tamper-proof audit log.

In production, a daily cleanup deletes telemetry, completed evaluation jobs, and evaluation records
older than `DATA_RETENTION_DAYS` (30 by default). Queued and running jobs are retained until they
finish; local mode does not delete records automatically. Expired
semantic-cache rows still need a separate cleanup policy. Configure database backups and monitoring.
Validate real providers, quotas, failover, restores, and your hosted services before launch.

## Validation and benchmark

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/python -m pytest -W error
.venv/bin/python -m ruff check app tests scripts
.venv/bin/python -m mypy
TRELLIS_API_KEY=your-client-key .venv/bin/python scripts/benchmark.py --cache exact
.venv/bin/python scripts/smoke_test.py --url http://127.0.0.1:8000
```

The smoke test prompts for the tenant key without echoing it and checks authentication, all
three providers, both caches, guardrails, buffered streaming, an evaluation job, and metrics.

The benchmark sends a non-sensitive example prompt to the configured provider and may consume free
quota. Set `TRELLIS_TENANT_ID` if needed. Offline tests mock upstream LLM requests; live provider
availability and billing require separate verification with your own credentials.
