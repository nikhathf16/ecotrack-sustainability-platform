# EcoTrack

EcoTrack is a FastAPI-based sustainable lifestyle platform for India. The project provides authenticated personal assessment, electricity, transportation, water, waste, monthly check-in, history, profile, recommendations, and assistant workflows. It preserves the existing Carbon API v1 contract while keeping saved environmental activity calculations owner-scoped and separate from that legacy API.

## Application overview

The authenticated application includes dedicated pages for the dashboard, personal assessment and results, electricity, transportation, water, waste, monthly check-ins, recommendations, history, profile, and assistant. Navigation and API requests remain same-origin.

Electricity uses the CEA India grid factor 0.675098683 kg CO2/kWh from CO2 Baseline Database Version 22.0, FY 2025-26. It applies only when the full reporting period is within 2025-04-01 through 2026-03-31. This is a CO2 factor, not a CO2e factor.

Transportation supports personal road-vehicle distance for 2-wheelers and cars. Petrol distance estimates require user-supplied mileage. The configured India petrol well-to-wheel factor is 2.9457 kg CO2e/L from Smart Freight Centre India, India Default GHG Emission Values V1.0, published May 2025. The source does not specify a formal validity interval; EcoTrack applies its documented post-publication policy and stores the factor provenance in each calculation snapshot.

Water can use the explicitly selected Bengaluru centralized-system historical proxy: 1.97 kWh/kL from the 2016/17 case study, multiplied by a CEA factor that covers the full reporting period. This is an estimate based on historical energy intensity, not a current supplier-specific water factor or verified current system performance.

Waste emissions are estimated only for explicitly measured organic/wet material recorded as composted, using the configured IPCC composting method and saved provenance. Other measured waste, unsupported treatments, and unallocated mass remain unquantified; no recycling credits are applied.

The personal assessment results retain category-level snapshots and disclose unavailable categories. A complete four-category total is shown only when every required result covers the same period and meets the configured unit, provenance, and accounting-boundary checks. Partial and indicative presentation subtotals remain clearly distinguished from a complete footprint. Historical assessment snapshots are not recalculated on retrieval.
## Architecture

EcoTrack remains a modular monolith under `app/`: API routes, core security, database access, models, schemas, and services are separated by responsibility. Browser page routes are registered from `app/web/routes.py`; templates and static assets remain in `app/templates` and `app/static`. This keeps the current deployment and imports intact while separating page presentation from application wiring.

## Phase 2 endpoints

| Method | URL | Purpose |
|---|---|---|
| GET | `/health` | Application and database health |
| GET | `/api/v1/auth/csrf` | Obtain a CSRF token |
| POST | `/api/v1/auth/register` | Register a user |
| POST | `/api/v1/auth/login` | Authenticate a user |
| POST | `/api/v1/auth/logout` | Destroy the session |
| GET | `/api/v1/auth/me` | Return the authenticated user |

Browser routes:

- /, /register, and /login
- /dashboard and /assessment
- /electricity, /transportation, /water, and /waste
- /checkin, /recommendations, /history, /profile, and /assistant

## Environmental activity capture

- POST /api/v1/environmental-activities/preview/{transportation|water|waste} calculates a transient preview and does not save a snapshot.
- POST /api/v1/environmental-activities/{transportation|water|waste} saves an owner-scoped immutable calculation snapshot. State-changing requests require CSRF and an Idempotency-Key.
- GET /api/v1/environmental-activities/entries?module={transportation|water|waste} and GET /api/v1/environmental-activities/summary return only the authenticated user's saved activity.
- POST /api/v1/sustainability/assessments saves personal assessment snapshots; GET /api/v1/sustainability/assessments/latest reads the latest saved snapshot.

## Sustainability chat

- `GET /api/v1/chat/history` returns the authenticated user's latest 100 messages.
- `POST /api/v1/chat/messages` sends a message and stores the user/assistant exchange. Send the CSRF token in `X-CSRF-Token`.
- `DELETE /api/v1/chat/history` deletes only the authenticated user's chat history. Send the CSRF token in `X-CSRF-Token`.

