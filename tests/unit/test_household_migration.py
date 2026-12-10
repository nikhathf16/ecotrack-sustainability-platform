import json
import os
import shutil
import subprocess
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from pathlib import Path

import pytest
from alembic import command
from alembic.autogenerate import compare_metadata
from alembic.config import Config
from alembic.migration import MigrationContext
from sqlalchemy import create_engine, make_url, text
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session

from app.config import get_settings
from app.models import Base
from app.schemas.household import MembershipUpdate
from app.services.household_service import (
    HouseholdOperationError,
    _database_now,
    accept_invitation,
    revoke_invitation,
    transfer_ownership,
    update_membership,
)


POSTGRES_IMAGE = "postgres:16-alpine"
POSTGRES_OPT_IN = "ECO_TRACK_RUN_ISOLATED_POSTGRES_MIGRATIONS"
HOUSEHOLD_TABLES = {
    "households",
    "household_memberships",
    "household_invitations",
    "household_audit_events",
}


def _run_docker(args, *, timeout=20):
    return subprocess.run(
        ["docker", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
    )


def _database_identity(database_url):
    url = make_url(database_url)
    return (
        url.drivername.split("+", maxsplit=1)[0],
        (url.host or "").lower(),
        url.port,
        url.database,
    )


def _assert_constraint(error, expected_name):
    original = error.value.orig
    assert getattr(getattr(original, "diag", None), "constraint_name", None) == expected_name


@pytest.fixture
def isolated_postgres_database():
    if os.getenv(POSTGRES_OPT_IN) != "1":
        pytest.skip(
            f"Set {POSTGRES_OPT_IN}=1 to opt in to disposable PostgreSQL migration tests"
        )

    original_database_url_present = "DATABASE_URL" in os.environ
    original_database_url = os.environ.get("DATABASE_URL")
    original_migration_url_present = "MIGRATION_DATABASE_URL" in os.environ
    original_migration_url = os.environ.get("MIGRATION_DATABASE_URL")
    if not original_database_url_present or not original_database_url:
        pytest.skip("DATABASE_URL is unavailable; cannot compare against application configuration")

    original_settings = get_settings()
    app_database_url = original_settings.database_url
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("Docker CLI is unavailable; disposable PostgreSQL tests were not run")

    daemon = _run_docker(["info", "--format", "{{.ServerVersion}}"])
    if daemon.returncode != 0:
        pytest.skip("Docker daemon is unavailable; disposable PostgreSQL tests were not run")

    image = _run_docker(["image", "inspect", POSTGRES_IMAGE, "--format", "{{.Id}}"])
    if image.returncode != 0:
        pytest.skip(
            f"{POSTGRES_IMAGE} is not available locally; image pulling is disabled for this test"
        )

    token = uuid.uuid4().hex
    container_name = f"ecotrack-household-migration-{token}"
    database_name = f"ecotrack_test_{token}"
    database_user = f"ecotrack_test_{token}"
    container_id = None
    database_url = None
    migration_url_overridden = False
    settings_overridden = False

    try:
        created = _run_docker(
            [
                "run",
                "--detach",
                "--rm",
                "--name",
                container_name,
                "--label",
                "ecotrack.disposable-household-migration-test=true",
                "--publish",
                "127.0.0.1::5432",
                "--tmpfs",
                "/var/lib/postgresql/data:rw,noexec,nosuid,nodev,size=536870912",
                "--env",
                f"POSTGRES_DB={database_name}",
                "--env",
                f"POSTGRES_USER={database_user}",
                "--env",
                "POSTGRES_HOST_AUTH_METHOD=trust",
                POSTGRES_IMAGE,
            ],
            timeout=60,
        )
        if created.returncode != 0:
            pytest.skip(
                "Could not start the disposable PostgreSQL container: "
                f"{created.stderr.strip() or created.stdout.strip()}"
            )
        container_id = created.stdout.strip()

        deadline = time.monotonic() + 45
        while time.monotonic() < deadline:
            ready = _run_docker(
                ["exec", container_id, "pg_isready", "-U", database_user, "-d", database_name]
            )
            if ready.returncode == 0:
                break
            time.sleep(1)
        else:
            pytest.skip("Disposable PostgreSQL container did not become ready in 45 seconds")

        inspected = _run_docker(["inspect", container_id])
        if inspected.returncode != 0:
            pytest.skip("Could not verify the disposable PostgreSQL container identity")
        container_info = json.loads(inspected.stdout)[0]
        labels = container_info["Config"].get("Labels") or {}
        if (
            container_info["Id"] != container_id
            or container_info["Name"] != f"/{container_name}"
            or container_info["Config"]["Image"] != POSTGRES_IMAGE
            or not container_info["State"]["Running"]
            or container_info["Mounts"]
            or "/var/lib/postgresql/data"
            not in (container_info["HostConfig"].get("Tmpfs") or {})
            or labels.get("ecotrack.disposable-household-migration-test") != "true"
        ):
            pytest.skip("PostgreSQL container identity was not demonstrably disposable")

        published = _run_docker(["port", container_id, "5432/tcp"])
        if published.returncode != 0:
            pytest.skip("Could not verify the disposable PostgreSQL port mapping")
        mapping = published.stdout.strip().splitlines()[0]
        host, port_text = mapping.rsplit(":", maxsplit=1)
        if host not in {"127.0.0.1", "localhost"}:
            pytest.skip("Disposable PostgreSQL is not bound exclusively to loopback")
        database_url = (
            f"postgresql+psycopg://{database_user}@{host}:{int(port_text)}/{database_name}"
        )

        if _database_identity(database_url) == _database_identity(app_database_url):
            pytest.skip("Disposable database identity matches the application database")
        if _database_identity(database_url) == _database_identity(original_database_url):
            pytest.skip("Disposable database identity matches DATABASE_URL")

        identity_engine = create_engine(database_url, pool_pre_ping=True)
        try:
            deadline = time.monotonic() + 45
            while True:
                try:
                    with identity_engine.connect() as connection:
                        actual_database, actual_user, server_port = connection.execute(
                            text(
                                "SELECT current_database(), current_user, inet_server_port()"
                            )
                        ).one()
                    break
                except OperationalError:
                    if time.monotonic() >= deadline:
                        pytest.skip(
                            "Disposable PostgreSQL container did not accept loopback connections"
                        )
                    time.sleep(1)
            if (
                actual_database != database_name
                or actual_user != database_user
                or server_port != 5432
            ):
                pytest.skip("Connected PostgreSQL identity does not match the disposable target")
        finally:
            identity_engine.dispose()

        with create_engine(database_url).begin() as connection:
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
                text("GRANT ecotrack_schema_owner TO ecotrack_migrator")
            )
            connection.execute(
                text("GRANT USAGE, CREATE ON SCHEMA public TO ecotrack_schema_owner")
            )

        migration_url = make_url(database_url).set(
            username="ecotrack_migrator",
            password=None,
        ).render_as_string(hide_password=False)
        os.environ["MIGRATION_DATABASE_URL"] = migration_url
        migration_url_overridden = True
        os.environ["DATABASE_URL"] = database_url
        get_settings.cache_clear()
        settings_overridden = True
        if get_settings().database_url != database_url:
            pytest.fail("Application settings did not resolve to the verified disposable database")

        project_root = Path(__file__).resolve().parents[2]
        config = Config(str(project_root / "alembic.ini"))
        command.upgrade(config, "head")
        yield {
            "config": config,
            "database_url": database_url,
            "database_name": database_name,
            "database_user": database_user,
        }
    finally:
        try:
            if migration_url_overridden:
                if original_migration_url_present:
                    os.environ["MIGRATION_DATABASE_URL"] = original_migration_url
                else:
                    os.environ.pop("MIGRATION_DATABASE_URL", None)
            if settings_overridden:
                if original_database_url_present:
                    os.environ["DATABASE_URL"] = original_database_url
                else:
                    os.environ.pop("DATABASE_URL", None)
                get_settings.cache_clear()
                restored_settings = get_settings()
                if restored_settings.database_url != app_database_url:
                    raise RuntimeError(
                        "Application settings were not restored after migration test"
                    )
        finally:
            target = container_id or container_name
            if target:
                existing = _run_docker(["inspect", target])
                if existing.returncode == 0:
                    stopped = _run_docker(["stop", "--time", "5", target], timeout=15)
                    if stopped.returncode != 0:
                        removed = _run_docker(["rm", "--force", target], timeout=15)
                        if removed.returncode != 0:
                            raise RuntimeError(
                                "Failed to clean up disposable PostgreSQL container: "
                                f"{removed.stderr.strip() or removed.stdout.strip()}"
                            )


