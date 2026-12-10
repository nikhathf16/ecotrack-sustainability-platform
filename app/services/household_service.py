from datetime import datetime, timedelta, timezone
from uuid import UUID, uuid4

from sqlalchemy import and_, case, func, select
from sqlalchemy.orm import Session

from app.models.household import (
    Household,
    HouseholdAuditEvent,
    HouseholdInvitation,
    HouseholdMembership,
)
from app.models.user import User
from app.schemas.household import (
    HouseholdCreate,
    HouseholdRead,
    HouseholdUpdate,
    InvitationCreate,
    InvitationRead,
    MembershipRead,
    MembershipUpdate,
)


INVITATION_LIFETIME = timedelta(days=7)


class HouseholdOperationError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def _as_utc(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


def _database_now(db: Session) -> datetime:
    value = db.scalar(select(_database_timestamp(db)))
    if not isinstance(value, datetime):
        raise RuntimeError("Database did not return a timestamp")
    return _as_utc(value)


def _database_timestamp(db: Session):
    if db.get_bind().dialect.name == "postgresql":
        return func.statement_timestamp()
    return func.current_timestamp()


def _household_read(household: Household, role: str) -> HouseholdRead:
    return HouseholdRead(
        id=household.id,
        name=household.name,
        region=household.region,
        country_code=household.country_code,
        is_active=household.is_active,
        current_user_role=role,  # type: ignore[arg-type]
        created_at=household.created_at,
        updated_at=household.updated_at,
    )


def _invitation_read(
    invitation: HouseholdInvitation,
    effective_status: str | None = None,
) -> InvitationRead:
    return InvitationRead(
        id=invitation.id,
        household_id=invitation.household_id,
        invited_user_id=invitation.invited_user_id,
        invited_by_user_id=invitation.invited_by_user_id,
        role=invitation.role,  # type: ignore[arg-type]
        status=effective_status or invitation.status,  # type: ignore[arg-type]
        stored_status=invitation.status,  # type: ignore[arg-type]
        expires_at=invitation.expires_at,
        accepted_at=invitation.accepted_at,
        rejected_at=invitation.rejected_at,
        revoked_at=invitation.revoked_at,
        created_at=invitation.created_at,
        updated_at=invitation.updated_at,
    )


def _audit(
    db: Session,
    *,
    household_id: UUID,
    actor_user_id: UUID,
    event_type: str,
    target_user_id: UUID | None = None,
    membership_id: UUID | None = None,
    invitation_id: UUID | None = None,
    old_role: str | None = None,
    new_role: str | None = None,
    metadata: dict[str, object] | None = None,
    created_at: datetime,
) -> None:
    db.add(
        HouseholdAuditEvent(
            id=uuid4(),
            household_id=household_id,
            actor_user_id=actor_user_id,
            target_user_id=target_user_id,
            membership_id=membership_id,
            invitation_id=invitation_id,
            event_type=event_type,
            old_role=old_role,
            new_role=new_role,
            audit_metadata=metadata,
            created_at=created_at,
        )
    )


def _get_household(
    db: Session,
    household_id: UUID,
    *,
    lock: bool = False,
) -> Household:
    statement = select(Household).where(
        Household.id == household_id,
        Household.is_active.is_(True),
    )
    if lock:
        statement = statement.with_for_update()
    household = db.scalar(statement)
    if household is None:
        raise HouseholdOperationError(404, "Household not found")
    return household


def _get_membership(
    db: Session,
    household_id: UUID,
    user_id: UUID,
    *,
    lock: bool = False,
) -> HouseholdMembership | None:
    statement = select(HouseholdMembership).where(
        HouseholdMembership.household_id == household_id,
        HouseholdMembership.user_id == user_id,
        HouseholdMembership.status == "active",
    )
    if lock:
        statement = statement.with_for_update()
    return db.scalar(statement)


def _require_membership(
    db: Session,
    household_id: UUID,
    user_id: UUID,
    *,
    lock: bool = False,
) -> HouseholdMembership:
    membership = _get_membership(db, household_id, user_id, lock=lock)
    if membership is None:
        raise HouseholdOperationError(404, "Household not found")
    return membership


def _require_manager(membership: HouseholdMembership) -> None:
    if membership.role not in {"owner", "administrator"}:
        raise HouseholdOperationError(403, "Household manager permission required")


def _expired(invitation: HouseholdInvitation, now: datetime) -> bool:
    return _as_utc(invitation.expires_at) <= now


def _expire_invitation(
    db: Session,
    invitation: HouseholdInvitation,
    actor_user_id: UUID,
    now: datetime,
) -> None:
    invitation.status = "expired"
    invitation.updated_at = now
    _audit(
        db,
        household_id=invitation.household_id,
        actor_user_id=actor_user_id,
        target_user_id=invitation.invited_user_id,
        invitation_id=invitation.id,
        event_type="invitation_expired",
        created_at=now,
    )


def _lock_invitation_for_recipient(
    db: Session,
    invitation_id: UUID,
    recipient_id: UUID,
) -> tuple[Household, HouseholdInvitation]:
    preview_household_id = db.scalar(
        select(HouseholdInvitation.household_id).where(
            HouseholdInvitation.id == invitation_id,
            HouseholdInvitation.invited_user_id == recipient_id,
        )
    )
    if preview_household_id is None:
        raise HouseholdOperationError(404, "Invitation not found")

    household = _get_household(db, preview_household_id, lock=True)
    invitation = db.scalar(
        select(HouseholdInvitation)
        .where(
            HouseholdInvitation.id == invitation_id,
            HouseholdInvitation.household_id == household.id,
            HouseholdInvitation.invited_user_id == recipient_id,
        )
        .with_for_update()
    )
    if invitation is None:
        raise HouseholdOperationError(404, "Invitation not found")
    return household, invitation


def list_households(db: Session, user_id: UUID) -> list[HouseholdRead]:
    rows = db.execute(
        select(Household, HouseholdMembership.role)
        .join(
            HouseholdMembership,
            HouseholdMembership.household_id == Household.id,
        )
        .where(
            HouseholdMembership.user_id == user_id,
            HouseholdMembership.status == "active",
            Household.is_active.is_(True),
        )
        .order_by(Household.name, Household.id)
    ).all()
    return [_household_read(household, role) for household, role in rows]


def create_household(
    db: Session,
    user_id: UUID,
    payload: HouseholdCreate,
) -> HouseholdRead:
    now = _database_now(db)
    household = Household(
        id=uuid4(),
        name=payload.name,
        region=payload.region,
        country_code=payload.country_code,
        is_active=True,
        created_by_user_id=user_id,
        created_at=now,
        updated_at=now,
    )
    db.add(household)
    db.flush()

    membership = HouseholdMembership(
        id=uuid4(),
        household_id=household.id,
        user_id=user_id,
        role="owner",
        status="active",
        invited_by_user_id=None,
        joined_at=now,
        revoked_at=None,
        created_at=now,
        updated_at=now,
    )
    db.add(membership)
    db.flush()
    _audit(
        db,
        household_id=household.id,
        actor_user_id=user_id,
        target_user_id=user_id,
        event_type="household_created",
        created_at=now,
    )
    _audit(
        db,
        household_id=household.id,
        actor_user_id=user_id,
        target_user_id=user_id,
        membership_id=membership.id,
        event_type="membership_created",
        new_role="owner",
        created_at=now,
    )
    db.commit()
    return _household_read(household, "owner")


def get_household(db: Session, user_id: UUID, household_id: UUID) -> HouseholdRead:
    household = _get_household(db, household_id)
    membership = _require_membership(db, household.id, user_id)
    return _household_read(household, membership.role)


def update_household(
    db: Session,
    user_id: UUID,
    household_id: UUID,
    payload: HouseholdUpdate,
) -> HouseholdRead:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, user_id, lock=True)
    if actor.role != "owner":
        raise HouseholdOperationError(403, "Only the household owner can update its details")

    requested = payload.model_dump(exclude_unset=True)
    if not requested:
        raise HouseholdOperationError(422, "At least one household field must be provided")
    if "name" in requested and requested["name"] is None:
        raise HouseholdOperationError(422, "Household name cannot be null")

    changes: dict[str, dict[str, object]] = {}
    for field, new_value in requested.items():
        old_value = getattr(household, field)
        if old_value == new_value:
            continue
        setattr(household, field, new_value)
        if field in {"name", "region"}:
            changes[field] = {"old": "[redacted]", "new": "[redacted]"}
        else:
            changes[field] = {"old": old_value, "new": new_value}

    if changes:
        now = _database_now(db)
        household.updated_at = now
        _audit(
            db,
            household_id=household.id,
            actor_user_id=user_id,
            event_type="household_updated",
            metadata={"changes": changes},
            created_at=now,
        )
    db.commit()
    return _household_read(household, actor.role)


