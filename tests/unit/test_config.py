import uuid

import pytest
from pydantic import ValidationError

from app.config import Settings


def production_settings(**overrides):
    values = {
        "_env_file": None,
        "environment": "production",
        "secret_key": uuid.uuid4().hex * 2,
        "database_url": "postgresql+psycopg://ecotrack_runtime:db-token@db.example.test/ecotrack?sslmode=require&application_name=ecotrack",
        "redis_url": "rediss://ecotrack:redis-token@redis.example.test:6379/0",
        "cookie_secure": True,
        "allowed_hosts": "ecotrack.onrender.com",
        # Synthetic test-only network; not a deployment recommendation.
        "trusted_proxy_cidrs": "203.0.113.0/24",
    }
    values.update(overrides)
    return Settings(**values)


def test_production_rejects_placeholder_secret():
    with pytest.raises(ValidationError, match="SECRET_KEY must be configured"):
        Settings(
            _env_file=None,
            environment="production",
            secret_key="replace-with-a-long-random-secret",
            database_url="postgresql+psycopg://user:pass@localhost/db?sslmode=require",
            cookie_secure=True,
            allowed_hosts="ecotrack.example.com",
        )


def test_production_requires_secure_cookie_and_postgres():
    with pytest.raises(ValidationError, match="COOKIE_SECURE must be true"):
        Settings(
            _env_file=None,
            environment="production",
            secret_key="a-real-long-production-secret-value",
            database_url="postgresql+psycopg://user:pass@localhost/db?sslmode=require",
            cookie_secure=False,
            allowed_hosts="ecotrack.example.com",
        )


def test_production_requires_authenticated_tls_redis_url_without_exposing_credentials():
    secret = uuid.uuid4().hex
    redis_url = f"redis://test-user:{secret}@localhost:6379/0"
    with pytest.raises(ValidationError, match="rediss://"):
        Settings(
            _env_file=None,
            environment="production",
            secret_key=uuid.uuid4().hex * 2,
            database_url="postgresql+psycopg://localhost/db?sslmode=require",
            redis_url="redis://localhost:6379/0",
            cookie_secure=True,
            allowed_hosts="ecotrack.example.com",
        )

    settings = Settings(
        _env_file=None,
        environment="production",
        secret_key=uuid.uuid4().hex * 2,
        database_url="postgresql+psycopg://localhost/db?sslmode=require",
        redis_url=f"rediss://test-user:{secret}@localhost:6379/0",
        cookie_secure=True,
        allowed_hosts="ecotrack.example.com",
        trusted_proxy_cidrs="203.0.113.0/24",
    )
    assert settings.redis_connection_url == f"rediss://test-user:{secret}@localhost:6379/0"
    assert secret not in repr(settings)


def test_production_rejects_malformed_redis_url_without_echoing_it():
    secret = uuid.uuid4().hex
    secret_url = f"rediss://user:{secret}@[invalid-host"
    with pytest.raises(ValidationError) as error:
        Settings(
            _env_file=None,
            environment="production",
            secret_key=uuid.uuid4().hex * 2,
            database_url="postgresql+psycopg://localhost/db?sslmode=require",
            redis_url=secret_url,
            cookie_secure=True,
            allowed_hosts="ecotrack.example.com",
        )
    assert secret not in str(error.value)


def test_signing_key_is_redacted_from_settings_representation():
    secret = uuid.uuid4().hex * 2
    settings = Settings(
        _env_file=None,
        secret_key=secret,
        database_url="sqlite://",
    )
    assert settings.secret_key.get_secret_value() == secret
    assert secret not in repr(settings)


def test_environment_rejects_ambiguous_production_aliases():
    with pytest.raises(ValidationError, match="ENVIRONMENT must be"):
        Settings(
            _env_file=None,
            environment="prod",
            database_url="sqlite://",
        )


def test_production_accepts_psycopg_tls_url_and_provider_query_parameters():
    settings = production_settings()
    assert settings.database_url.endswith(
        "?sslmode=require&application_name=ecotrack"
    )
    assert settings.redis_connection_url.startswith("rediss://")