def _insert_user(connection, user_id, email):
    connection.execute(
        text(
            "INSERT INTO users "
            "(id, full_name, email, password_hash, is_active, created_at, updated_at) "
            "VALUES (:id, 'Migration Test User', :email, 'test-hash', true, now(), now())"
        ),
        {"id": user_id, "email": email},
    )


def _insert_household(connection, household_id, creator_id, name):
    connection.execute(
        text(
            "INSERT INTO households "
            "(id, name, region, country_code, is_active, created_by_user_id, created_at, updated_at) "
            "VALUES (:id, :name, 'Karnataka', 'IN', true, :creator_id, now(), now())"
        ),
        {"id": household_id, "name": name, "creator_id": creator_id},
    )


def _insert_audit_event(connection, event_id, household_id, actor_id, *, membership_id=None, invitation_id=None):
    connection.execute(
        text(
            "INSERT INTO household_audit_events "
            "(id, household_id, actor_user_id, target_user_id, membership_id, invitation_id, "
            "event_type, old_role, new_role, metadata, created_at) "
            "VALUES (:id, :household_id, :actor_id, NULL, :membership_id, :invitation_id, "
            "'household_updated', NULL, NULL, '{}'::jsonb, now())"
        ),
        {
            "id": event_id,
            "household_id": household_id,
            "actor_id": actor_id,
            "membership_id": membership_id,
            "invitation_id": invitation_id,
        },
    )