def list_members(
    db: Session,
    user_id: UUID,
    household_id: UUID,
) -> list[MembershipRead]:
    household = _get_household(db, household_id)
    _require_membership(db, household.id, user_id)
    rows = db.execute(
        select(HouseholdMembership, User)
        .join(User, User.id == HouseholdMembership.user_id)
        .where(
            HouseholdMembership.household_id == household.id,
            HouseholdMembership.status == "active",
        )
        .order_by(HouseholdMembership.joined_at, HouseholdMembership.id)
    ).all()
    return [
        MembershipRead(
            id=membership.id,
            user_id=user.id,
            full_name=user.full_name,
            role=membership.role,  # type: ignore[arg-type]
            status="active",
            joined_at=membership.joined_at,
        )
        for membership, user in rows
    ]


def create_invitation(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
    payload: InvitationCreate,
) -> None:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, actor_user_id, lock=True)
    _require_manager(actor)
    if actor.role == "administrator" and payload.role != "member":
        raise HouseholdOperationError(
            403,
            "Administrators may invite users as members only",
        )

    target = db.scalar(
        select(User).where(func.lower(User.email) == str(payload.email).lower())
    )
    if target is None or not target.is_active:
        db.commit()
        return

    pending = list(
        db.scalars(
            select(HouseholdInvitation)
            .where(
                HouseholdInvitation.household_id == household.id,
                HouseholdInvitation.invited_user_id == target.id,
                HouseholdInvitation.status == "pending",
            )
            .order_by(HouseholdInvitation.id)
            .with_for_update()
        )
    )
    now = _database_now(db)
    remaining_pending = []
    for invitation in pending:
        if _expired(invitation, now):
            _expire_invitation(db, invitation, actor_user_id, now)
        else:
            remaining_pending.append(invitation)

    existing_membership = _get_membership(
        db,
        household.id,
        target.id,
        lock=True,
    )
    if existing_membership is not None or remaining_pending:
        db.commit()
        return

    invitation = HouseholdInvitation(
        id=uuid4(),
        household_id=household.id,
        invited_user_id=target.id,
        role=payload.role,
        status="pending",
        invited_by_user_id=actor_user_id,
        expires_at=now + INVITATION_LIFETIME,
        accepted_at=None,
        rejected_at=None,
        revoked_at=None,
        created_at=now,
        updated_at=now,
    )
    db.add(invitation)
    db.flush()
    _audit(
        db,
        household_id=household.id,
        actor_user_id=actor_user_id,
        target_user_id=target.id,
        invitation_id=invitation.id,
        event_type="invitation_created",
        new_role=invitation.role,
        created_at=now,
    )
    db.commit()


