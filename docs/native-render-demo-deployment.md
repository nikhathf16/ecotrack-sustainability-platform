# Native Render Demo Deployment (Planning Reference)

This document describes the application settings for a future **Native Python** Render service. It is not evidence that EcoTrack has been deployed or verified against Render, Neon, or Upstash. Do not use it as authorization to create resources, connect services, provision roles, or run migrations.

## Runtime and commands

> Migration safety: this copy includes ecotrack_migration_lock.py, imported by migrations/env.py before migration state is checked or changed. Migration commands remain opt-in, require the restricted migration identity, and are never run during ordinary startup.

- Runtime: Python 3.12.
- Build command: `pip install -r requirements.txt`
- Start command: `uvicorn app.main:app --host 0.0.0.0 --port $PORT`
- ASGI import path: `app.main:app`.
- Render supplies `PORT`; local Docker Compose continues to bind/map port 8000 and is not changed by this native deployment path.
- Configure Render's readiness check at `/health`. It requires the PostgreSQL database and Redis rate limiter to be reachable. It returns 503 when either is unavailable. Household readiness is reported separately; when migration `20261204_0005` is absent, household features remain unavailable. `/health` does not run migrations.

## Environment settings

Set these in the Render service's protected environment configuration. Values below are placeholders, not usable credentials:

```dotenv
ENVIRONMENT=production
SECRET_KEY=<random-secret-at-least-32-characters>
COOKIE_SECURE=true
COOKIE_SAMESITE=lax
ALLOWED_HOSTS=<assigned-render-host>,<approved-custom-host>
DATABASE_URL=<protected PostgreSQL connection URL with TLS>
REDIS_URL=<protected Redis TLS connection URL>
AI_PROVIDER=mock
TRUSTED_PROXY_CIDRS=<operator-verified-inbound-proxy-addresses-or-cidrs>
```

Database pool configuration is optional. Current defaults match SQLAlchemy's default QueuePool sizing; set these only after confirming the total provider connection budget across all instances and workers:

```dotenv
DATABASE_POOL_SIZE=<integer-1-to-10>
DATABASE_MAX_OVERFLOW=<integer-0-to-10>
DATABASE_POOL_TIMEOUT_SECONDS=<integer-1-to-60>
```

Inject the full database URL through the provider's protected environment configuration. It must use the psycopg 3 SQLAlchemy driver and enforce TLS (`sslmode=require`, `verify-ca`, or `verify-full`). Preserve provider query parameters. Provider-specific CA requirements, pooler behavior, and managed role provisioning require staging verification. Never put administrator or migration credentials in the application URL or documentation.

Inject the full Redis TCP/TLS URL through protected environment configuration. HTTP REST URLs are not supported. The app uses Redis Lua `EVAL`; compatibility, quotas, TLS, authentication, and network reachability must be verified in separately approved staging. Do not include credentials or provider endpoint identifiers in this document.

Do not set a real AI key for this demo. `AI_PROVIDER=mock` keeps chat in the labeled mock mode and requires no provider key. The app does not automatically seed synthetic data; create only clearly synthetic demo records using an explicitly reviewed process.

## Security and operational notes

- Production startup requires an explicit host allowlist, a non-placeholder secret, secure cookies, TLS PostgreSQL, and TLS Redis.
- Session cookies remain HttpOnly; CSRF protection and same-origin behavior remain enabled. CORS is not enabled.
- `TRUSTED_PROXY_CIDRS` must contain only the exact inbound proxy peer addresses or CIDRs verified by the deployment operator from authoritative ingress documentation. EcoTrack rejects wildcard and catch-all networks and fails production settings validation if the list is empty. Do not infer inbound proxy ranges from outbound IPs, and do not trust Cloudflare headers or any other forwarded headers without a documented request path and peer boundary. No Render ingress ranges have been verified for this project. Until verified values are supplied, production startup is intentionally blocked.
- Proxy headers are ignored unless the immediate socket peer matches the configured trusted list. Login rate limiting currently uses `request.client.host` in process memory, so effective per-client limits behind a proxy still require controlled staging verification.
- PostgreSQL runtime connections must pass EcoTrack's existing `ecotrack_runtime` role/privilege audit. Neon compatibility with those exact role assertions is unverified. The separate migration identity must never be passed to the web service.
- MIGRATION_DATABASE_URL is for a separately controlled migration process only. App startup never migrates. Review the target schema and obtain the required database and release approvals before applying any migration.
- No automatic demo-data seeding occurs.
- Render sleep/cold starts, free quotas, free-tier suspension/cost behavior, Neon limits/backups/regions, Upstash limits/regions, and restore guarantees remain subject to current provider verification. Zero-cost operation is not guaranteed by this document.
- This setup is a demo target, not an approved production or durable-data architecture.