def test_household_migration_upgrade_constraints_and_isolated_downgrade(
    isolated_postgres_database,
):
    database_url = isolated_postgres_database["database_url"]
    config = isolated_postgres_database["config"]
    engine = create_engine(database_url)
    owner_id = uuid.uuid4()
    household_id = uuid.uuid4()
    audit_id = uuid.uuid4()

    try:
        with engine.begin() as connection:
            _insert_user(connection, owner_id, f"{uuid.uuid4()}@example.com")
            _insert_household(connection, household_id, owner_id, "Migration Household")
            connection.execute(
                text(
                    "INSERT INTO household_memberships "
                    "(id, household_id, user_id, role, status, invited_by_user_id, "
                    "joined_at, revoked_at, created_at, updated_at) "
                    "VALUES (:id, :household_id, :user_id, 'owner', 'active', NULL, "
                    "now(), NULL, now(), now())"
                ),
                {
                    "id": uuid.uuid4(),
                    "household_id": household_id,
                    "user_id": owner_id,
                },
            )
            _insert_audit_event(connection, audit_id, household_id, owner_id)

            present = {
                row[0]
                for row in connection.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            assert HOUSEHOLD_TABLES.issubset(present)
            assert "users" in present

            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(
                        text(
                            "UPDATE household_audit_events "
                            "SET event_type = 'household_created' WHERE id = :id"
                        ),
                        {"id": audit_id},
                    )
            with pytest.raises(DBAPIError):
                with connection.begin_nested():
                    connection.execute(
                        text("DELETE FROM household_audit_events WHERE id = :id"),
                        {"id": audit_id},
                    )
    finally:
        engine.dispose()

    command.downgrade(config, "20261204_0004")
    engine = create_engine(database_url)
    try:
        with engine.connect() as connection:
            remaining = {
                row[0]
                for row in connection.execute(
                    text(
                        "SELECT table_name FROM information_schema.tables "
                        "WHERE table_schema = 'public'"
                    )
                )
            }
            assert not HOUSEHOLD_TABLES.intersection(remaining)
            assert "users" in remaining
            trigger_count = connection.execute(
                text(
                    "SELECT count(*) FROM pg_trigger "
                    "WHERE tgname IN ('trg_household_audit_no_update', "
                    "'trg_household_audit_no_delete')"
                )
            ).scalar()
            assert trigger_count == 0
            function_count = connection.execute(
                text(
                    "SELECT count(*) FROM pg_proc "
                    "WHERE proname = 'ecotrack_reject_household_audit_mutation'"
                )
            ).scalar()
            assert function_count == 0
    finally:
        engine.dispose()


def test_active_owner_unique_index_rejects_a_second_distinct_user(
    isolated_postgres_database,
):
    engine = create_engine(isolated_postgres_database["database_url"])
    try:
        with engine.begin() as connection:
            owner_a = uuid.uuid4()
            owner_b = uuid.uuid4()
            household_id = uuid.uuid4()
            _insert_user(connection, owner_a, f"{uuid.uuid4()}@example.com")
            _insert_user(connection, owner_b, f"{uuid.uuid4()}@example.com")
            _insert_household(connection, household_id, owner_a, "Owner Index Household")
            for user_id in (owner_a, owner_b):
                with connection.begin_nested():
                    if user_id == owner_b:
                        with pytest.raises(DBAPIError) as error:
                            with connection.begin_nested():
                                connection.execute(
                                    text(
                                        "INSERT INTO household_memberships "
                                        "(id, household_id, user_id, role, status, invited_by_user_id, "
                                        "joined_at, revoked_at, created_at, updated_at) "
                                        "VALUES (:id, :household_id, :user_id, 'owner', 'active', NULL, "
                                        "now(), NULL, now(), now())"
                                    ),
                                    {
                                        "id": uuid.uuid4(),
                                        "household_id": household_id,
                                        "user_id": user_id,
                                    },
                                )
                        _assert_constraint(error, "uq_active_household_owner")
                    else:
                        connection.execute(
                            text(
                                "INSERT INTO household_memberships "
                                "(id, household_id, user_id, role, status, invited_by_user_id, "
                                "joined_at, revoked_at, created_at, updated_at) "
                                "VALUES (:id, :household_id, :user_id, 'owner', 'active', NULL, "
                                "now(), NULL, now(), now())"
                            ),
                            {
                                "id": uuid.uuid4(),
                                "household_id": household_id,
                                "user_id": user_id,
                            },
                        )
    finally:
        engine.dispose()


def test_audit_composite_foreign_keys_enforce_household_consistency(
    isolated_postgres_database,
):
    engine = create_engine(isolated_postgres_database["database_url"])
    try:
        with engine.begin() as connection:
            actor_id = uuid.uuid4()
            invitee_id = uuid.uuid4()
            household_a = uuid.uuid4()
            household_b = uuid.uuid4()
            membership_id = uuid.uuid4()
            invitation_id = uuid.uuid4()
            _insert_user(connection, actor_id, f"{uuid.uuid4()}@example.com")
            _insert_user(connection, invitee_id, f"{uuid.uuid4()}@example.com")
            _insert_household(connection, household_a, actor_id, "Composite Household A")
            _insert_household(connection, household_b, actor_id, "Composite Household B")
            connection.execute(
                text(
                    "INSERT INTO household_memberships "
                    "(id, household_id, user_id, role, status, invited_by_user_id, "
                    "joined_at, revoked_at, created_at, updated_at) "
                    "VALUES (:id, :household_id, :user_id, 'member', 'active', :actor_id, "
                    "now(), NULL, now(), now())"
                ),
                {
                    "id": membership_id,
                    "household_id": household_a,
                    "user_id": invitee_id,
                    "actor_id": actor_id,
                },
            )
            connection.execute(
                text(
                    "INSERT INTO household_invitations "
                    "(id, household_id, invited_user_id, role, status, invited_by_user_id, "
                    "expires_at, accepted_at, rejected_at, revoked_at, created_at, updated_at) "
                    "VALUES (:id, :household_id, :invitee_id, 'member', 'pending', :actor_id, "
                    "now() + interval '1 day', NULL, NULL, NULL, now(), now())"
                ),
                {
                    "id": invitation_id,
                    "household_id": household_a,
                    "invitee_id": invitee_id,
                    "actor_id": actor_id,
                },
            )

            with pytest.raises(DBAPIError) as membership_error:
                with connection.begin_nested():
                    _insert_audit_event(
                        connection,
                        uuid.uuid4(),
                        household_b,
                        actor_id,
                        membership_id=membership_id,
                    )
            _assert_constraint(membership_error, "fk_audit_membership_household")

            with pytest.raises(DBAPIError) as invitation_error:
                with connection.begin_nested():
                    _insert_audit_event(
                        connection,
                        uuid.uuid4(),
                        household_b,
                        actor_id,
                        invitation_id=invitation_id,
                    )
            _assert_constraint(invitation_error, "fk_audit_invitation_household")

            _insert_audit_event(
                connection,
                uuid.uuid4(),
                household_a,
                actor_id,
                membership_id=membership_id,
            )
            _insert_audit_event(
                connection,
                uuid.uuid4(),
                household_a,
                actor_id,
                invitation_id=invitation_id,
            )
    finally:
        engine.dispose()


def test_household_sqlalchemy_metadata_matches_applied_migration(
    isolated_postgres_database,
):
    engine = create_engine(isolated_postgres_database["database_url"])

    def include_household_object(obj, name, object_type, _reflected, _compare_to):
        if object_type == "table":
            return name in HOUSEHOLD_TABLES
        table = getattr(obj, "table", None)
        if table is None:
            return False
        if table.name not in HOUSEHOLD_TABLES:
            return False
        return name != "ck_households_name_length_sqlite" and name not in {
            "ck_households_name_trimmed_sqlite",
            "ck_households_country_code_sqlite",
        }

    try:
        with engine.connect() as connection:
            context = MigrationContext.configure(
                connection,
                opts={
                    "include_object": include_household_object,
                    "compare_type": True,
                    "compare_server_default": True,
                },
            )
            differences = compare_metadata(context, Base.metadata)
            assert differences == []
            assert context.get_current_revision() == "20261204_0005"
    finally:
        engine.dispose()


def test_postgres_serializes_invitation_role_and_ownership_changes(
    isolated_postgres_database,
):
    engine = create_engine(isolated_postgres_database["database_url"], pool_size=5)
    owner_id, recipient_id, target_a_id, target_b_id = (uuid.uuid4() for _ in range(4))
    household_id = uuid.uuid4()
    membership_ids = {
        user_id: uuid.uuid4()
        for user_id in (owner_id, target_a_id, target_b_id)
    }
    invitation_id = uuid.uuid4()

    try:
        with Session(engine) as db:
            first_database_time = _database_now(db)
            time.sleep(0.01)
            second_database_time = _database_now(db)
            assert second_database_time > first_database_time

        with engine.begin() as connection:
            for user_id in (owner_id, recipient_id, target_a_id, target_b_id):
                _insert_user(connection, user_id, f"{uuid.uuid4()}@example.com")
            _insert_household(connection, household_id, owner_id, "Concurrency Household")
            for user_id, role in (
                (owner_id, "owner"),
                (target_a_id, "member"),
                (target_b_id, "member"),
            ):
                connection.execute(
                    text(
                        "INSERT INTO household_memberships "
                        "(id, household_id, user_id, role, status, invited_by_user_id, "
                        "joined_at, revoked_at, created_at, updated_at) "
                        "VALUES (:id, :household_id, :user_id, :role, 'active', NULL, "
                        "now(), NULL, now(), now())"
                    ),
                    {
                        "id": membership_ids[user_id],
                        "household_id": household_id,
                        "user_id": user_id,
                        "role": role,
                    },
                )
            connection.execute(
                text(
                    "INSERT INTO household_invitations "
                    "(id, household_id, invited_user_id, role, status, invited_by_user_id, "
                    "expires_at, accepted_at, rejected_at, revoked_at, created_at, updated_at) "
                    "VALUES (:id, :household_id, :recipient_id, 'member', 'pending', :owner_id, "
                    "now() + interval '7 days', NULL, NULL, NULL, now(), now())"
                ),
                {
                    "id": invitation_id,
                    "household_id": household_id,
                    "recipient_id": recipient_id,
                    "owner_id": owner_id,
                },
            )

        def run_pair(actions):
            barrier = Barrier(len(actions))

            def invoke(action):
                barrier.wait(timeout=15)
                with Session(engine) as db:
                    try:
                        action(db)
                        return ("ok", None)
                    except HouseholdOperationError as error:
                        return ("error", error.status_code)

            with ThreadPoolExecutor(max_workers=len(actions)) as executor:
                return list(executor.map(invoke, actions))

        invitation_results = run_pair(
            [
                lambda db: accept_invitation(db, recipient_id, invitation_id),
                lambda db: revoke_invitation(db, owner_id, household_id, invitation_id),
            ]
        )
        assert sorted(result[0] for result in invitation_results) == ["error", "ok"]
        assert [result[1] for result in invitation_results if result[0] == "error"] == [409]

        with engine.connect() as connection:
            invitation_status = connection.execute(
                text("SELECT status FROM household_invitations WHERE id = :id"),
                {"id": invitation_id},
            ).scalar_one()
            recipient_memberships = connection.execute(
                text(
                    "SELECT count(*) FROM household_memberships "
                    "WHERE household_id = :household_id AND user_id = :recipient_id "
                    "AND status = 'active'"
                ),
                {"household_id": household_id, "recipient_id": recipient_id},
            ).scalar_one()
            terminal_audits = connection.execute(
                text(
                    "SELECT count(*) FROM household_audit_events "
                    "WHERE invitation_id = :id "
                    "AND event_type IN ('invitation_accepted', 'invitation_revoked')"
                ),
                {"id": invitation_id},
            ).scalar_one()
        assert invitation_status in {"accepted", "revoked"}
        assert recipient_memberships == (1 if invitation_status == "accepted" else 0)
        assert terminal_audits == 1

        role_results = run_pair(
            [
                lambda db: update_membership(
                    db,
                    owner_id,
                    household_id,
                    membership_ids[target_a_id],
                    MembershipUpdate(role="administrator"),
                ),
                lambda db: update_membership(
                    db,
                    owner_id,
                    household_id,
                    membership_ids[target_a_id],
                    MembershipUpdate(role="member"),
                ),
            ]
        )
        assert [result[0] for result in role_results] == ["ok", "ok"]

        transfer_results = run_pair(
            [
                lambda db: transfer_ownership(
                    db,
                    owner_id,
                    household_id,
                    membership_ids[target_a_id],
                ),
                lambda db: transfer_ownership(
                    db,
                    owner_id,
                    household_id,
                    membership_ids[target_b_id],
                ),
            ]
        )
        assert sorted(result[0] for result in transfer_results) == ["error", "ok"]
        assert [result[1] for result in transfer_results if result[0] == "error"] == [403]

        with engine.connect() as connection:
            active_owners = connection.execute(
                text(
                    "SELECT count(*) FROM household_memberships "
                    "WHERE household_id = :household_id AND role = 'owner' AND status = 'active'"
                ),
                {"household_id": household_id},
            ).scalar_one()
            transfer_audits = connection.execute(
                text(
                    "SELECT count(*) FROM household_audit_events "
                    "WHERE household_id = :household_id AND event_type = 'ownership_transferred'"
                ),
                {"household_id": household_id},
            ).scalar_one()
            role_audits = connection.execute(
                text(
                    "SELECT count(*) FROM household_audit_events "
                    "WHERE household_id = :household_id AND event_type = 'role_changed'"
                ),
                {"household_id": household_id},
            ).scalar_one()
        assert active_owners == 1
        assert transfer_audits == 1
        assert role_audits in {1, 2}
    finally:
        engine.dispose()