The chat is disabled from provider calls by default: `AI_PROVIDER=mock` returns a clearly labeled development response that is not AI-generated. To use an OpenAI-compatible provider, configure `AI_PROVIDER=openai_compatible`, `AI_API_KEY`, `AI_BASE_URL` and `AI_MODEL` in the server environment. The API key is used only server-side; HTTPS is required except for localhost development endpoints. In provider mode, the latest assessment context and the recent chat messages are sent to the configured provider. The dashboard discloses this behavior. Avoid entering sensitive personal information.

Chat history is stored in the `chat_messages` table, scoped to the owning user, and can be cleared from the dashboard. Messages are limited to 2,000 characters. Chat and household-invitation requests use a shared Redis sliding-window limiter; Redis failure returns HTTP 503 rather than silently bypassing the limit. Login-attempt limiting remains in process memory. `/health` checks the database and authenticated Redis connection and reports household availability separately.

## Carbon assessments

- `GET /api/v1/carbon/factors` lists current factors with their version, geography, period, units, methodology, and primary source.
- `POST /api/v1/carbon/calculate` calculates without persisting an assessment and requires authentication.
- `POST /api/v1/carbon/assessments` stores an authenticated user's assessment. Send the CSRF token in `X-CSRF-Token`.
- `GET /api/v1/carbon/assessments` lists only the authenticated user's assessments.
- `GET /api/v1/carbon/assessments/{id}` returns only an assessment owned by the authenticated user.
- `GET /api/v1/carbon/summary` summarizes the authenticated user's latest assessment.

The legacy Carbon API v1 retains its original response and factor semantics. Its electricity factor endpoint exposes the CEA Version 22.0 FY 2025-26 weighted-average Indian grid factor: 0.675098683 kgCO2/kWh, valid from 2025-04-01 through 2026-03-31. The factor includes renewable generation and grid-connected captive generation and is adjusted for cross-border electricity transfers. The API's original multi-domain total remains unavailable unless its complete legacy scope is calculable. This legacy API is distinct from the personal assessment and environmental activity capture workflows described above. The [CEA database index](https://cea.nic.in/cdm-co2-baseline-view?mappingId=234&heading=CDM-CO%E2%82%82%20Baseline%20Database%20Reports&lang=en) links the [Version 22.0 spreadsheet](https://cea.nic.in/api/cdm-report-version/view-excel/en/83) and [Version 22.0 user guide](https://cea.nic.in/api/cdm-report-version/view-pdf/en/82); the guide describes the weighted-average factor and its boundary.

The personal assessment calculation methods are category-specific: petrol road-distance uses the documented Smart Freight Centre India factor and user mileage; water uses only the explicitly selected historical proxy with a date-valid grid factor; waste supports only the explicitly measured composted organic portion. Unsupported data remains unavailable and is never converted to zero.

## Local setup

1. If `.env` does not already exist, copy `.env.example` to `.env`. Preserve an existing `.env`.
2. Provide the required values through a protected environment or secret-injection mechanism. Never commit credentials:

```powershell
ENVIRONMENT
DATABASE_URL
MIGRATION_DATABASE_URL
REDIS_URL
REDIS_ACL_USERNAME
REDIS_ACL_PASSWORD
REDIS_ACL_FILE
SECRET_KEY
POSTGRES_DB
POSTGRES_USER
POSTGRES_PASSWORD
```

`ENVIRONMENT` must be explicitly set to `development` or `production`; Compose does not choose a default. In production, `SECRET_KEY` must be a non-placeholder value, cookies must be secure, and `ALLOWED_HOSTS` must be explicitly restricted. `DATABASE_URL` is exclusively for the `ecotrack_runtime` role. `MIGRATION_DATABASE_URL` is exclusively for the `ecotrack_migrator` role and is supplied only to the opt-in migration service. `REDIS_URL` must contain the restricted ACL username and password in production. `REDIS_ACL_USERNAME` and `REDIS_ACL_PASSWORD` are used by Redis's authenticated health check and must match the ACL user and `REDIS_URL`; inject them through a protected secret mechanism. `REDIS_ACL_FILE` points to a protected Redis ACL configuration file. Keep the default ACL user disabled and grant the application ACL user only `PING`, `EVAL`, `TIME`, `ZREMRANGEBYSCORE`, `ZCARD`, `ZRANGE`, `ZADD`, and `PEXPIRE` for the `ecotrack:rate-limit:*` key prefix. Do not grant general command or key access. `POSTGRES_USER` and `POSTGRES_PASSWORD` are only for PostgreSQL initialization/administration and are not passed to the web service. Changing those initialization variables does not provision roles in an existing database volume.

