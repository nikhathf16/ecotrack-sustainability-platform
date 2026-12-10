import json

import pytest
from fastapi import HTTPException
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from app.api.v1.households import require_household_schema
from app.core.chat_rate_limit import RateLimiterUnavailable
from app.database.base import Base
from app.database.schema_status import (
    REQUIRED_HOUSEHOLD_MIGRATION,
    household_schema_available,
)
from app.models import (
    Household,
    HouseholdAuditEvent,
    HouseholdInvitation,
    HouseholdMembership,
    User,
)
from app.main import health


@pytest.fixture
def legacy_database():
    engine = create_engine("sqlite://")
    Base.metadata.create_all(engine, tables=[User.__table__])
    with Session(engine) as db:
        yield db
    engine.dispose()


def test_legacy_schema_reports_households_unavailable_and_blocks_api(legacy_database):
    assert not household_schema_available(legacy_database)
    with pytest.raises(HTTPException) as error:
        require_household_schema(legacy_database)
    assert error.value.status_code == 503
    assert REQUIRED_HOUSEHOLD_MIGRATION in error.value.detail


def test_household_schema_is_available_when_all_required_tables_exist(legacy_database):
    engine = legacy_database.get_bind()
    Base.metadata.create_all(
        engine,
        tables=[
            Household.__table__,
            HouseholdMembership.__table__,
            HouseholdInvitation.__table__,
            HouseholdAuditEvent.__table__,
        ],
    )
    assert household_schema_available(legacy_database)


def test_health_reports_legacy_household_schema_without_running_migrations(
    legacy_database,
    monkeypatch,
):
    monkeypatch.setattr("app.main.check_redis", lambda: None)
    response = health(legacy_database)
    assert response == {
        "status": "healthy",
        "database": "connected",
        "rate_limiting": "available",
        "households": "unavailable",
        "required_household_migration": REQUIRED_HOUSEHOLD_MIGRATION,
    }


def test_health_returns_503_when_redis_is_unavailable(legacy_database, monkeypatch):
    def unavailable():
        raise RateLimiterUnavailable("unavailable")

    monkeypatch.setattr("app.main.check_redis", unavailable)
    response = health(legacy_database)
    assert response.status_code == 503
    assert json.loads(response.body) == {
        "status": "degraded",
        "database": "connected",
        "rate_limiting": "unavailable",
        "households": "unavailable",
        "required_household_migration": REQUIRED_HOUSEHOLD_MIGRATION,
    }
