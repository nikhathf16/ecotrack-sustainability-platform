from logging.config import fileConfig
import os

from alembic import context
from sqlalchemy import create_engine, pool, text
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

from ecotrack_migration_lock import acquire_migration_lock
from app.database.base import Base
import app.models  # noqa: F401


config = context.config
if config.config_file_name is not None:
    fileConfig(config.config_file_name)

target_metadata = Base.metadata
KNOWN_MAIN_REVISIONS = {
    "20241204_0001",
    "20261204_0002",
    "20261204_0003",
    "20261204_0004",
    "20261204_0005",
}


def _migration_url():
    proof_mode = config.attributes.get("ecotrack_disposable_proof") is True
    setting_name = (
        "ECOTRACK_PROOF_MAIN_MIGRATION_URL" if proof_mode else "MIGRATION_DATABASE_URL"
    )
    raw_url = os.environ.get(setting_name, "").strip()
    if not raw_url:
        if proof_mode:
            raise RuntimeError(
                "ECOTRACK_PROOF_MAIN_MIGRATION_URL is required for the disposable proof runner"
            )
        raise RuntimeError(
            "MIGRATION_DATABASE_URL is required for Alembic; "
            "the application DATABASE_URL is not used for migrations"
        )
    try:
        url = make_url(raw_url)
    except (ArgumentError, ValueError):
        raise RuntimeError(f"{setting_name} is invalid") from None
    if url.get_backend_name() != "postgresql":
        raise RuntimeError(f"{setting_name} must use PostgreSQL")
    return url


def _assume_migration_owner(connection) -> None:
    migrator = connection.execute(
        text(
            "SELECT session_user, r.rolname, r.rolsuper, r.rolcreatedb, r.rolcreaterole, "
            "r.rolreplication, r.rolinherit, r.rolbypassrls, "
            "(SELECT count(*) FROM pg_auth_members m "
            "JOIN pg_roles granted_role ON granted_role.oid = m.roleid "
            "WHERE m.member = r.oid "
            "AND granted_role.rolname <> 'ecotrack_schema_owner') "
            "FROM pg_roles r WHERE r.rolname = current_user"
        )
    ).one()
    if migrator != (
        "ecotrack_migrator",
        "ecotrack_migrator",
        False,
        False,
        False,
        False,
        False,
        False,
        0,
    ):
        raise RuntimeError(
            "Alembic requires the non-privileged ecotrack_migrator role"
        )

    connection.execute(text("SET ROLE ecotrack_schema_owner"))
    owner = connection.execute(
        text(
            "SELECT session_user, r.rolname, r.rolcanlogin, r.rolsuper, r.rolcreatedb, "
            "r.rolcreaterole, r.rolreplication, r.rolinherit, r.rolbypassrls, "
            "(SELECT count(*) FROM pg_auth_members m WHERE m.member = r.oid) "
            "FROM pg_roles r WHERE r.rolname = current_user"
        )
    ).one()
    if owner != (
        "ecotrack_migrator",
        "ecotrack_schema_owner",
        False,
        False,
        False,
        False,
        False,
        False,
        False,
        0,
    ):
        raise RuntimeError(
            "Alembic could not assume the non-login ecotrack_schema_owner role"
        )


def run_migrations_offline() -> None:
    raise RuntimeError(
        "Offline SQL generation is disabled because migration isolation requires "
        "the shared PostgreSQL advisory lock and a live baseline check"
    )


def _recheck_main_revision_state(connection) -> None:
    version_table = connection.execute(
        text("SELECT to_regclass('public.alembic_version')")
    ).scalar_one()
    if version_table is None:
        return

    revisions = connection.execute(
        text("SELECT version_num FROM public.alembic_version ORDER BY version_num")
    ).scalars().all()
    if len(revisions) != 1 or revisions[0] not in KNOWN_MAIN_REVISIONS:
        raise RuntimeError(
            "Main Alembic version state is empty, ambiguous, or unknown; refusing migration"
        )


def run_migrations_online() -> None:
    connectable = create_engine(_migration_url(), poolclass=pool.NullPool)
    try:
        with connectable.connect() as connection:
            _assume_migration_owner(connection)
            # Role checks above trigger SQLAlchemy autobegin. Commit that
            # identity-only transaction before opening the explicitly owned
            # atomic migration transaction. SET ROLE persists for this session.
            connection.commit()
            with connection.begin():
                context.configure(connection=connection, target_metadata=target_metadata)
                with context.begin_transaction():
                    acquire_migration_lock(connection)
                    _recheck_main_revision_state(connection)
                    context.run_migrations()
    finally:
        connectable.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