The database roles must be provisioned separately by an authorized database operator. Application startup does not create roles or grants.

### PostgreSQL identities

| Role | Used by | Intended privileges |
|---|---|---|
| `ecotrack_db_admin` | Authorized database provisioning and administration only | Administrative setup; never passed to the web or migration service |
| `ecotrack_schema_owner` | Assumed by the migrator with `SET ROLE` | Non-login owner identity for migration-created objects and required schema operations |
| `ecotrack_migrator` | The opt-in migration service only | Non-superuser login; may assume `ecotrack_schema_owner` and access the Alembic version table |
| `ecotrack_runtime` | The web service only | Application CRUD grants; `INSERT` only on household audit events |

The application checks every new PostgreSQL connection and rejects any identity other than the non-superuser `ecotrack_runtime` with no role memberships. It also checks database, schema, table, and function ownership; effective database/schema/table privileges; and any public-schema sequence access. This role must not own database objects, create or alter objects, change audit triggers, truncate or mutate audit events, or assume the schema-owner/migrator roles. The runtime role receives no `SELECT` on household audit events because the application does not read them. On a dedicated EcoTrack database, provisioning must remove broad `PUBLIC` schema `CREATE` and database `TEMPORARY` privileges, then grant the runtime role only schema `USAGE` and required table operations. Role creation, ownership transfer, and grants are not performed by this code or Compose configuration and require separate database-operator authorization.

Minimum runtime table privileges, based on the current application queries:

| Table | Runtime privileges |
|---|---|
| `users` | `SELECT`, `INSERT` |
| `auth_sessions` | `SELECT`, `INSERT`, `UPDATE`, `DELETE` |
| `emission_factors` | `SELECT` |
| `carbon_assessments` | `SELECT`, `INSERT` |
| `chat_messages` | `SELECT`, `INSERT`, `DELETE` |
| `households` | `SELECT`, `INSERT`, `UPDATE` |
| `household_memberships` | `SELECT`, `INSERT`, `UPDATE` |
| `household_invitations` | `SELECT`, `INSERT`, `UPDATE` |
| `household_audit_events` | `INSERT` only |
| `alembic_version` | None |

No runtime sequence privileges are required; application UUIDs are generated by the application. Runtime has no `TRUNCATE`, `REFERENCES`, or `TRIGGER` privilege on application tables.

3. Start the application. This starts the web service and internal Redis service; it does not run Alembic. Keep the Compose project name and database volume stable for an existing local installation. Do not replace or delete a volume that contains data:

```powershell
docker compose up --build
```

