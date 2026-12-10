import json
import os
import shutil
import subprocess
import time
import uuid
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import pytest
from sqlalchemy import create_engine, event, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.orm import Session

from app.database.connection import (
    RuntimeDatabaseRoleError,
    _verify_runtime_role,
)
from app.database.schema_status import household_schema_available
from app.models import (
    AuthSession,
    Base,
    CarbonAssessment,
    ChatMessage,
    EmissionFactor,
    Household,
    HouseholdAuditEvent,
    HouseholdInvitation,
    HouseholdMembership,
    User,
)


POSTGRES_IMAGE = "postgres:16-alpine"
POSTGRES_OPT_IN = "ECO_TRACK_RUN_ISOLATED_POSTGRES_ROLE_TESTS"
PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _docker(args, timeout=30):
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


@pytest.fixture(scope="module")
def isolated_postgres_for_roles():
    if os.getenv(POSTGRES_OPT_IN) != "1":
        pytest.skip(
            f"Set {POSTGRES_OPT_IN}=1 to run disposable PostgreSQL role tests"
        )
    if shutil.which("docker") is None:
        pytest.skip("Docker CLI unavailable; PostgreSQL role tests were not run")
    daemon = _docker(["info", "--format", "{{.ServerVersion}}"])
    if daemon.returncode != 0:
        pytest.skip("Docker daemon unavailable; PostgreSQL role tests were not run")
    image = _docker(["image", "inspect", POSTGRES_IMAGE, "--format", "{{.Id}}"])
    if image.returncode != 0:
        pytest.skip(f"{POSTGRES_IMAGE} is not cached; image pulling is disabled in tests")

    token = uuid.uuid4().hex
    name = f"ecotrack-role-test-{token}"
    database_name = f"ecotrack_role_test_{token}"
    admin_name = "ecotrack_db_admin"
    container_id = None
    admin_engine = None
    runtime_engine = None
    migrator_engine = None

    try:
        created = _docker(
            [
                "run",
                "--detach",
                "--rm",
                "--name",
                name,
                "--label",
                "ecotrack.disposable-role-test=true",
                "--publish",
                "127.0.0.1::5432",
                "--tmpfs",
                "/var/lib/postgresql/data:rw,noexec,nosuid,nodev,size=536870912",
                "--env",
                f"POSTGRES_DB={database_name}",
                "--env",
                f"POSTGRES_USER={admin_name}",
                "--env",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                POSTGRES_IMAGE,
            ],
            timeout=60,
        )
        if created.returncode != 0:
            pytest.skip(
                "Could not start disposable PostgreSQL: "
                f"{created.stderr.strip() or created.stdout.strip()}"
            )
        container_id = created.stdout.strip()

        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            ready = _docker(
                ["exec", container_id, "pg_isready", "-U", admin_name, "-d", database_name]
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.skip("Disposable PostgreSQL did not become ready")

        inspected = _docker(["inspect", container_id])
        if inspected.returncode != 0:
            pytest.skip("Could not verify the disposable PostgreSQL identity")
        info = json.loads(inspected.stdout)[0]
        labels = info["Config"].get("Labels") or {}
        if (
            info["Id"] != container_id
            or info["Name"] != f"/{name}"
            or info["Config"]["Image"] != POSTGRES_IMAGE
            or not info["State"]["Running"]
            or info["Mounts"]
            or "/var/lib/postgresql/data" not in (info["HostConfig"].get("Tmpfs") or {})
            or labels.get("ecotrack.disposable-role-test") != "true"
        ):
            pytest.skip("PostgreSQL container is not demonstrably disposable")

        published = _docker(["port", container_id, "5432/tcp"])
        if published.returncode != 0 or not published.stdout.strip():
            pytest.skip("Could not verify the disposable PostgreSQL port")
        host, port = published.stdout.strip().splitlines()[0].rsplit(":", maxsplit=1)
        if host not in {"127.0.0.1", "localhost"}:
            pytest.skip("Disposable PostgreSQL is not loopback-only")

        admin_url = (
            f"postgresql+psycopg://{admin_name}@{host}:{int(port)}/{database_name}"
        )
        admin_engine = create_engine(admin_url, pool_pre_ping=True)
        with admin_engine.connect() as connection:
            actual_database, actual_user, server_port = connection.execute(
                text("SELECT current_database(), current_user, inet_server_port()")
            ).one()
        if (
            actual_database != database_name
            or actual_user != admin_name
            or server_port != 5432
        ):
            pytest.skip("Connected database identity does not match the disposable target")

        Base.metadata.create_all(admin_engine)
        with admin_engine.begin() as connection:
            connection.execute(
                text(
                    "CREATE TABLE alembic_version "
                    "(version_num VARCHAR(32) NOT NULL PRIMARY KEY)"
                )
            )
            connection.execute(
                text(
                    "CREATE FUNCTION ecotrack_reject_household_audit_mutation() "
                    "RETURNS trigger LANGUAGE plpgsql AS $$ "
                    "BEGIN RAISE EXCEPTION 'household audit events are append-only'; "
                    "END; $$"
                )
            )
            connection.execute(
                text(
                    "CREATE TRIGGER trg_household_audit_no_update "
                    "BEFORE UPDATE ON household_audit_events FOR EACH ROW "
                    "EXECUTE FUNCTION ecotrack_reject_household_audit_mutation()"
                )
            )
            connection.execute(
                text(
                    "CREATE TRIGGER trg_household_audit_no_delete "
                    "BEFORE DELETE ON household_audit_events FOR EACH ROW "
                    "EXECUTE FUNCTION ecotrack_reject_household_audit_mutation()"
                )
            )
            connection.execute(
                text(
                    "CREATE ROLE ecotrack_schema_owner NOLOGIN NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"
                )
            )
            connection.execute(
                text(
                    "CREATE ROLE ecotrack_migrator LOGIN NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"
                )
            )
            connection.execute(
                text(
                    "CREATE ROLE ecotrack_runtime LOGIN NOSUPERUSER "
                    "NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS"
                )
            )
            connection.execute(text("REVOKE ALL ON SCHEMA public FROM PUBLIC"))
            connection.execute(
                text("GRANT USAGE ON SCHEMA public TO ecotrack_runtime")
            )
            connection.exec_driver_sql(
                f'REVOKE CONNECT, TEMPORARY ON DATABASE "{database_name}" FROM PUBLIC'
            )
            connection.execute(
                text(
                    "GRANT CONNECT ON DATABASE "
                    f'"{database_name}" TO ecotrack_runtime, ecotrack_migrator'
                )
            )
            connection.execute(
                text("GRANT ecotrack_schema_owner TO ecotrack_migrator")
            )
            connection.execute(
                text("GRANT USAGE, CREATE ON SCHEMA public TO ecotrack_schema_owner")
            )
            connection.execute(
                text("GRANT REFERENCES ON TABLE users TO ecotrack_schema_owner")
            )
            connection.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE ON alembic_version "
                    "TO ecotrack_schema_owner"
                )
            )
            connection.execute(
                text("GRANT SELECT, INSERT ON users TO ecotrack_runtime")
            )
            connection.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE, DELETE "
                    "ON auth_sessions TO ecotrack_runtime"
                )
            )
            connection.execute(
                text("GRANT SELECT ON emission_factors TO ecotrack_runtime")
            )
            connection.execute(
                text(
                    "GRANT SELECT, INSERT ON carbon_assessments "
                    "TO ecotrack_runtime"
                )
            )
            connection.execute(
                text(
                    "GRANT SELECT, INSERT, DELETE ON chat_messages "
                    "TO ecotrack_runtime"
                )
            )
            connection.execute(
                text(
                    "GRANT SELECT, INSERT, UPDATE ON households, "
                    "household_memberships, household_invitations "
                    "TO ecotrack_runtime"
                )
            )
            connection.execute(
                text(
                    "GRANT INSERT ON household_audit_events TO ecotrack_runtime"
                )
            )

        runtime_url = (
            f"postgresql+psycopg://ecotrack_runtime@{host}:{int(port)}/{database_name}"
        )
        migrator_url = (
            f"postgresql+psycopg://ecotrack_migrator@{host}:{int(port)}/{database_name}"
        )
        runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
        event.listen(runtime_engine, "connect", _verify_runtime_role)
        migrator_engine = create_engine(migrator_url, pool_pre_ping=True)
        yield {
            "admin_engine": admin_engine,
            "runtime_engine": runtime_engine,
            "migrator_engine": migrator_engine,
            "database_name": database_name,
            "runtime_url": runtime_url,
        }
    finally:
        for engine in (runtime_engine, migrator_engine, admin_engine):
            if engine is not None:
                engine.dispose()
        if container_id:
            running = _docker(["inspect", container_id])
            if running.returncode == 0:
                stopped = _docker(["stop", "--time", "5", container_id], timeout=15)
                if stopped.returncode != 0:
                    removed = _docker(["rm", "--force", container_id], timeout=15)
                    if removed.returncode != 0:
                        raise RuntimeError("Could not clean up disposable PostgreSQL container")


