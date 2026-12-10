from sqlalchemy import create_engine, event
from sqlalchemy.engine import make_url
from sqlalchemy.orm import sessionmaker

from app.config import Settings, get_settings


class RuntimeDatabaseRoleError(RuntimeError):
    pass


def _verify_runtime_role(dbapi_connection, _) -> None:
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(
            "SELECT session_user, current_user, r.rolcanlogin, r.rolsuper, "
            "r.rolcreatedb, r.rolcreaterole, r.rolreplication, r.rolinherit, "
            "r.rolbypassrls, "
            "(SELECT count(*) FROM pg_auth_members m WHERE m.member = r.oid) "
            ", (SELECT count(*) FROM pg_database d "
            "WHERE d.datname = current_database() AND d.datdba = r.oid) "
            ", (SELECT count(*) FROM pg_namespace n "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND n.nspowner = r.oid) "
            ", (SELECT count(*) FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND c.relowner = r.oid AND c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f')) "
            ", (SELECT count(*) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND p.proowner = r.oid) "
            ", has_database_privilege(r.oid, current_database(), 'CREATE') "
            ", has_database_privilege(r.oid, current_database(), 'TEMPORARY') "
            ", (SELECT count(*) FROM pg_namespace n "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND has_schema_privilege(r.oid, n.oid, 'CREATE')) "
            ", has_schema_privilege(r.oid, 'public', 'USAGE') "
            ", has_schema_privilege(r.oid, 'public', 'CREATE') "
            ", (SELECT count(*) FROM pg_namespace n "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema', 'public') "
            "AND has_schema_privilege(r.oid, n.oid, 'USAGE')) "
            ", has_parameter_privilege(r.oid, 'session_replication_role', 'SET') "
            ", (SELECT count(*) FROM pg_proc p "
            "JOIN pg_namespace n ON n.oid = p.pronamespace "
            "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
            "AND p.prosecdef AND has_function_privilege(r.oid, p.oid, 'EXECUTE')) "
            "FROM pg_roles r WHERE r.rolname = current_user"
        )
        identity = cursor.fetchone()
    finally:
        cursor.close()

    if identity != (
        "ecotrack_runtime",
        "ecotrack_runtime",
        True,
        False,
        False,
        False,
        False,
        False,
        False,
        0,
        0,
        0,
        0,
        0,
        False,
        False,
        0,
        True,
        False,
        0,
        False,
        0,
    ):
        raise RuntimeDatabaseRoleError(
            "PostgreSQL application connections require the least-privileged "
            "ecotrack_runtime role"
        )

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute(
            """
            WITH expected(table_name, allowed) AS (
                VALUES
                    ('users', ARRAY['SELECT', 'INSERT']::text[]),
                    ('auth_sessions', ARRAY['SELECT', 'INSERT', 'UPDATE', 'DELETE']::text[]),
                    ('emission_factors', ARRAY['SELECT']::text[]),
                    ('carbon_assessments', ARRAY['SELECT', 'INSERT']::text[]),
                    ('chat_messages', ARRAY['SELECT', 'INSERT', 'DELETE']::text[]),
                    ('households', ARRAY['SELECT', 'INSERT', 'UPDATE']::text[]),
                    ('household_memberships', ARRAY['SELECT', 'INSERT', 'UPDATE']::text[]),
                    ('household_invitations', ARRAY['SELECT', 'INSERT', 'UPDATE']::text[]),
                    ('household_audit_events', ARRAY['INSERT']::text[]),
                    ('alembic_version', ARRAY[]::text[])
            ),
            privileges(privilege) AS (
                VALUES
                    ('SELECT'), ('INSERT'), ('UPDATE'), ('DELETE'),
                    ('TRUNCATE'), ('REFERENCES'), ('TRIGGER')
            )
            SELECT expected.table_name, privileges.privilege
            FROM expected
            JOIN pg_class c
              ON c.relname = expected.table_name
             AND c.relnamespace = 'public'::regnamespace
             AND c.relkind IN ('r', 'p', 'v', 'm', 'f')
            CROSS JOIN privileges
            WHERE has_table_privilege(
                'ecotrack_runtime', c.oid, privileges.privilege
            ) IS DISTINCT FROM (privileges.privilege = ANY(expected.allowed))
            LIMIT 1
            """
        )
        privilege_mismatch = cursor.fetchone()
        if privilege_mismatch is not None:
            table_name, privilege = privilege_mismatch
            raise RuntimeDatabaseRoleError(
                "Unexpected effective privilege for ecotrack_runtime on "
                f"public.{table_name}: {privilege}"
            )

        cursor.execute(
            """
            SELECT c.relname, privileges.privilege
            FROM pg_class c
            JOIN pg_namespace n ON n.oid = c.relnamespace
            CROSS JOIN (VALUES ('USAGE'), ('SELECT'), ('UPDATE'))
                AS privileges(privilege)
            WHERE n.nspname NOT IN ('pg_catalog', 'information_schema')
              AND c.relkind = 'S'
              AND has_sequence_privilege(
                  'ecotrack_runtime', c.oid, privileges.privilege
              )
            LIMIT 1
            """
        )
        sequence_privilege = cursor.fetchone()
        if sequence_privilege is not None:
            raise RuntimeDatabaseRoleError(
                "Unexpected effective sequence privilege for ecotrack_runtime"
            )

        cursor.execute(
            "SELECT c.oid FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'public' AND c.relname = 'household_audit_events' "
            "AND c.relkind IN ('r', 'p')"
        )
        audit_table = cursor.fetchone()
        if audit_table is not None:
            cursor.execute(
                "SELECT count(*), count(*) FILTER (WHERE t.tgenabled IN ('O', 'A')) "
                "FROM pg_trigger t "
                "WHERE t.tgrelid = %s AND NOT t.tgisinternal "
                "AND t.tgname IN "
                "('trg_household_audit_no_update', 'trg_household_audit_no_delete')",
                (audit_table[0],),
            )
            if cursor.fetchone() != (2, 2):
                raise RuntimeDatabaseRoleError(
                    "Household audit append-only triggers must exist and be enabled"
                )
    finally:
        cursor.close()


def database_pool_options(
    database_url: str,
    settings: Settings,
) -> dict[str, int | bool]:
    options: dict[str, int | bool] = {"pool_pre_ping": True}
    if make_url(database_url).get_backend_name() == "postgresql":
        options.update(
            pool_size=settings.database_pool_size,
            max_overflow=settings.database_max_overflow,
            pool_timeout=settings.database_pool_timeout_seconds,
        )
    return options


def create_database_engine(database_url: str, settings: Settings | None = None):
    settings = settings or get_settings()
    engine = create_engine(
        database_url,
        **database_pool_options(database_url, settings),
    )
    if engine.dialect.name == "postgresql":
        event.listen(engine, "connect", _verify_runtime_role)
    return engine


settings = get_settings()
engine = create_database_engine(settings.database_url, settings)

SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