Docker is required for the Compose workflow. To run the Python application locally without Docker:

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
uvicorn app.main:app --reload --host 0.0.0.0 --port 8000
```

The local PostgreSQL URL in `.env.example` expects the Docker Compose database service. Provide `DATABASE_URL` for the runtime role and authenticated `REDIS_URL` through protected configuration before starting the application. Do not run Alembic as part of application startup.

For mock chat, no provider credentials are needed. To use a real compatible provider, set `AI_PROVIDER=openai_compatible` and provide `AI_API_KEY`, `AI_BASE_URL`, and `AI_MODEL` through protected configuration; do not commit credentials.

## Migrations

> Migration safety: this copy includes ecotrack_migration_lock.py, which migrations/env.py imports before migration state is checked or changed. Migration execution remains opt-in, uses MIGRATION_DATABASE_URL and the restricted migrator/schema-owner roles, and is not part of normal application startup. Do not bypass or remove the lock check.

The Docker image and ordinary Compose startup run Uvicorn directly. Migrations require `MIGRATION_DATABASE_URL`; Alembic does not fall back to `DATABASE_URL` and refuses to run unless the connection is the non-superuser `ecotrack_migrator`, which assumes `ecotrack_schema_owner`.

Only after database roles have been provisioned and a migration has separate explicit approval, invoke the opt-in migration service while PostgreSQL is already running and healthy:

```powershell
docker compose --profile migrations run --rm --no-deps migrate
```

The `migrate` service is in the `migrations` profile and is not started by ordinary `docker compose up`. It receives only `MIGRATION_DATABASE_URL`; the web service receives only `DATABASE_URL`.

Migrations are an explicit operational step and are not run during ordinary application startup. Check the target database revision and required schema before enabling features that depend on newer tables.

Check migration state:

```powershell
docker compose --profile migrations run --rm --no-deps migrate alembic current
```

Create a future migration only in an explicitly configured development environment:

```powershell
alembic revision --autogenerate -m "description"
```

## Tests

```powershell
python -m pip install -r requirements.txt
pytest
```

The default test suite uses isolated in-memory SQLite and does not connect to the application database. Isolated PostgreSQL role tests and Redis integration tests require explicit opt-in and Docker:

```powershell
$env:ECO_TRACK_RUN_ISOLATED_POSTGRES_ROLE_TESTS = "1"
pytest tests/unit/test_postgres_role_privileges.py
$env:ECO_TRACK_RUN_ISOLATED_REDIS_TESTS = "1"
pytest tests/unit/test_shared_redis_rate_limit.py
```

These tests use unique disposable containers, loopback-only ports, and temporary storage. The existing PostgreSQL migration tests have a separate opt-in flag and apply/downgrade migrations only inside their disposable container; do not enable them unless that migration test is specifically approved.

Inside the running Docker environment:

```powershell
docker compose exec web python -m pytest -q
docker compose ps
docker compose logs --tail=100 web
docker compose exec db pg_isready
curl.exe http://localhost:8000/health
```

The dashboard uses these existing authenticated APIs:

- `POST /api/v1/carbon/assessments`
- `GET /api/v1/carbon/assessments`
- `GET /api/v1/carbon/assessments/{assessment_id}`
- `GET /api/v1/carbon/summary`
- `GET /api/v1/carbon/factors`

State-changing dashboard and chat requests include the existing `X-CSRF-Token` header and remain protected by the application's session and ownership checks.

## URLs

The isolated Compose configuration uses project name ecotrack-publish, a dedicated ecotrack_publish_postgres_data volume, and loopback port 8011.

- Application: http://127.0.0.1:8011
- Registration: http://127.0.0.1:8011/register
- Login: http://127.0.0.1:8011/login
- Dashboard: http://127.0.0.1:8011/dashboard
- API documentation: http://127.0.0.1:8011/docs
- Health: http://127.0.0.1:8011/health
## Security notes

- Passwords use Argon2id.
- Sessions use opaque random identifiers stored in PostgreSQL, with only a hash of the identifier stored as the lookup key.
- Session cookies are HTTP-only.
- CSRF tokens are required for state-changing requests.
- Cookies use `Secure` when `COOKIE_SECURE=true`.
- Login attempts are rate-limited in process memory.
- Chat and household-invitation requests are rate-limited through Redis with separate key namespaces and an atomic sliding window. Redis errors return 503; limited requests return 429 with `Retry-After`.
- Redis is internal to the Compose network, has no published host port, and uses transient storage without a persistent volume. Its ACL file and authenticated application connection URL must be provided through protected configuration. The Redis health check authenticates using `REDIS_ACL_USERNAME` and `REDIS_ACL_PASSWORD`; the web readiness check independently pings Redis using `REDIS_URL`. Compose waits for Redis health before starting the web service.
- Login attempts remain rate-limited in process memory; this shared limiter change does not alter login behavior.
- In provider mode, chat messages and the user's latest assessment context are shared with the configured AI provider; use a trusted provider and avoid sensitive personal data.
- `.dockerignore` excludes `.env` files (including `.env.example`), ACL/secret/key files, local SQLite databases, and development caches from the image build context. Compose passes only explicitly mapped settings to the web container instead of the entire `.env`.
- `DATABASE_URL` and `AI_API_KEY` are still runtime environment variables and can be inspected by privileged Docker administrators. Use a platform secret manager for production deployments; this Compose setup is not a dedicated secret store.