def _effective_invitation_status(db: Session):
    return case(
        (
            and_(
                HouseholdInvitation.status == "pending",
                HouseholdInvitation.expires_at <= _database_timestamp(db),
            ),
            "expired",
        ),
        else_=HouseholdInvitation.status,
    )


def list_invitation_inbox(db: Session, user_id: UUID) -> list[InvitationRead]:
    rows = db.execute(
        select(HouseholdInvitation, _effective_invitation_status(db))
        .where(
            HouseholdInvitation.invited_user_id == user_id,
            HouseholdInvitation.status.in_(("pending", "expired")),
        )
        .order_by(HouseholdInvitation.created_at.desc(), HouseholdInvitation.id)
    ).all()
    return [_invitation_read(invitation, effective) for invitation, effective in rows]


def get_invitation_for_recipient(
    db: Session,
    user_id: UUID,
    invitation_id: UUID,
) -> InvitationRead:
    row = db.execute(
        select(HouseholdInvitation, _effective_invitation_status(db)).where(
            HouseholdInvitation.id == invitation_id,
            HouseholdInvitation.invited_user_id == user_id,
        )
    ).first()
    if row is None:
        raise HouseholdOperationError(404, "Invitation not found")
    return _invitation_read(row[0], row[1])


def list_household_invitations(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
) -> list[InvitationRead]:
    household = _get_household(db, household_id)
    actor = _require_membership(db, household.id, actor_user_id)
    _require_manager(actor)
    rows = db.execute(
        select(HouseholdInvitation, _effective_invitation_status(db))
        .where(HouseholdInvitation.household_id == household.id)
        .order_by(HouseholdInvitation.created_at.desc(), HouseholdInvitation.id)
    ).all()
    return [_invitation_read(invitation, effective) for invitation, effective in rows]