@pytest.mark.parametrize(
    "database_url",
    [
        "postgresql://user:password@db.example.test/ecotrack?sslmode=require",
        "postgresql+psycopg2://user:password@db.example.test/ecotrack?sslmode=require",
        "postgresql+psycopg://user:password@db.example.test/ecotrack",
        "postgresql+psycopg://user:password@db.example.test/ecotrack?sslmode=disable",
        "not-a-database-url",
    ],
)
def test_production_rejects_unsupported_or_non_tls_database_url(database_url):
    with pytest.raises(ValidationError):
        production_settings(database_url=database_url)


@pytest.mark.parametrize(
    "redis_url",
    [
        "redis://user:token@redis.example.test:6379/0",
        "https://redis.example.test",
        "rediss://user:token@[invalid-host",
        "rediss://user:token@redis.example.test:99999/0",
        "rediss://redis.example.test:6379/0",
        "rediss://:token@redis.example.test:6379/0",
    ],
)
def test_production_rejects_non_tls_or_invalid_redis_tcp_urls(redis_url):
    with pytest.raises(ValidationError):
        production_settings(redis_url=redis_url)


def test_production_rejects_wildcard_or_empty_hosts():
    for allowed_hosts in ("*", " , "):
        with pytest.raises(ValidationError, match="ALLOWED_HOSTS"):
            production_settings(allowed_hosts=allowed_hosts)


def test_trusted_proxy_cidrs_are_validated_and_normalized():
    settings = Settings(
        _env_file=None,
        database_url="sqlite://",
        trusted_proxy_cidrs="192.0.2.10, 2001:db8::/64",
    )
    assert settings.trusted_proxy_networks == ["192.0.2.10/32", "2001:db8::/64"]


@pytest.mark.parametrize(
    "trusted_proxy_cidrs",
    ["*", "0.0.0.0/0", "::/0", "proxy.example.test", "192.0.2.1,,192.0.2.2"],
)
def test_trusted_proxy_cidrs_reject_wildcards_and_invalid_entries(trusted_proxy_cidrs):
    with pytest.raises(ValidationError, match="TRUSTED_PROXY_CIDRS"):
        Settings(
            _env_file=None,
            database_url="sqlite://",
            trusted_proxy_cidrs=trusted_proxy_cidrs,
        )


def test_production_requires_explicit_trusted_proxy_cidrs():
    with pytest.raises(ValidationError, match="TRUSTED_PROXY_CIDRS"):
        production_settings(trusted_proxy_cidrs="")


def test_url_validation_errors_do_not_expose_database_or_redis_credentials():
    db_secret = "db-secret-value-that-must-not-appear"
    redis_secret = "redis-secret-value-that-must-not-appear"
    with pytest.raises(ValidationError) as database_error:
        production_settings(
            database_url=(
                f"postgresql+psycopg://runtime:{db_secret}@db.example.test/ecotrack"
            )
        )
    assert db_secret not in str(database_error.value)

    with pytest.raises(ValidationError) as redis_error:
        production_settings(
            redis_url=f"redis://user:{redis_secret}@redis.example.test:6379/0"
        )
    assert redis_secret not in str(redis_error.value)


@pytest.mark.parametrize(
    "field,value",
    [
        ("database_pool_size", 0),
        ("database_pool_size", 11),
        ("database_max_overflow", -1),
        ("database_max_overflow", 11),
        ("database_pool_timeout_seconds", 0),
        ("database_pool_timeout_seconds", 61),
    ],
)
def test_database_pool_settings_are_bounded(field, value):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url="sqlite://", **{field: value})


def test_settings_representation_redacts_database_and_ai_credentials():
    database_secret = "db-secret-that-must-not-appear"
    ai_secret = "ai-secret-that-must-not-appear"
    settings = Settings(
        _env_file=None,
        database_url=(
            f"postgresql+psycopg://runtime:{database_secret}"
            "@db.example.test/ecotrack?sslmode=require"
        ),
        ai_api_key=ai_secret,
    )
    assert database_secret not in repr(settings)
    assert ai_secret not in repr(settings)
