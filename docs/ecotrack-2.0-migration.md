# EcoTrack 2.0 migration notes

## Branch safety
All work is isolated on `ecotrack-2.0`. The existing `main` branch remains the baseline.

## Vercel Services architecture
- `frontend/` contains the Next.js App Router and TypeScript application.
- The existing repository root remains the FastAPI backend service, with `app.main:app` as its ASGI entrypoint.
- `vercel.json` routes `/api/*`, health and API documentation to FastAPI, then routes remaining paths to Next.js.
- Existing carbon engine, API routes, database models, and Alembic history are preserved.

## Important production requirements
- The Next.js dashboard is a presentation foundation. It is not yet connected to the existing authenticated assessment and activity APIs.
- Verify Vercel Services availability for the team's plan and validate the service routing with a preview deployment.
- Production still requires managed PostgreSQL, TLS Redis, strong secret key, secure cookies, explicit allowed hosts, and a verified proxy/client-IP strategy.
- Login-attempt limiting currently uses in-process memory and must become shared before scaling serverless instances.
- Never trust arbitrary forwarded headers or use wildcard trusted proxy CIDRs.
- Do not run migrations during function startup.

## Required pre-production validation
1. Run the existing Python regression suite and Next.js production build.
2. Verify Vercel service runtime compatibility and all required Python dependencies.
3. Verify proxy headers, allowed hosts, session and CSRF behavior on the deployed domain.
4. Configure production secrets in Vercel project settings; never commit them.
5. Provision PostgreSQL runtime and migrator roles separately, preserving least privilege.
6. Provision TLS Redis with a restricted ACL identity.
7. Apply Alembic migrations only as a separately authorized release step.