def _raise_if_terminal_or_expire(
    db: Session,
    invitation: HouseholdInvitation,
    actor_user_id: UUID,
    now: datetime,
) -> None:
    if invitation.status == "expired":
        raise HouseholdOperationError(410, "Invitation has expired")
    if invitation.status != "pending":
        raise HouseholdOperationError(409, "Invitation is no longer pending")
    if _expired(invitation, now):
        _expire_invitation(db, invitation, actor_user_id, now)
        db.commit()
        raise HouseholdOperationError(410, "Invitation has expired")


def accept_invitation(
    db: Session,
    recipient_id: UUID,
    invitation_id: UUID,
) -> InvitationRead:
    household, invitation = _lock_invitation_for_recipient(
        db,
        invitation_id,
        recipient_id,
    )
    now = _database_now(db)
    _raise_if_terminal_or_expire(db, invitation, recipient_id, now)

    user = db.scalar(select(User).where(User.id == recipient_id, User.is_active.is_(True)))
    if user is None:
        raise HouseholdOperationError(404, "Invitation not found")

    membership = _get_membership(db, household.id, recipient_id, lock=True)
    if membership is None:
        membership = HouseholdMembership(
            id=uuid4(),
            household_id=household.id,
            user_id=recipient_id,
            role=invitation.role,
            status="active",
            invited_by_user_id=invitation.invited_by_user_id,
            joined_at=now,
            revoked_at=None,
            created_at=now,
            updated_at=now,
        )
        db.add(membership)
        db.flush()
        _audit(
            db,
            household_id=household.id,
            actor_user_id=recipient_id,
            target_user_id=recipient_id,
            membership_id=membership.id,
            event_type="membership_created",
            new_role=membership.role,
            created_at=now,
        )

    invitation.status = "accepted"
    invitation.accepted_at = now
    invitation.updated_at = now
    _audit(
        db,
        household_id=household.id,
        actor_user_id=recipient_id,
        target_user_id=recipient_id,
        membership_id=membership.id,
        invitation_id=invitation.id,
        event_type="invitation_accepted",
        new_role=membership.role,
        created_at=now,
    )
    db.commit()
    return _invitation_read(invitation)


def reject_invitation(
    db: Session,
    recipient_id: UUID,
    invitation_id: UUID,
) -> InvitationRead:
    household, invitation = _lock_invitation_for_recipient(
        db,
        invitation_id,
        recipient_id,
    )
    now = _database_now(db)
    _raise_if_terminal_or_expire(db, invitation, recipient_id, now)
    invitation.status = "rejected"
    invitation.rejected_at = now
    invitation.updated_at = now
    _audit(
        db,
        household_id=household.id,
        actor_user_id=recipient_id,
        target_user_id=recipient_id,
        invitation_id=invitation.id,
        event_type="invitation_rejected",
        new_role=invitation.role,
        created_at=now,
    )
    db.commit()
    return _invitation_read(invitation)


def revoke_invitation(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
    invitation_id: UUID,
) -> InvitationRead:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, actor_user_id, lock=True)
    _require_manager(actor)
    invitation = db.scalar(
        select(HouseholdInvitation)
        .where(
            HouseholdInvitation.id == invitation_id,
            HouseholdInvitation.household_id == household.id,
        )
        .with_for_update()
    )
    if invitation is None:
        raise HouseholdOperationError(404, "Invitation not found")

    now = _database_now(db)
    _raise_if_terminal_or_expire(db, invitation, actor_user_id, now)
    if actor.role == "administrator" and invitation.role != "member":
        raise HouseholdOperationError(403, "Administrators may manage member invitations only")
    invitation.status = "revoked"
    invitation.revoked_at = now
    invitation.updated_at = now
    _audit(
        db,
        household_id=household.id,
        actor_user_id=actor_user_id,
        target_user_id=invitation.invited_user_id,
        invitation_id=invitation.id,
        event_type="invitation_revoked",
        old_role=invitation.role,
        created_at=now,
    )
    db.commit()
    return _invitation_read(invitation)