def test_runtime_role_is_least_privilege_and_supports_required_crud(
    isolated_postgres_for_roles,
):
    admin = isolated_postgres_for_roles["admin_engine"]
    runtime = isolated_postgres_for_roles["runtime_engine"]
    now = datetime(2026, 12, 4, tzinfo=timezone.utc)

    with runtime.connect() as connection:
        flags = connection.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, "
                "rolinherit, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert flags == (False, False, False, False, False, False)
        assert connection.execute(
            text(
                "SELECT pg_has_role(current_user, 'ecotrack_schema_owner', 'MEMBER'), "
                "pg_has_role(current_user, 'ecotrack_migrator', 'MEMBER')"
            )
        ).one() == (False, False)
        assert connection.execute(
            text(
                "SELECT count(*) FROM pg_auth_members "
                "WHERE member = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
            )
        ).scalar_one() == 0
        assert connection.execute(
            text(
                "SELECT count(*) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') "
                "AND c.relkind = 'S' "
                "AND (has_sequence_privilege(current_user, c.oid, 'USAGE') "
                "OR has_sequence_privilege(current_user, c.oid, 'SELECT') "
                "OR has_sequence_privilege(current_user, c.oid, 'UPDATE'))"
            )
        ).scalar_one() == 0
        owner = connection.execute(
            text(
                "SELECT pg_get_userbyid(relowner) FROM pg_class "
                "WHERE oid = 'household_audit_events'::regclass"
            )
        ).scalar_one()
        assert owner != "ecotrack_runtime"
        assert connection.execute(
            text(
                "SELECT pg_get_userbyid(datdba) FROM pg_database "
                "WHERE datname = current_database()"
            )
        ).scalar_one() != "ecotrack_runtime"
        assert connection.execute(
            text(
                "SELECT count(*) FROM pg_namespace "
                "WHERE nspname NOT IN ('pg_catalog', 'information_schema') "
                "AND nspowner = (SELECT oid FROM pg_roles WHERE rolname = current_user)"
            )
        ).scalar_one() == 0
        assert connection.execute(
            text(
                "SELECT has_database_privilege(current_user, current_database(), 'CREATE'), "
                "has_database_privilege(current_user, current_database(), 'TEMPORARY'), "
                "has_schema_privilege(current_user, 'public', 'USAGE'), "
                "has_schema_privilege(current_user, 'public', 'CREATE')"
            )
        ).one() == (False, False, True, False)
        assert connection.execute(
            text(
                "SELECT count(*) FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "JOIN pg_roles r ON r.oid = c.relowner "
                "WHERE n.nspname = 'public' AND r.rolname = current_user "
                "AND c.relkind IN ('r', 'p', 'S', 'v', 'm', 'f')"
            )
        ).scalar_one() == 0

    with runtime.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(text("CREATE TABLE public.runtime_forbidden (id integer)"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text("CREATE TEMP TABLE runtime_temp_forbidden (id integer)")
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text("ALTER TABLE users ADD COLUMN runtime_forbidden integer")
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text("SET ROLE ecotrack_schema_owner")
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("SET ROLE ecotrack_migrator"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("SET SESSION AUTHORIZATION ecotrack_db_admin"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("SELECT version_num FROM alembic_version"))
        connection.rollback()

    with admin.begin() as connection:
        connection.execute(
            text(
                "INSERT INTO emission_factors "
                "(id, factor_code, version, domain, factor_value, activity_unit, "
                "emissions_unit, geography, reference_period, valid_from, valid_to, "
                "source_name, source_url, source_version, methodology, is_current) "
                "VALUES (gen_random_uuid(), 'test_factor', '1', 'electricity', 0.1, "
                "'kWh', 'kgCO2', 'test', 'test', NULL, NULL, 'test', "
                "'https://example.test', '1', 'test', true)"
            )
        )

    with Session(runtime) as session:
        user = User(
            full_name="Runtime Test User",
            email=f"{uuid.uuid4()}@example.test",
            password_hash="test-hash",
            is_active=True,
        )
        session.add(user)
        session.flush()

        auth_session = AuthSession(
            session_token_hash=uuid.uuid4().hex * 2,
            user_id=user.id,
            csrf_token_hash=uuid.uuid4().hex * 2,
            expires_at=now,
            created_at=now,
        )
        session.add(auth_session)
        session.flush()
        auth_session.csrf_token_hash = uuid.uuid4().hex * 2

        assessment = CarbonAssessment(
            user_id=user.id,
            period_start=date(2026, 1, 1),
            period_end=date(2026, 1, 31),
            activity_data=[],
            domain_results={},
            total_kg_co2=None,
            coverage_status="unavailable",
        )
        chat_message = ChatMessage(
            user_id=user.id,
            role="user",
            content="Runtime privilege test",
        )
        household = Household(
            name="Runtime Test Household",
            is_active=True,
            created_by_user_id=user.id,
            created_at=now,
            updated_at=now,
        )
        session.add_all([assessment, chat_message, household])
        session.flush()

        membership = HouseholdMembership(
            household_id=household.id,
            user_id=user.id,
            role="owner",
            status="active",
            joined_at=now,
        )
        invitation = HouseholdInvitation(
            household_id=household.id,
            invited_user_id=user.id,
            role="member",
            status="pending",
            invited_by_user_id=user.id,
            expires_at=now + timedelta(days=7),
            created_at=now,
            updated_at=now,
        )
        session.add_all([membership, invitation])
        session.flush()
        household.name = "Updated Runtime Test Household"
        invitation.status = "rejected"
        invitation.rejected_at = now

        audit = HouseholdAuditEvent(
            household_id=household.id,
            actor_user_id=user.id,
            event_type="household_updated",
            audit_metadata={"changes": {"country_code": {"old": None, "new": "IN"}}},
            created_at=now,
        )
        session.add(audit)
        session.flush()
        audit_id = audit.id
        session.commit()

        assert session.get(User, user.id) is not None
        assert session.get(CarbonAssessment, assessment.id) is not None
        assert session.query(EmissionFactor).filter_by(factor_code="test_factor").one()
        chat_id = chat_message.id
        session.delete(auth_session)
        session.delete(chat_message)
        session.commit()
        assert session.get(ChatMessage, chat_id) is None

    with admin.connect() as connection:
        assert connection.execute(
            text("SELECT count(*) FROM household_audit_events WHERE id = :audit_id"),
            {"audit_id": audit_id},
        ).scalar_one() == 1

    with runtime.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(
                text(
                    "UPDATE household_audit_events SET event_type = 'household_created' "
                    "WHERE id = :audit_id"
                ),
                {"audit_id": audit_id},
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text("DELETE FROM household_audit_events WHERE id = :audit_id"),
                {"audit_id": audit_id},
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("TRUNCATE household_audit_events"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text(
                    "ALTER TABLE household_audit_events DISABLE TRIGGER "
                    "trg_household_audit_no_update"
                )
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(
                text("SELECT count(*) FROM household_audit_events WHERE id = :audit_id"),
                {"audit_id": audit_id},
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("SET SESSION session_replication_role = replica"))
        connection.rollback()


def test_runtime_privilege_matrix_is_exact(isolated_postgres_for_roles):
    admin = isolated_postgres_for_roles["admin_engine"]
    expected_privileges = {
        "users": {"SELECT", "INSERT"},
        "auth_sessions": {"SELECT", "INSERT", "UPDATE", "DELETE"},
        "emission_factors": {"SELECT"},
        "carbon_assessments": {"SELECT", "INSERT"},
        "chat_messages": {"SELECT", "INSERT", "DELETE"},
        "households": {"SELECT", "INSERT", "UPDATE"},
        "household_memberships": {"SELECT", "INSERT", "UPDATE"},
        "household_invitations": {"SELECT", "INSERT", "UPDATE"},
        "household_audit_events": {"INSERT"},
        "alembic_version": set(),
    }
    all_privileges = (
        "SELECT",
        "INSERT",
        "UPDATE",
        "DELETE",
        "TRUNCATE",
        "REFERENCES",
        "TRIGGER",
    )
    with admin.connect() as connection:
        for table_name, allowed_privileges in expected_privileges.items():
            for privilege in all_privileges:
                actual = connection.execute(
                    text(
                        "SELECT has_table_privilege("
                        "'ecotrack_runtime', :table_name, :privilege)"
                    ),
                    {
                        "table_name": f"public.{table_name}",
                        "privilege": privilege,
                    },
                ).scalar_one()
                assert actual is (privilege in allowed_privileges), (
                    table_name,
                    privilege,
                )

    with Session(isolated_postgres_for_roles["runtime_engine"]) as session:
        assert household_schema_available(session)


def test_runtime_connection_rejects_audit_table_ownership(
    isolated_postgres_for_roles,
):
    admin = isolated_postgres_for_roles["admin_engine"]
    runtime_url = isolated_postgres_for_roles["runtime_url"]
    with admin.begin() as connection:
        connection.execute(
            text("GRANT CREATE ON SCHEMA public TO ecotrack_runtime")
        )
        connection.execute(
            text(
                "ALTER TABLE household_audit_events OWNER TO ecotrack_runtime"
            )
        )
        connection.execute(
            text("REVOKE CREATE ON SCHEMA public FROM ecotrack_runtime")
        )

    invalid_runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
    event.listen(invalid_runtime_engine, "connect", _verify_runtime_role)
    try:
        with pytest.raises(RuntimeDatabaseRoleError, match="least-privileged"):
            invalid_runtime_engine.connect()
    finally:
        invalid_runtime_engine.dispose()
        with admin.begin() as connection:
            connection.execute(
                text(
                    "ALTER TABLE household_audit_events OWNER TO ecotrack_db_admin"
                )
            )
            connection.execute(
                text("GRANT INSERT ON household_audit_events TO ecotrack_runtime")
            )


def test_runtime_connection_rejects_database_ownership(
    isolated_postgres_for_roles,
):
    admin = isolated_postgres_for_roles["admin_engine"]
    runtime_url = isolated_postgres_for_roles["runtime_url"]
    database_name = isolated_postgres_for_roles["database_name"]
    with admin.connect().execution_options(isolation_level="AUTOCOMMIT") as connection:
        connection.exec_driver_sql(
            f'GRANT CREATE ON DATABASE "{database_name}" TO ecotrack_runtime'
        )
        connection.exec_driver_sql(
            f'ALTER DATABASE "{database_name}" OWNER TO ecotrack_runtime'
        )

    invalid_runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
    event.listen(invalid_runtime_engine, "connect", _verify_runtime_role)
    try:
        with pytest.raises(RuntimeDatabaseRoleError, match="least-privileged"):
            invalid_runtime_engine.connect()
    finally:
        invalid_runtime_engine.dispose()
        with admin.connect().execution_options(
            isolation_level="AUTOCOMMIT"
        ) as connection:
            connection.exec_driver_sql(
                f'ALTER DATABASE "{database_name}" OWNER TO ecotrack_db_admin'
            )
            connection.exec_driver_sql(
                f'REVOKE CREATE ON DATABASE "{database_name}" FROM ecotrack_runtime'
            )
            connection.exec_driver_sql(
                f'GRANT CONNECT ON DATABASE "{database_name}" TO ecotrack_runtime'
            )


def test_runtime_connection_rejects_schema_ownership(
    isolated_postgres_for_roles,
):
    admin = isolated_postgres_for_roles["admin_engine"]
    runtime_url = isolated_postgres_for_roles["runtime_url"]
    schema_name = f"runtime_owner_probe_{uuid.uuid4().hex}"
    with admin.begin() as connection:
        connection.execute(
            text(
                f'CREATE SCHEMA "{schema_name}" AUTHORIZATION ecotrack_runtime'
            )
        )

    invalid_runtime_engine = create_engine(runtime_url, pool_pre_ping=True)
    event.listen(invalid_runtime_engine, "connect", _verify_runtime_role)
    try:
        with pytest.raises(RuntimeDatabaseRoleError, match="least-privileged"):
            invalid_runtime_engine.connect()
    finally:
        invalid_runtime_engine.dispose()
        with admin.begin() as connection:
            connection.execute(text(f'DROP SCHEMA "{schema_name}"'))


def test_migrator_can_assume_schema_owner_but_cannot_escalate(
    isolated_postgres_for_roles,
):
    migrator = isolated_postgres_for_roles["migrator_engine"]
    with migrator.connect() as connection:
        flags = connection.execute(
            text(
                "SELECT rolsuper, rolcreatedb, rolcreaterole, rolreplication, "
                "rolinherit, rolbypassrls "
                "FROM pg_roles WHERE rolname = current_user"
            )
        ).one()
        assert flags == (False, False, False, False, False, False)
        assert connection.execute(
            text(
                "SELECT pg_has_role(current_user, 'ecotrack_schema_owner', 'MEMBER')"
            )
        ).scalar_one() is True

    with isolated_postgres_for_roles["admin_engine"].connect() as connection:
        assert connection.execute(
            text(
                "SELECT has_table_privilege("
                "'ecotrack_migrator', 'public.users', 'SELECT')"
            )
        ).scalar_one() is False
        assert connection.execute(
            text(
                "SELECT count(*) FROM pg_auth_members "
                "WHERE member = (SELECT oid FROM pg_roles "
                "WHERE rolname = 'ecotrack_schema_owner')"
            )
        ).scalar_one() == 0

    with migrator.connect() as connection:
        with pytest.raises(DBAPIError):
            connection.execute(
                text("CREATE TABLE public.migrator_without_role (id integer)")
            )
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("CREATE ROLE migrator_escalation"))
        connection.rollback()
        with pytest.raises(DBAPIError):
            connection.execute(text("CREATE DATABASE migrator_escalation"))
        connection.rollback()

        connection.execute(text("SET ROLE ecotrack_schema_owner"))
        assert connection.execute(text("SELECT current_user")).scalar_one() == (
            "ecotrack_schema_owner"
        )
        connection.execute(
            text(
                "CREATE TABLE public.migration_probe "
                "(user_id uuid REFERENCES users(id))"
            )
        )
        connection.execute(text("DROP TABLE public.migration_probe"))
        connection.execute(
            text(
                "INSERT INTO alembic_version (version_num) VALUES ('role-test')"
            )
        )
        connection.execute(
            text("UPDATE alembic_version SET version_num = 'role-test-updated'")
        )
        connection.rollback()


def test_application_connection_guard_accepts_only_runtime_role(
    isolated_postgres_for_roles,
):
    runtime = create_engine(isolated_postgres_for_roles["runtime_engine"].url)
    migrator = create_engine(isolated_postgres_for_roles["migrator_engine"].url)
    event.listen(runtime, "connect", _verify_runtime_role)
    event.listen(migrator, "connect", _verify_runtime_role)
    try:
        with runtime.connect():
            pass
        with pytest.raises(RuntimeError, match="ecotrack_runtime role"):
            with migrator.connect():
                pass
    finally:
        runtime.dispose()
        migrator.dispose()
