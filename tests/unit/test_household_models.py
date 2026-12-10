import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import inspect
from sqlalchemy.exc import IntegrityError

from app.database.base import Base
from app.models.household import (
    Household,
    HouseholdAuditEvent,
    HouseholdInvitation,
    HouseholdMembership,
)
from app.models.user import User


PASSWORD_HASH = "not-a-real-password-hash"


def create_user(db_session, email):
    now = datetime.now(timezone.utc)
    user = User(
        full_name="Household User",
        email=email,
        password_hash=PASSWORD_HASH,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db_session.add(user)
    db_session.flush()
    return user


def create_household(db_session, owner, name="Greenwood Household"):
    now = datetime.now(timezone.utc)
    household = Household(
        name=name,
        region="Karnataka",
        country_code="IN",
        is_active=True,
        created_by_user_id=owner.id,
        created_at=now,
        updated_at=now,
    )
    db_session.add(household)
    db_session.flush()
    return household


def create_active_owner(db_session, household, owner):
    now = datetime.now(timezone.utc)
    membership = HouseholdMembership(
        household_id=household.id,
        user_id=owner.id,
        role="owner",
        status="active",
        invited_by_user_id=None,
        joined_at=now,
        revoked_at=None,
        created_at=now,
        updated_at=now,
    )
    db_session.add(membership)
    db_session.flush()
    return membership


def test_household_models_are_registered_and_required_columns_are_not_nullable(db_engine):
    table_names = set(Base.metadata.tables)
    assert {
        "households",
        "household_memberships",
        "household_invitations",
        "household_audit_events",
    }.issubset(table_names)

    households = inspect(db_engine).get_columns("households")
    memberships = inspect(db_engine).get_columns("household_memberships")
    invitations = inspect(db_engine).get_columns("household_invitations")
    audit_events = inspect(db_engine).get_columns("household_audit_events")

    assert not any(column["name"] == "name" and column["nullable"] for column in households)
    assert not any(column["name"] == "role" and column["nullable"] for column in memberships)
    assert not any(column["name"] == "status" and column["nullable"] for column in memberships)
    assert not any(column["name"] == "joined_at" and column["nullable"] for column in memberships)
    assert not any(column["name"] == "role" and column["nullable"] for column in invitations)
    assert not any(column["name"] == "status" and column["nullable"] for column in invitations)
    assert not any(column["name"] == "event_type" and column["nullable"] for column in audit_events)


def test_household_name_country_and_owner_are_database_valid(db_session):
    owner = create_user(db_session, "household-owner@example.com")
    household = create_household(db_session, owner)
    create_active_owner(db_session, household, owner)

    with pytest.raises(IntegrityError):
        bad = Household(
            name=" ",
            region=None,
            country_code="IN",
            is_active=True,
            created_by_user_id=owner.id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db_session.add(bad)
        db_session.flush()
    db_session.rollback()


def test_household_lowercase_country_code_is_rejected(db_session):
    owner = create_user(db_session, "country-owner@example.com")

    with pytest.raises(IntegrityError):
        household = Household(
            name="Greenwood",
            region=None,
            country_code="in",
            is_active=True,
            created_by_user_id=owner.id,
            created_at=datetime.now(timezone.utc),
            updated_at=datetime.now(timezone.utc),
        )
        db_session.add(household)
        db_session.flush()
    db_session.rollback()


def test_active_owner_and_active_membership_uniqueness(db_session):
    owner = create_user(db_session, "owner-unique@example.com")
    second_user = create_user(db_session, "second-owner-unique@example.com")
    household = create_household(db_session, owner)
    create_active_owner(db_session, household, owner)

    with pytest.raises(IntegrityError):
        second_owner = create_active_owner(db_session, household, second_user)
        db_session.add(second_owner)
        db_session.flush()
    db_session.rollback()


def test_revoked_membership_requires_joined_and_ordered_revoke_timestamp(db_session):
    owner = create_user(db_session, "membership-time@example.com")
    household = create_household(db_session, owner)

    now = datetime.now(timezone.utc)
    revoked = HouseholdMembership(
        household_id=household.id,
        user_id=owner.id,
        role="member",
        status="revoked",
        invited_by_user_id=None,
        joined_at=now,
        revoked_at=now - timedelta(seconds=1),
        created_at=now,
        updated_at=now,
    )
    db_session.add(revoked)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_invitation_terminal_timestamp_constraints(db_session):
    owner = create_user(db_session, "invitation-owner@example.com")
    recipient = create_user(db_session, "invitation-recipient@example.com")
    household = create_household(db_session, owner)
    now = datetime.now(timezone.utc)

    rejected = HouseholdInvitation(
        household_id=household.id,
        invited_user_id=recipient.id,
        role="member",
        status="rejected",
        invited_by_user_id=owner.id,
        expires_at=now + timedelta(days=7),
        accepted_at=None,
        rejected_at=None,
        revoked_at=None,
        created_at=now,
        updated_at=now,
    )
    db_session.add(rejected)
    with pytest.raises(IntegrityError):
        db_session.flush()
    db_session.rollback()


def test_audit_event_type_and_household_metadata_support(db_session):
    owner = create_user(db_session, "audit-owner@example.com")
    household = create_household(db_session, owner)
    now = datetime.now(timezone.utc)

    audit = HouseholdAuditEvent(
        household_id=household.id,
        actor_user_id=owner.id,
        target_user_id=None,
        membership_id=None,
        invitation_id=None,
        event_type="household_updated",
        old_role=None,
        new_role=None,
        audit_metadata={"name": {"old": "Greenwood Household", "new": "Greenwood Home"}},
        created_at=now,
    )
    db_session.add(audit)
    db_session.flush()
    assert audit.audit_metadata["name"]["new"] == "Greenwood Home"

    invalid = HouseholdAuditEvent(
        household_id=household.id,
        actor_user_id=owner.id,
        target_user_id=None,
        membership_id=None,
        invitation_id=None,
        event_type="invented_event",
        old_role=None,
        new_role=None,
        audit_metadata=None,
        created_at=now,
    )
    db_session.add(invalid)
    with pytest.raises(IntegrityError):
        db_session.flush()


def test_household_audit_composite_foreign_keys_exist(db_engine):
    auditor = inspect(db_engine)
    constrained_columns = {
        tuple(fk["constrained_columns"])
        for fk in auditor.get_foreign_keys("household_audit_events")
    }
    assert ("household_id", "membership_id") in constrained_columns
    assert ("household_id", "invitation_id") in constrained_columns
