import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    ForeignKeyConstraint,
    Index,
    JSON,
    String,
    UniqueConstraint,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.base import Base


MEMBERSHIP_ROLES = ("owner", "administrator", "member")
MEMBERSHIP_STATUSES = ("active", "revoked")
INVITATION_ROLES = ("administrator", "member")
INVITATION_STATUSES = ("pending", "accepted", "rejected", "revoked", "expired")
AUDIT_EVENT_TYPES = (
    "household_created",
    "household_updated",
    "membership_created",
    "invitation_created",
    "invitation_expired",
    "invitation_accepted",
    "invitation_rejected",
    "invitation_revoked",
    "membership_revoked",
    "membership_left",
    "role_changed",
    "ownership_transferred",
)


class Household(Base):
    __tablename__ = "households"
    __table_args__ = (
        CheckConstraint(
            "char_length(name) BETWEEN 2 AND 100",
            name="ck_households_name_length",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "name = btrim(name)",
            name="ck_households_name_trimmed",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "country_code IS NULL OR country_code ~ '^[A-Z]{2}$'",
            name="ck_households_country_code",
        ).ddl_if(dialect="postgresql"),
        CheckConstraint(
            "length(name) BETWEEN 2 AND 100",
            name="ck_households_name_length_sqlite",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "name = trim(name)",
            name="ck_households_name_trimmed_sqlite",
        ).ddl_if(dialect="sqlite"),
        CheckConstraint(
            "country_code IS NULL OR "
            "(length(country_code) = 2 AND country_code NOT GLOB '*[^A-Z]*')",
            name="ck_households_country_code_sqlite",
        ).ddl_if(dialect="sqlite"),
        Index("ix_households_created_by_user", "created_by_user_id"),
        Index("ix_households_is_active_id", "is_active", "id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(100), nullable=False)
    region: Mapped[str | None] = mapped_column(String(100), nullable=True)
    country_code: Mapped[str | None] = mapped_column(String(2), nullable=True)
    is_active: Mapped[bool] = mapped_column(
        Boolean,
        nullable=False,
        default=True,
        server_default=text("true"),
    )
    created_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    created_by: Mapped["User"] = relationship(
        "User",
        foreign_keys=[created_by_user_id],
    )
    memberships: Mapped[list["HouseholdMembership"]] = relationship(
        "HouseholdMembership",
        back_populates="household",
        cascade="save-update",
    )
    invitations: Mapped[list["HouseholdInvitation"]] = relationship(
        "HouseholdInvitation",
        back_populates="household",
        cascade="save-update",
    )
    audit_events: Mapped[list["HouseholdAuditEvent"]] = relationship(
        "HouseholdAuditEvent",
        back_populates="household",
        cascade="save-update",
    )


class HouseholdMembership(Base):
    __tablename__ = "household_memberships"
    __table_args__ = (
        UniqueConstraint("household_id", "id", name="uq_household_membership_household_id"),
        CheckConstraint(
            "role IN ('owner', 'administrator', 'member')",
            name="ck_household_memberships_role",
        ),
        CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_household_memberships_status",
        ),
        CheckConstraint("joined_at IS NOT NULL", name="ck_household_memberships_joined"),
        CheckConstraint(
            "status != 'active' OR revoked_at IS NULL",
            name="ck_household_memberships_active_revoked_at",
        ),
        CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL",
            name="ck_household_memberships_revoked_timestamp",
        ),
        CheckConstraint(
            "status != 'revoked' OR revoked_at >= joined_at",
            name="ck_household_memberships_revoked_after_joined",
        ),
        Index(
            "uq_active_household_membership",
            "household_id",
            "user_id",
            unique=True,
            postgresql_where=text("status = 'active'"),
            sqlite_where=text("status = 'active'"),
        ),
        Index(
            "uq_active_household_owner",
            "household_id",
            unique=True,
            postgresql_where=text("role = 'owner' AND status = 'active'"),
            sqlite_where=text("role = 'owner' AND status = 'active'"),
        ),
        Index("ix_household_memberships_household_status", "household_id", "status"),
        Index("ix_household_memberships_user_status", "user_id", "status"),
        Index(
            "ix_household_memberships_household_user_status",
            "household_id",
            "user_id",
            "status",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="RESTRICT"),
        nullable=False,
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    invited_by_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    joined_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    revoked_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    household: Mapped["Household"] = relationship(
        "Household",
        back_populates="memberships",
        foreign_keys=[household_id],
    )
    user: Mapped["User"] = relationship(
        "User",
        foreign_keys=[user_id],
    )
    invited_by: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[invited_by_user_id],
    )


