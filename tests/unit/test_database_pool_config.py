from app.config import Settings
from app.database.connection import database_pool_options


def test_database_engine_options_keep_pre_ping_and_use_bounded_settings():
    settings = Settings(
        _env_file=None,
        database_url="postgresql+psycopg://runtime:placeholder@db.example.test/ecotrack?sslmode=require",
        database_pool_size=3,
        database_max_overflow=0,
        database_pool_timeout_seconds=12,
    )

    assert database_pool_options(
        "postgresql+psycopg://runtime:placeholder@db.example.test/ecotrack?sslmode=require",
        settings,
    ) == {
        "pool_pre_ping": True,
        "pool_size": 3,
        "max_overflow": 0,
        "pool_timeout": 12,
    }


def test_database_pool_defaults_match_sqlalchemy_default_budget():
    database_url = "postgresql+psycopg://runtime:placeholder@db.example.test/ecotrack?sslmode=require"
    settings = Settings(_env_file=None, database_url=database_url)

    assert database_pool_options(database_url, settings) == {
        "pool_pre_ping": True,
        "pool_size": 5,
        "max_overflow": 10,
        "pool_timeout": 30,
    }


def test_sqlite_test_engine_avoids_queue_pool_specific_options():
    settings = Settings(_env_file=None, database_url="sqlite://")

    assert database_pool_options("sqlite://", settings) == {"pool_pre_ping": True}
