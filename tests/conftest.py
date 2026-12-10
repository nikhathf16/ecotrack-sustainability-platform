import os
import time
from threading import Lock

# Test imports must never bind the application engine to a developer database.
os.environ["DATABASE_URL"] = "sqlite://"

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.database.base import Base
from app.models import AuthSession, User  # noqa: F401
import app.database.dependencies as database_dependencies
from app.main import app
from app.core import chat_rate_limit


class InMemoryRateLimitBackend:
    def __init__(self):
        self._attempts = {}
        self._lock = Lock()

    def eval(self, _script, _number_of_keys, key, window_ms, limit, member):
        now = time.monotonic()
        window_seconds = int(window_ms) / 1000
        with self._lock:
            attempts = [
                attempt
                for attempt in self._attempts.get(key, [])
                if now - attempt[0] <= window_seconds
            ]
            if len(attempts) >= int(limit):
                retry_after = max(
                    1,
                    int(attempts[0][0] + window_seconds - now + 0.999),
                )
                self._attempts[key] = attempts
                return [0, retry_after]
            attempts.append((now, member))
            self._attempts[key] = attempts
            return [1, 0]

    def delete(self, key):
        with self._lock:
            return int(self._attempts.pop(key, None) is not None)

    def ping(self):
        return True


@pytest.fixture
def db_engine():
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    Base.metadata.create_all(engine)
    yield engine
    Base.metadata.drop_all(engine)
    engine.dispose()


@pytest.fixture
def db_session(db_engine):
    testing_session = sessionmaker(bind=db_engine, expire_on_commit=False)
    db = testing_session()
    yield db
    db.close()


@pytest.fixture
def rate_limit_backend(monkeypatch):
    backend = InMemoryRateLimitBackend()
    monkeypatch.setattr(chat_rate_limit, "get_redis_client", lambda: backend)
    return backend


@pytest.fixture
def client(db_engine, rate_limit_backend):
    testing_session = sessionmaker(bind=db_engine, expire_on_commit=False)
    original = database_dependencies.SessionLocal
    database_dependencies.SessionLocal = testing_session
    with TestClient(app) as test_client:
        yield test_client
    database_dependencies.SessionLocal = original
