import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, Request, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session
from starlette.middleware.trustedhost import TrustedHostMiddleware
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.api.router import router as api_router
from app.config import get_settings
from app.core.chat_rate_limit import RateLimiterUnavailable, check_redis, close_redis_client
from app.core.exceptions import database_exception_handler
from app.database.connection import RuntimeDatabaseRoleError
from app.database.dependencies import get_db
from app.database.schema_status import (
    REQUIRED_HOUSEHOLD_MIGRATION,
    household_schema_available,
)
from app.web.routes import router as web_router


logging.basicConfig(
    level=logging.INFO,
    format='{"timestamp":"%(asctime)s","level":"%(levelname)s","logger":"%(name)s","message":"%(message)s"}',
)
logger = logging.getLogger("ecotrack")
settings = get_settings()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    try:
        yield
    finally:
        close_redis_client()


app = FastAPI(
    title="EcoTrack",
    version="0.2.0",
    docs_url="/docs",
    redoc_url="/redoc",
    lifespan=lifespan,
)

app.add_middleware(TrustedHostMiddleware, allowed_hosts=settings.allowed_host_list)
base_dir = Path(__file__).resolve().parent
app.mount("/static", StaticFiles(directory=base_dir / "static"), name="static")
app.include_router(api_router)
app.include_router(web_router)
app.add_exception_handler(SQLAlchemyError, database_exception_handler)


@app.exception_handler(RuntimeDatabaseRoleError)
async def runtime_database_role_exception_handler(
    _request: Request,
    _exc: RuntimeDatabaseRoleError,
):
    logger.error("PostgreSQL runtime role validation failed")
    return JSONResponse(
        status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
        content={"detail": "Database runtime role configuration is invalid"},
    )


@app.exception_handler(RequestValidationError)
async def request_validation_exception_handler(request: Request, exc: RequestValidationError):
    errors = [
        {key: error[key] for key in ("loc", "msg", "type") if key in error}
        for error in exc.errors()
    ]
    return JSONResponse(
        status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
        content={"detail": errors, "errors": errors},
    )


@app.get("/health")
def health(db: Session = Depends(get_db)):
    try:
        db.execute(text("SELECT 1"))
        households_available = household_schema_available(db)
    except (SQLAlchemyError, RuntimeDatabaseRoleError):
        logger.exception("Database health check failed")
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "degraded",
                "database": "unavailable",
                "rate_limiting": "unknown",
                "households": "unknown",
            },
        )
    try:
        check_redis()
    except RateLimiterUnavailable:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "degraded",
                "database": "connected",
                "rate_limiting": "unavailable",
                "households": (
                    "available" if households_available else "unavailable"
                ),
                "required_household_migration": (
                    None if households_available else REQUIRED_HOUSEHOLD_MIGRATION
                ),
            },
        )
    return {
        "status": "healthy",
        "database": "connected",
        "rate_limiting": "available",
        "households": "available" if households_available else "unavailable",
        "required_household_migration": (
            None if households_available else REQUIRED_HOUSEHOLD_MIGRATION
        ),
    }


# Proxy headers are ignored unless the immediate peer is explicitly trusted.
# Production configuration rejects an empty trusted-proxy list; actual ranges
# must come from the deployment operator's authoritative ingress documentation.
if settings.trusted_proxy_networks:
    app = ProxyHeadersMiddleware(
        app,
        trusted_hosts=settings.trusted_proxy_networks,
    )