def update_membership(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
    membership_id: UUID,
    payload: MembershipUpdate,
) -> MembershipRead:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, actor_user_id, lock=True)
    target = db.scalar(
        select(HouseholdMembership)
        .where(
            HouseholdMembership.id == membership_id,
            HouseholdMembership.household_id == household.id,
            HouseholdMembership.status == "active",
        )
        .with_for_update()
    )
    if target is None:
        raise HouseholdOperationError(404, "Membership not found")
    if target.role == "owner":
        raise HouseholdOperationError(409, "Ownership changes require the transfer endpoint")
    if actor.role == "administrator" and target.role != "member":
        raise HouseholdOperationError(403, "Administrators may manage member memberships only")
    if actor.role not in {"owner", "administrator"}:
        raise HouseholdOperationError(403, "Household manager permission required")

    old_role = target.role
    if old_role != payload.role:
        now = _database_now(db)
        target.role = payload.role
        target.updated_at = now
        _audit(
            db,
            household_id=household.id,
            actor_user_id=actor_user_id,
            target_user_id=target.user_id,
            membership_id=target.id,
            event_type="role_changed",
            old_role=old_role,
            new_role=payload.role,
            created_at=now,
        )
    db.commit()
    user = db.scalar(select(User).where(User.id == target.user_id))
    if user is None:
        raise HouseholdOperationError(404, "Membership not found")
    return MembershipRead(
        id=target.id,
        user_id=user.id,
        full_name=user.full_name,
        role=target.role,  # type: ignore[arg-type]
        status="active",
        joined_at=target.joined_at,
    )


def revoke_membership(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
    membership_id: UUID,
) -> None:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, actor_user_id, lock=True)
    target = db.scalar(
        select(HouseholdMembership)
        .where(
            HouseholdMembership.id == membership_id,
            HouseholdMembership.household_id == household.id,
            HouseholdMembership.status == "active",
        )
        .with_for_update()
    )
    if target is None:
        raise HouseholdOperationError(404, "Membership not found")
    if target.role == "owner":
        raise HouseholdOperationError(
            409,
            "The owner must transfer ownership before leaving or being revoked",
        )

    leaving = target.user_id == actor_user_id
    if actor.role == "administrator" and not leaving and target.role != "member":
        raise HouseholdOperationError(403, "Administrators may revoke member memberships only")
    if actor.role == "member" and not leaving:
        raise HouseholdOperationError(403, "Members may only leave their own household")
    if actor.role not in {"owner", "administrator", "member"}:
        raise HouseholdOperationError(403, "Household membership is not authorized")

    now = _database_now(db)
    old_role = target.role
    target.status = "revoked"
    target.revoked_at = now
    target.updated_at = now
    _audit(
        db,
        household_id=household.id,
        actor_user_id=actor_user_id,
        target_user_id=target.user_id,
        membership_id=target.id,
        event_type="membership_left" if leaving else "membership_revoked",
        old_role=old_role,
        created_at=now,
    )
    db.commit()


def transfer_ownership(
    db: Session,
    actor_user_id: UUID,
    household_id: UUID,
    target_membership_id: UUID,
) -> HouseholdRead:
    household = _get_household(db, household_id, lock=True)
    actor = _require_membership(db, household.id, actor_user_id, lock=True)
    if actor.role != "owner":
        raise HouseholdOperationError(403, "Only the current owner can transfer ownership")
    target = db.scalar(
        select(HouseholdMembership)
        .where(
            HouseholdMembership.id == target_membership_id,
            HouseholdMembership.household_id == household.id,
            HouseholdMembership.status == "active",
        )
        .with_for_update()
    )
    if target is None:
        raise HouseholdOperationError(404, "Membership not found")
    if target.id == actor.id:
        raise HouseholdOperationError(409, "The selected member is already the owner")

    now = _database_now(db)
    previous_owner_id = actor.id
    new_owner_id = target.id
    actor.role = "member"
    actor.updated_at = now
    db.flush()
    target.role = "owner"
    target.updated_at = now
    db.flush()
    _audit(
        db,
        household_id=household.id,
        actor_user_id=actor_user_id,
        target_user_id=target.user_id,
        membership_id=target.id,
        event_type="ownership_transferred",
        old_role="owner",
        new_role="owner",
        metadata={
            "previous_owner_membership_id": str(previous_owner_id),
            "new_owner_membership_id": str(new_owner_id),
        },
        created_at=now,
    )
    db.commit()
    return _household_read(household, "member")
