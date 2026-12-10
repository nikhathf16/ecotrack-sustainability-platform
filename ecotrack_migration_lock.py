"""Shared PostgreSQL advisory lock used by all EcoTrack migration tracks."""

from sqlalchemy import text


# Stable two-int key (ASCII-like namespace "ECTR" / "MIGR"). Every
# migration environment must acquire this transaction-scoped lock before it
# checks or mutates migration state.
MIGRATION_LOCK_KEY_1 = 1162034258
MIGRATION_LOCK_KEY_2 = 1296654162


def acquire_migration_lock(connection) -> None:
    connection.execute(
        text("SELECT pg_advisory_xact_lock(:key1, :key2)"),
        {"key1": MIGRATION_LOCK_KEY_1, "key2": MIGRATION_LOCK_KEY_2},
    )
