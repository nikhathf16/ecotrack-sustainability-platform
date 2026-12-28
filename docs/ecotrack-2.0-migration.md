# EcoTrack 2.0 migration notes

## Branch safety
All work is isolated on `ecotrack-2.0`. The existing `main` branch remains the baseline.

## Frontend foundation
- Next.js App Router and TypeScript.
- Responsive landing page and dashboard shell.
- Python application remains under `app/`; Next.js source is under `src/app/`.
- Existing carbon engine, API routes, database models, and Alembic history are preserved.

## Vercel entry point
- `api/index.py` exports the existing FastAPI ASGI application.
- `vercel.json` routes API paths to the Python function.
- Do not run migrations during function startup.
- Production still requires managed PostgreSQL, TLS Redis, strong secret key, secure cookies, explicit allowed hosts, and a verified proxy/client-IP strategy.

## Required pre-production validation
1. Run Python tests and the Next.js production build.
2. Verify the Vercel Python runtime against the dependency set.
3. Verify Vercel request headers and trusted proxy handling. Never use wildcard trusted proxy CIDRs.
4. Replace the in-process login limiter with a shared limiter before scaling serverless instances.
5. Configure secrets in Vercel project settings; never commit them.
6. Validate session and CSRF behavior on the deployed domain.
7. Apply Alembic migrations only as a separately authorized release step.

The initial dashboard is a frontend foundation, not yet a replacement for every existing server-rendered workflow. Connect and regression-test existing account, assessment, and activity flows before calling it feature-complete.