class HouseholdInvitation(Base):
    __tablename__ = "household_invitations"
    __table_args__ = (
        UniqueConstraint("household_id", "id", name="uq_household_invitation_household_id"),
        CheckConstraint(
            "role IN ('administrator', 'member')",
            name="ck_household_invitations_role",
        ),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'revoked', 'expired')",
            name="ck_household_invitations_status",
        ),
        CheckConstraint(
            "expires_at >= created_at",
            name="ck_household_invitations_expiry",
        ),
        CheckConstraint(
            "status != 'pending' OR (accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_pending_terminal",
        ),
        CheckConstraint(
            "status != 'accepted' OR (accepted_at IS NOT NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_accepted_terminal",
        ),
        CheckConstraint(
            "status != 'rejected' OR (accepted_at IS NULL AND rejected_at IS NOT NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_rejected_terminal",
        ),
        CheckConstraint(
            "status != 'revoked' OR (accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NOT NULL)",
            name="ck_household_invitations_revoked_terminal",
        ),
        CheckConstraint(
            "status != 'expired' OR (accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_expired_terminal",
        ),
        Index(
            "uq_pending_household_invitation",
            "household_id",
            "invited_user_id",
            unique=True,
            postgresql_where=text("status = 'pending'"),
            sqlite_where=text("status = 'pending'"),
        ),
        Index("ix_household_invitations_household_status", "household_id", "status"),
        Index("ix_household_invitations_user_status", "invited_user_id", "status"),
        Index("ix_household_invitations_status_expires", "status", "expires_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="RESTRICT"),
        nullable=False,
    )
    invited_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    role: Mapped[str] = mapped_column(String(20), nullable=False)
    status: Mapped[str] = mapped_column(String(20), nullable=False)
    invited_by_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    expires_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
    )
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    household: Mapped["Household"] = relationship(
        "Household",
        back_populates="invitations",
        foreign_keys=[household_id],
    )
    invited_user: Mapped["User"] = relationship(
        "User",
        foreign_keys=[invited_user_id],
    )
    invited_by: Mapped["User"] = relationship(
        "User",
        foreign_keys=[invited_by_user_id],
    )


class HouseholdAuditEvent(Base):
    __tablename__ = "household_audit_events"
    __table_args__ = (
        CheckConstraint(
            "event_type IN ('household_created', 'household_updated', 'membership_created', "
            "'invitation_created', 'invitation_expired', 'invitation_accepted', "
            "'invitation_rejected', 'invitation_revoked', 'membership_revoked', "
            "'membership_left', 'role_changed', 'ownership_transferred')",
            name="ck_household_audit_event_type",
        ),
        ForeignKeyConstraint(
            ["household_id", "membership_id"],
            ["household_memberships.household_id", "household_memberships.id"],
            name="fk_audit_membership_household",
            ondelete="RESTRICT",
        ),
        ForeignKeyConstraint(
            ["household_id", "invitation_id"],
            ["household_invitations.household_id", "household_invitations.id"],
            name="fk_audit_invitation_household",
            ondelete="RESTRICT",
        ),
        Index("ix_household_audit_household_created", "household_id", "created_at"),
        Index("ix_household_audit_actor_created", "actor_user_id", "created_at"),
        Index("ix_household_audit_target_created", "target_user_id", "created_at"),
        Index("ix_household_audit_membership_created", "membership_id", "created_at"),
        Index("ix_household_audit_invitation_created", "invitation_id", "created_at"),
        Index("ix_household_audit_event_created", "event_type", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    household_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("households.id", ondelete="RESTRICT"),
        nullable=False,
    )
    actor_user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    target_user_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=True,
    )
    membership_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    invitation_id: Mapped[uuid.UUID | None] = mapped_column(nullable=True)
    event_type: Mapped[str] = mapped_column(String(40), nullable=False)
    old_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    new_role: Mapped[str | None] = mapped_column(String(20), nullable=True)
    audit_metadata: Mapped[dict[str, object] | None] = mapped_column(
        "metadata",
        JSON().with_variant(JSONB(), "postgresql"),
        nullable=True,
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    household: Mapped["Household"] = relationship(
        "Household",
        back_populates="audit_events",
        foreign_keys=[household_id],
    )
    actor: Mapped["User"] = relationship(
        "User",
        foreign_keys=[actor_user_id],
    )
    target: Mapped["User | None"] = relationship(
        "User",
        foreign_keys=[target_user_id],
    )
    membership: Mapped["HouseholdMembership | None"] = relationship(
        "HouseholdMembership",
        foreign_keys=[membership_id],
        primaryjoin=(
            "and_(HouseholdAuditEvent.household_id == HouseholdMembership.household_id, "
            "HouseholdAuditEvent.membership_id == HouseholdMembership.id)"
        ),
        viewonly=True,
    )
    invitation: Mapped["HouseholdInvitation | None"] = relationship(
        "HouseholdInvitation",
        foreign_keys=[invitation_id],
        primaryjoin=(
            "and_(HouseholdAuditEvent.household_id == HouseholdInvitation.household_id, "
            "HouseholdAuditEvent.invitation_id == HouseholdInvitation.id)"
        ),
        viewonly=True,
    )
