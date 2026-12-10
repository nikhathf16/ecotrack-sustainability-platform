from datetime import datetime, timedelta, timezone
from uuid import UUID

import pytest
from redis.exceptions import ConnectionError as RedisConnectionError

from app.core.chat_rate_limit import clear_rate_limit
from app.core.security import hash_password
from app.database import dependencies as database_dependencies
from app.models.household import (
    Household,
    HouseholdAuditEvent,
    HouseholdInvitation,
    HouseholdMembership,
)
from app.models.user import User
from app.services import household_service


PASSWORD = "Sustainable1!"
INVITATION_LIMIT_KEY_PREFIX = "ecotrack:rate-limit:household-invitations:"


def get_csrf(client):
    response = client.get("/api/v1/auth/csrf")
    assert response.status_code == 200
    return response.json()["data"]["csrf_token"]


def register_user(client, email):
    response = client.post(
        "/api/v1/auth/register",
        json={"full_name": "Household User", "email": email, "password": PASSWORD},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 201
    return UUID(response.json()["data"]["id"])


def login_user(client, email):
    response = client.post(
        "/api/v1/auth/login",
        json={"email": email, "password": PASSWORD},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 200
    return get_csrf(client)


def add_user(db, email, full_name="Invited User"):
    user = User(
        full_name=full_name,
        email=email,
        password_hash=hash_password(PASSWORD),
        is_active=True,
    )
    db.add(user)
    db.commit()
    return user.id


def create_household(client, name="Greenwood Household", **extra):
    response = client.post(
        "/api/v1/households",
        json={"name": name, **extra},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    return response


def create_invitation(client, household_id, email, role="member"):
    response = client.post(
        f"/api/v1/households/{household_id}/invitations",
        json={"email": email, "role": role},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 202
    return response


def get_invitation(db, household_id, email):
    recipient = db.query(User).filter(User.email == email).one()
    return (
        db.query(HouseholdInvitation)
        .filter(
            HouseholdInvitation.household_id == household_id,
            HouseholdInvitation.invited_user_id == recipient.id,
        )
        .order_by(HouseholdInvitation.created_at.desc())
        .first()
    )


def audit_events(db, household_id):
    return (
        db.query(HouseholdAuditEvent)
        .filter(HouseholdAuditEvent.household_id == household_id)
        .order_by(HouseholdAuditEvent.created_at, HouseholdAuditEvent.id)
        .all()
    )


def expire_invitation(db, invitation_id):
    invitation = db.get(HouseholdInvitation, invitation_id)
    now = datetime.now(timezone.utc)
    invitation.created_at = now - timedelta(minutes=2)
    invitation.expires_at = now - timedelta(minutes=1)
    db.commit()
    return invitation.updated_at


def test_household_creation_trims_fields_and_audits_atomically(client):
    owner_id = register_user(client, "owner@example.com")

    response = create_household(
        client,
        "  Greenwood Household  ",
        region="  Karnataka  ",
        country_code="in",
    )

    assert response.status_code == 201
    household = response.json()["data"]
    assert household["name"] == "Greenwood Household"
    assert household["region"] == "Karnataka"
    assert household["country_code"] == "IN"
    assert household["current_user_role"] == "owner"

    db = database_dependencies.SessionLocal()
    try:
        household_id = UUID(household["id"])
        membership = (
            db.query(HouseholdMembership)
            .filter(HouseholdMembership.household_id == household_id)
            .one()
        )
        assert membership.user_id == owner_id
        assert membership.role == "owner"
        assert {
            event.event_type for event in audit_events(db, household_id)
        } == {"household_created", "membership_created"}
    finally:
        db.close()


@pytest.mark.parametrize(
    "payload",
    [
        {"name": "  "},
        {"name": "A"},
        {"name": "Greenwood", "country_code": "USA"},
        {"name": "Greenwood", "country_code": "ZZ"},
        {"name": "Greenwood", "country_code": "1N"},
    ],
)
def test_household_creation_rejects_invalid_names_and_country_codes(client, payload):
    register_user(client, "owner@example.com")

    response = client.post(
        "/api/v1/households",
        json=payload,
        headers={"X-CSRF-Token": get_csrf(client)},
    )

    assert response.status_code == 422


def test_household_lookup_is_membership_scoped(client):
    register_user(client, "owner@example.com")
    created = create_household(client)
    household_id = created.json()["data"]["id"]
    assert created.status_code == 201

    listed = client.get("/api/v1/households")
    detail = client.get(f"/api/v1/households/{household_id}")
    assert listed.status_code == 200
    assert [item["id"] for item in listed.json()["data"]] == [household_id]
    assert detail.status_code == 200

    db = database_dependencies.SessionLocal()
    try:
        outsider_id = add_user(db, "outsider@example.com")
        outsider_membership = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=outsider_id,
            role="member",
            status="revoked",
            joined_at=datetime.now(timezone.utc) - timedelta(days=2),
            revoked_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db.add(outsider_membership)
        db.commit()
    finally:
        db.close()
    login_user(client, "outsider@example.com")

    assert client.get(f"/api/v1/households/{household_id}").status_code == 404
    assert client.get(f"/api/v1/households/{household_id}/members").status_code == 404


def test_membership_and_invitation_identifiers_are_household_scoped(client):
    register_user(client, "owner@example.com")
    household_a = create_household(client, "Household A").json()["data"]["id"]
    household_b = create_household(client, "Household B").json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        member_id = add_user(db, "member@example.com")
        db.add(
            HouseholdMembership(
                household_id=UUID(household_a),
                user_id=member_id,
                role="member",
                status="active",
                joined_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
        )
        db.commit()
        membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_a),
                HouseholdMembership.user_id == member_id,
            )
            .one()
            .id
        )
        add_user(db, "invitee@example.com")
    finally:
        db.close()
    create_invitation(client, household_a, "invitee@example.com")
    db = database_dependencies.SessionLocal()
    try:
        invitation_id = get_invitation(db, UUID(household_a), "invitee@example.com").id
    finally:
        db.close()

    member_response = client.patch(
        f"/api/v1/households/{household_b}/members/{membership_id}",
        json={"role": "administrator"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    invitation_response = client.delete(
        f"/api/v1/households/{household_b}/invitations/{invitation_id}",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert member_response.status_code == invitation_response.status_code == 404


def test_household_update_is_owner_only_audited_and_noop_is_silent(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        original_updated_at = (
            db.query(Household).filter(Household.id == UUID(household_id)).one().updated_at
        )
    finally:
        db.close()

    updated = client.patch(
        f"/api/v1/households/{household_id}",
        json={"name": "  New Household Name  ", "region": "  New Region  ", "country_code": "CA"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert updated.status_code == 200
    assert updated.json()["data"]["name"] == "New Household Name"
    assert updated.json()["data"]["country_code"] == "CA"

    db = database_dependencies.SessionLocal()
    try:
        household = db.get(Household, UUID(household_id))
        update_events = [
            event for event in audit_events(db, UUID(household_id))
            if event.event_type == "household_updated"
        ]
        assert len(update_events) == 1
        metadata = update_events[0].audit_metadata
        assert metadata["changes"]["name"] == {
            "old": "[redacted]",
            "new": "[redacted]",
        }
        assert metadata["changes"]["region"] == {
            "old": "[redacted]",
            "new": "[redacted]",
        }
        assert metadata["changes"]["country_code"] == {"old": None, "new": "CA"}
        new_updated_at = household.updated_at
    finally:
        db.close()

    no_op = client.patch(
        f"/api/v1/households/{household_id}",
        json={"name": "New Household Name"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert no_op.status_code == 200
    db = database_dependencies.SessionLocal()
    try:
        assert len(
            [
                event for event in audit_events(db, UUID(household_id))
                if event.event_type == "household_updated"
            ]
        ) == 1
        assert db.get(Household, UUID(household_id)).updated_at == new_updated_at
        assert new_updated_at >= original_updated_at
    finally:
        db.close()

    db = database_dependencies.SessionLocal()
    try:
        member_id = add_user(db, "member@example.com")
        db.add(
            HouseholdMembership(
                household_id=UUID(household_id),
                user_id=member_id,
                role="member",
                status="active",
                joined_at=datetime.now(timezone.utc),
            )
        )
        db.commit()
    finally:
        db.close()
    login_user(client, "member@example.com")
    denied = client.patch(
        f"/api/v1/households/{household_id}",
        json={"name": "Unauthorized"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert denied.status_code == 403


def test_member_listing_role_change_and_owner_protection(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        member_id = add_user(db, "member@example.com")
        member = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=member_id,
            role="member",
            status="active",
            joined_at=datetime.now(timezone.utc),
        )
        db.add(member)
        db.commit()
        member_id = member.id
        owner_membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.role == "owner",
            )
            .one()
            .id
        )
    finally:
        db.close()

    members = client.get(f"/api/v1/households/{household_id}/members")
    assert members.status_code == 200
    assert {item["role"] for item in members.json()["data"]} == {"owner", "member"}

    changed = client.patch(
        f"/api/v1/households/{household_id}/members/{member_id}",
        json={"role": "administrator"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert changed.status_code == 200
    assert changed.json()["data"]["role"] == "administrator"

    owner_change = client.patch(
        f"/api/v1/households/{household_id}/members/{owner_membership_id}",
        json={"role": "member"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert owner_change.status_code == 409
    db = database_dependencies.SessionLocal()
    try:
        assert [event.event_type for event in audit_events(db, UUID(household_id))].count(
            "role_changed"
        ) == 1
    finally:
        db.close()


def test_invitation_creation_is_uniform_and_does_not_disclose_account_existence(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        add_user(db, "known@example.com")
    finally:
        db.close()

    known = create_invitation(client, household_id, "known@example.com")
    unknown = create_invitation(client, household_id, "missing@example.com")
    duplicate = create_invitation(client, household_id, "known@example.com")

    assert known.status_code == unknown.status_code == duplicate.status_code == 202
    assert known.json() == unknown.json() == duplicate.json()
    assert "known@example.com" not in known.text
    db = database_dependencies.SessionLocal()
    try:
        assert (
            db.query(HouseholdInvitation)
            .filter(HouseholdInvitation.household_id == UUID(household_id))
            .count()
            == 1
        )
        assert [event.event_type for event in audit_events(db, UUID(household_id))].count(
            "invitation_created"
        ) == 1
    finally:
        db.close()


def test_invitation_inbox_is_recipient_scoped_and_get_expiration_is_read_only(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        recipient_id = add_user(db, "recipient@example.com")
        outsider_id = add_user(db, "outsider@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        invitation = get_invitation(db, UUID(household_id), "recipient@example.com")
        invitation_id = invitation.id
        updated_at = expire_invitation(db, invitation_id)
        event_count = len(audit_events(db, UUID(household_id)))
    finally:
        db.close()

    login_user(client, "recipient@example.com")
    inbox = client.get("/api/v1/invitations")
    detail = client.get(f"/api/v1/invitations/{invitation_id}")
    assert inbox.status_code == detail.status_code == 200
    assert [item["id"] for item in inbox.json()["data"]] == [str(invitation_id)]
    assert inbox.json()["data"][0]["status"] == "expired"
    assert inbox.json()["data"][0]["stored_status"] == "pending"
    assert detail.json()["data"]["status"] == "expired"
    assert detail.json()["data"]["stored_status"] == "pending"

    db = database_dependencies.SessionLocal()
    try:
        persisted = db.get(HouseholdInvitation, invitation_id)
        assert persisted.status == "pending"
        assert persisted.updated_at.replace(tzinfo=timezone.utc) == updated_at
        assert len(audit_events(db, UUID(household_id))) == event_count
    finally:
        db.close()

    login_user(client, "outsider@example.com")
    assert client.get("/api/v1/invitations").json()["data"] == []
    assert client.get(f"/api/v1/invitations/{invitation_id}").status_code == 404
    assert recipient_id != outsider_id


@pytest.mark.parametrize("operation", ["accept", "reject"])
def test_only_the_invitation_recipient_can_accept_or_reject(client, operation):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        add_user(db, "recipient@example.com")
        outsider_id = add_user(db, "outsider@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        invitation_id = get_invitation(db, UUID(household_id), "recipient@example.com").id
        initial_event_count = len(audit_events(db, UUID(household_id)))
    finally:
        db.close()

    login_user(client, "outsider@example.com")
    response = client.post(
        f"/api/v1/invitations/{invitation_id}/{operation}",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 404

    db = database_dependencies.SessionLocal()
    try:
        assert db.get(HouseholdInvitation, invitation_id).status == "pending"
        assert (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.user_id == outsider_id,
                HouseholdMembership.status == "active",
            )
            .count()
            == 0
        )
        assert len(audit_events(db, UUID(household_id))) == initial_event_count
    finally:
        db.close()


@pytest.mark.parametrize("operation", ["accept", "reject", "revoke"])
def test_expired_invitation_state_changes_return_410_and_audit_expiration(client, operation):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        add_user(db, "recipient@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        invitation = get_invitation(db, UUID(household_id), "recipient@example.com")
        invitation_id = invitation.id
        expire_invitation(db, invitation_id)
    finally:
        db.close()

    if operation in {"accept", "reject"}:
        login_user(client, "recipient@example.com")
        response = client.post(
            f"/api/v1/invitations/{invitation_id}/{operation}",
            headers={"X-CSRF-Token": get_csrf(client)},
        )
    else:
        response = client.delete(
            f"/api/v1/households/{household_id}/invitations/{invitation_id}",
            headers={"X-CSRF-Token": get_csrf(client)},
        )
    assert response.status_code == 410

    db = database_dependencies.SessionLocal()
    try:
        invitation = db.get(HouseholdInvitation, invitation_id)
        assert invitation.status == "expired"
        assert invitation.updated_at > invitation.created_at
        event_types = [event.event_type for event in audit_events(db, UUID(household_id))]
        assert event_types.count("invitation_expired") == 1
        assert "invitation_accepted" not in event_types
        assert "invitation_rejected" not in event_types
        assert "invitation_revoked" not in event_types
    finally:
        db.close()


def test_new_invitation_expires_old_pending_before_creating_replacement(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        add_user(db, "recipient@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        old = get_invitation(db, UUID(household_id), "recipient@example.com")
        old_id = old.id
        expire_invitation(db, old_id)
    finally:
        db.close()

    replacement = create_invitation(client, household_id, "recipient@example.com")
    assert replacement.status_code == 202
    db = database_dependencies.SessionLocal()
    try:
        invitations = (
            db.query(HouseholdInvitation)
            .filter(
                HouseholdInvitation.household_id == UUID(household_id),
                HouseholdInvitation.invited_user_id
                == db.query(User.id).filter(User.email == "recipient@example.com").scalar_subquery(),
            )
            .order_by(HouseholdInvitation.created_at, HouseholdInvitation.id)
            .all()
        )
        assert len(invitations) == 2
        assert invitations[0].id == old_id
        assert [item.status for item in invitations] == ["expired", "pending"]
        event_types = [event.event_type for event in audit_events(db, UUID(household_id))]
        assert event_types.count("invitation_expired") == 1
        assert event_types.count("invitation_created") == 2
    finally:
        db.close()


def test_acceptance_preserves_revoked_membership_history(client):
    owner_id = register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        recipient_id = add_user(db, "recipient@example.com")
        historical = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=recipient_id,
            role="member",
            status="revoked",
            joined_at=datetime.now(timezone.utc) - timedelta(days=3),
            revoked_at=datetime.now(timezone.utc) - timedelta(days=1),
        )
        db.add(historical)
        db.commit()
        historical_id = historical.id
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    invitation = None
    db = database_dependencies.SessionLocal()
    try:
        invitation = get_invitation(db, UUID(household_id), "recipient@example.com")
        invitation_id = invitation.id
    finally:
        db.close()

    login_user(client, "recipient@example.com")
    accepted = client.post(
        f"/api/v1/invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert accepted.status_code == 200
    assert accepted.json()["data"]["status"] == "accepted"
    repeated = client.post(
        f"/api/v1/invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert repeated.status_code == 409

    db = database_dependencies.SessionLocal()
    try:
        memberships = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.user_id == recipient_id,
            )
            .order_by(HouseholdMembership.joined_at)
            .all()
        )
        assert len(memberships) == 2
        assert memberships[0].id == historical_id
        assert memberships[0].status == "revoked"
        assert memberships[1].status == "active"
        assert memberships[1].role == "member"
        event_types = [event.event_type for event in audit_events(db, UUID(household_id))]
        assert event_types.count("membership_created") == 2
        assert event_types.count("invitation_accepted") == 1
        assert owner_id != recipient_id
    finally:
        db.close()


def test_invitation_rejection_and_revocation_are_audited_and_terminal(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        add_user(db, "recipient@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        rejected_invitation = get_invitation(db, UUID(household_id), "recipient@example.com")
        rejected_id = rejected_invitation.id
        add_user(db, "second-recipient@example.com")
    finally:
        db.close()

    login_user(client, "recipient@example.com")
    rejected = client.post(
        f"/api/v1/invitations/{rejected_id}/reject",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert rejected.status_code == 200
    assert rejected.json()["data"]["status"] == "rejected"

    login_user(client, "owner@example.com")
    create_invitation(client, household_id, "second-recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        revoked_invitation = get_invitation(
            db,
            UUID(household_id),
            "second-recipient@example.com",
        )
        revoked_id = revoked_invitation.id
    finally:
        db.close()
    revoked = client.delete(
        f"/api/v1/households/{household_id}/invitations/{revoked_id}",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert revoked.status_code == 200
    assert revoked.json()["data"]["status"] == "revoked"

    db = database_dependencies.SessionLocal()
    try:
        assert [event.event_type for event in audit_events(db, UUID(household_id))].count(
            "invitation_rejected"
        ) == 1
        assert [event.event_type for event in audit_events(db, UUID(household_id))].count(
            "invitation_revoked"
        ) == 1
    finally:
        db.close()


def test_member_leave_owner_protection_and_revoked_access(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        member_id = add_user(db, "member@example.com")
        db.add(
            HouseholdMembership(
                household_id=UUID(household_id),
                user_id=member_id,
                role="member",
                status="active",
                joined_at=datetime.now(timezone.utc) - timedelta(minutes=1),
            )
        )
        db.commit()
        membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.user_id == member_id,
                HouseholdMembership.status == "active",
            )
            .one()
            .id
        )
        owner_membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.role == "owner",
            )
            .one()
            .id
        )
    finally:
        db.close()

    owner_leave = client.delete(
        f"/api/v1/households/{household_id}/members/{owner_membership_id}",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert owner_leave.status_code == 409
    login_user(client, "member@example.com")
    leave = client.delete(
        f"/api/v1/households/{household_id}/members/{membership_id}",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert leave.status_code == 204
    assert client.get(f"/api/v1/households/{household_id}").status_code == 404

    db = database_dependencies.SessionLocal()
    try:
        member = db.get(HouseholdMembership, membership_id)
        assert member.status == "revoked"
        assert member.revoked_at is not None
        event_types = [event.event_type for event in audit_events(db, UUID(household_id))]
        assert event_types.count("membership_left") == 1
        assert event_types.count("membership_revoked") == 0
    finally:
        db.close()


def test_administrator_cannot_manage_admins_or_transfer_ownership(client):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        administrator_id = add_user(db, "administrator@example.com")
        member_id = add_user(db, "member@example.com")
        administrator = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=administrator_id,
            role="administrator",
            status="active",
            joined_at=datetime.now(timezone.utc),
        )
        member = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=member_id,
            role="member",
            status="active",
            joined_at=datetime.now(timezone.utc),
        )
        db.add_all([administrator, member])
        db.commit()
        administrator_membership_id = administrator.id
        member_membership_id = member.id
        owner_membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.role == "owner",
            )
            .one()
            .id
        )
    finally:
        db.close()

    login_user(client, "administrator@example.com")
    managed = client.patch(
        f"/api/v1/households/{household_id}/members/{member_membership_id}",
        json={"role": "administrator"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert managed.status_code == 200
    admin_change = client.patch(
        f"/api/v1/households/{household_id}/members/{administrator_membership_id}",
        json={"role": "member"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert admin_change.status_code == 403
    transfer = client.post(
        f"/api/v1/households/{household_id}/transfer-ownership",
        json={"target_membership_id": str(owner_membership_id)},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert transfer.status_code == 403


def test_invitation_rate_limit_is_ten_per_user_per_minute(client):
    owner_id = register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    rate_key = f"{INVITATION_LIMIT_KEY_PREFIX}{owner_id}"
    clear_rate_limit(rate_key)
    try:
        responses = [
            create_invitation(client, household_id, "unknown@example.com")
            for _ in range(10)
        ]
        assert all(response.status_code == 202 for response in responses)
        limited = client.post(
            f"/api/v1/households/{household_id}/invitations",
            json={"email": "unknown@example.com"},
            headers={"X-CSRF-Token": get_csrf(client)},
        )
        assert limited.status_code == 429
        assert 1 <= int(limited.headers["Retry-After"]) <= 60
    finally:
        clear_rate_limit(rate_key)


def test_invitation_returns_503_when_shared_rate_limiter_is_unavailable(
    client,
    monkeypatch,
):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]

    def unavailable():
        raise RedisConnectionError("private connection detail")

    monkeypatch.setattr("app.core.chat_rate_limit.get_redis_client", unavailable)
    response = client.post(
        f"/api/v1/households/{household_id}/invitations",
        json={"email": "invitee@example.com"},
        headers={"X-CSRF-Token": get_csrf(client)},
    )

    assert response.status_code == 503
    assert response.json()["detail"] == "Rate limiting service is unavailable"
    assert "private connection detail" not in response.text


def test_household_mutations_require_authentication_and_csrf(client):
    assert client.get("/api/v1/households").status_code == 401
    assert client.get("/api/v1/invitations").status_code == 401
    assert client.post("/api/v1/households", json={"name": "House"}).status_code == 401

    register_user(client, "owner@example.com")
    forbidden = client.post("/api/v1/households", json={"name": "House"})
    assert forbidden.status_code == 403


def test_ownership_transfer_is_atomic_and_emits_correct_audit(client):
    old_owner_id = register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        new_owner_id = add_user(db, "new-owner@example.com")
        target = HouseholdMembership(
            household_id=UUID(household_id),
            user_id=new_owner_id,
            role="member",
            status="active",
            joined_at=datetime.now(timezone.utc),
        )
        db.add(target)
        db.commit()
        target_membership_id = target.id
        old_membership_id = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.user_id == old_owner_id,
            )
            .one()
            .id
        )
    finally:
        db.close()

    response = client.post(
        f"/api/v1/households/{household_id}/transfer-ownership",
        json={"target_membership_id": str(target_membership_id)},
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 200
    assert response.json()["data"]["current_user_role"] == "member"

    db = database_dependencies.SessionLocal()
    try:
        memberships = (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.status == "active",
            )
            .all()
        )
        owners = [membership for membership in memberships if membership.role == "owner"]
        assert len(owners) == 1
        assert owners[0].id == target_membership_id
        assert db.get(HouseholdMembership, old_membership_id).role == "member"
        transfers = [
            event for event in audit_events(db, UUID(household_id))
            if event.event_type == "ownership_transferred"
        ]
        assert len(transfers) == 1
        assert transfers[0].actor_user_id == old_owner_id
        assert transfers[0].target_user_id == new_owner_id
        assert transfers[0].membership_id == target_membership_id
        assert transfers[0].audit_metadata["previous_owner_membership_id"] == str(
            old_membership_id
        )
    finally:
        db.close()

    assert client.patch(
        f"/api/v1/households/{household_id}",
        json={"name": "Former owner"},
        headers={"X-CSRF-Token": get_csrf(client)},
    ).status_code == 403


def test_invitation_acceptance_and_audit_insert_commit_atomically(client, monkeypatch):
    register_user(client, "owner@example.com")
    household_id = create_household(client).json()["data"]["id"]
    db = database_dependencies.SessionLocal()
    try:
        recipient_id = add_user(db, "recipient@example.com")
    finally:
        db.close()
    create_invitation(client, household_id, "recipient@example.com")
    db = database_dependencies.SessionLocal()
    try:
        invitation_id = get_invitation(db, UUID(household_id), "recipient@example.com").id
    finally:
        db.close()

    def add_invalid_audit(db, **values):
        db.add(
            HouseholdAuditEvent(
                household_id=values["household_id"],
                actor_user_id=values["actor_user_id"],
                target_user_id=values.get("target_user_id"),
                membership_id=values.get("membership_id"),
                invitation_id=values.get("invitation_id"),
                event_type="invalid_event",
                created_at=values["created_at"],
            )
        )

    monkeypatch.setattr(household_service, "_audit", add_invalid_audit)
    login_user(client, "recipient@example.com")
    response = client.post(
        f"/api/v1/invitations/{invitation_id}/accept",
        headers={"X-CSRF-Token": get_csrf(client)},
    )
    assert response.status_code == 503

    db = database_dependencies.SessionLocal()
    try:
        invitation = db.get(HouseholdInvitation, invitation_id)
        assert invitation.status == "pending"
        assert (
            db.query(HouseholdMembership)
            .filter(
                HouseholdMembership.household_id == UUID(household_id),
                HouseholdMembership.user_id == recipient_id,
                HouseholdMembership.status == "active",
            )
            .count()
            == 0
        )
        event_types = [event.event_type for event in audit_events(db, UUID(household_id))]
        assert event_types.count("invitation_created") == 1
        assert event_types.count("membership_created") == 1
        assert "invitation_accepted" not in event_types
    finally:
        db.close()
