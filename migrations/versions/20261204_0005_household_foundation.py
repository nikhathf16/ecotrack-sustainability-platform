"""Add household foundation tables and audit immutability.

Revision ID: 20261204_0005
Revises: 20261204_0004
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision: str = "20261204_0005"
down_revision: Union[str, None] = "20261204_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "households",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("region", sa.String(length=100), nullable=True),
        sa.Column("country_code", sa.String(length=2), nullable=True),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("created_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "name = btrim(name)",
            name="ck_households_name_trimmed",
        ),
        sa.CheckConstraint(
            "char_length(name) BETWEEN 2 AND 100",
            name="ck_households_name_length",
        ),
        sa.CheckConstraint(
            "country_code IS NULL OR country_code ~ '^[A-Z]{2}$'",
            name="ck_households_country_code",
        ),
        sa.ForeignKeyConstraint(
            ["created_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_households_created_by_user", "households", ["created_by_user_id"])
    op.create_index("ix_households_is_active_id", "households", ["is_active", "id"])

    op.create_table(
        "household_memberships",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("household_id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=True),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role IN ('owner', 'administrator', 'member')",
            name="ck_household_memberships_role",
        ),
        sa.CheckConstraint(
            "status IN ('active', 'revoked')",
            name="ck_household_memberships_status",
        ),
        sa.CheckConstraint(
            "joined_at IS NOT NULL",
            name="ck_household_memberships_joined",
        ),
        sa.CheckConstraint(
            "status != 'active' OR revoked_at IS NULL",
            name="ck_household_memberships_active_revoked_at",
        ),
        sa.CheckConstraint(
            "status != 'revoked' OR revoked_at IS NOT NULL",
            name="ck_household_memberships_revoked_timestamp",
        ),
        sa.CheckConstraint(
            "status != 'revoked' OR revoked_at >= joined_at",
            name="ck_household_memberships_revoked_after_joined",
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "household_id",
            "id",
            name="uq_household_membership_household_id",
        ),
    )
    op.create_index(
        "uq_active_household_membership",
        "household_memberships",
        ["household_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'active'"),
    )
    op.create_index(
        "uq_active_household_owner",
        "household_memberships",
        ["household_id"],
        unique=True,
        postgresql_where=sa.text("role = 'owner' AND status = 'active'"),
    )
    op.create_index(
        "ix_household_memberships_household_status",
        "household_memberships",
        ["household_id", "status"],
    )
    op.create_index(
        "ix_household_memberships_user_status",
        "household_memberships",
        ["user_id", "status"],
    )
    op.create_index(
        "ix_household_memberships_household_user_status",
        "household_memberships",
        ["household_id", "user_id", "status"],
    )

    op.create_table(
        "household_invitations",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("household_id", sa.Uuid(), nullable=False),
        sa.Column("invited_user_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=20), nullable=False),
        sa.Column("status", sa.String(length=20), nullable=False),
        sa.Column("invited_by_user_id", sa.Uuid(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("accepted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("rejected_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "role IN ('administrator', 'member')",
            name="ck_household_invitations_role",
        ),
        sa.CheckConstraint(
            "status IN ('pending', 'accepted', 'rejected', 'revoked', 'expired')",
            name="ck_household_invitations_status",
        ),
        sa.CheckConstraint(
            "expires_at >= created_at",
            name="ck_household_invitations_expiry",
        ),
        sa.CheckConstraint(
            "status != 'pending' OR "
            "(accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_pending_terminal",
        ),
        sa.CheckConstraint(
            "status != 'accepted' OR "
            "(accepted_at IS NOT NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_accepted_terminal",
        ),
        sa.CheckConstraint(
            "status != 'rejected' OR "
            "(accepted_at IS NULL AND rejected_at IS NOT NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_rejected_terminal",
        ),
        sa.CheckConstraint(
            "status != 'revoked' OR "
            "(accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NOT NULL)",
            name="ck_household_invitations_revoked_terminal",
        ),
        sa.CheckConstraint(
            "status != 'expired' OR "
            "(accepted_at IS NULL AND rejected_at IS NULL AND revoked_at IS NULL)",
            name="ck_household_invitations_expired_terminal",
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invited_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["invited_by_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint(
            "household_id",
            "id",
            name="uq_household_invitation_household_id",
        ),
    )
    op.create_index(
        "uq_pending_household_invitation",
        "household_invitations",
        ["household_id", "invited_user_id"],
        unique=True,
        postgresql_where=sa.text("status = 'pending'"),
    )
    op.create_index(
        "ix_household_invitations_household_status",
        "household_invitations",
        ["household_id", "status"],
    )
    op.create_index(
        "ix_household_invitations_user_status",
        "household_invitations",
        ["invited_user_id", "status"],
    )
    op.create_index(
        "ix_household_invitations_status_expires",
        "household_invitations",
        ["status", "expires_at"],
    )

    op.create_table(
        "household_audit_events",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("household_id", sa.Uuid(), nullable=False),
        sa.Column("actor_user_id", sa.Uuid(), nullable=False),
        sa.Column("target_user_id", sa.Uuid(), nullable=True),
        sa.Column("membership_id", sa.Uuid(), nullable=True),
        sa.Column("invitation_id", sa.Uuid(), nullable=True),
        sa.Column("event_type", sa.String(length=40), nullable=False),
        sa.Column("old_role", sa.String(length=20), nullable=True),
        sa.Column("new_role", sa.String(length=20), nullable=True),
        sa.Column("metadata", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "event_type IN ("
            "'household_created', 'household_updated', 'membership_created', "
            "'invitation_created', 'invitation_expired', 'invitation_accepted', "
            "'invitation_rejected', 'invitation_revoked', 'membership_revoked', "
            "'membership_left', 'role_changed', 'ownership_transferred')",
            name="ck_household_audit_event_type",
        ),
        sa.ForeignKeyConstraint(
            ["household_id"],
            ["households.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["actor_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["target_user_id"],
            ["users.id"],
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["household_id", "membership_id"],
            [
                "household_memberships.household_id",
                "household_memberships.id",
            ],
            name="fk_audit_membership_household",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["household_id", "invitation_id"],
            [
                "household_invitations.household_id",
                "household_invitations.id",
            ],
            name="fk_audit_invitation_household",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        "ix_household_audit_household_created",
        "household_audit_events",
        ["household_id", "created_at"],
    )
    op.create_index(
        "ix_household_audit_actor_created",
        "household_audit_events",
        ["actor_user_id", "created_at"],
    )
    op.create_index(
        "ix_household_audit_target_created",
        "household_audit_events",
        ["target_user_id", "created_at"],
    )
    op.create_index(
        "ix_household_audit_membership_created",
        "household_audit_events",
        ["membership_id", "created_at"],
    )
    op.create_index(
        "ix_household_audit_invitation_created",
        "household_audit_events",
        ["invitation_id", "created_at"],
    )
    op.create_index(
        "ix_household_audit_event_created",
        "household_audit_events",
        ["event_type", "created_at"],
    )

    op.execute(
        sa.text(
            """
            CREATE FUNCTION ecotrack_reject_household_audit_mutation()
            RETURNS trigger
            LANGUAGE plpgsql
            AS $$
            BEGIN
                RAISE EXCEPTION 'household audit events are append-only';
            END;
            $$;
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_household_audit_no_update
            BEFORE UPDATE ON household_audit_events
            FOR EACH ROW
            EXECUTE FUNCTION ecotrack_reject_household_audit_mutation();
            """
        )
    )
    op.execute(
        sa.text(
            """
            CREATE TRIGGER trg_household_audit_no_delete
            BEFORE DELETE ON household_audit_events
            FOR EACH ROW
            EXECUTE FUNCTION ecotrack_reject_household_audit_mutation();
            """
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_household_audit_no_delete "
            "ON household_audit_events"
        )
    )
    op.execute(
        sa.text(
            "DROP TRIGGER IF EXISTS trg_household_audit_no_update "
            "ON household_audit_events"
        )
    )
    op.execute(
        sa.text(
            "DROP FUNCTION IF EXISTS ecotrack_reject_household_audit_mutation()"
        )
    )

    op.drop_index(
        "ix_household_audit_event_created",
        table_name="household_audit_events",
    )
    op.drop_index(
        "ix_household_audit_invitation_created",
        table_name="household_audit_events",
    )
    op.drop_index(
        "ix_household_audit_membership_created",
        table_name="household_audit_events",
    )
    op.drop_index(
        "ix_household_audit_target_created",
        table_name="household_audit_events",
    )
    op.drop_index(
        "ix_household_audit_actor_created",
        table_name="household_audit_events",
    )
    op.drop_index(
        "ix_household_audit_household_created",
        table_name="household_audit_events",
    )
    op.drop_table("household_audit_events")

    op.drop_index(
        "ix_household_invitations_status_expires",
        table_name="household_invitations",
    )
    op.drop_index(
        "ix_household_invitations_user_status",
        table_name="household_invitations",
    )
    op.drop_index(
        "ix_household_invitations_household_status",
        table_name="household_invitations",
    )
    op.drop_index(
        "uq_pending_household_invitation",
        table_name="household_invitations",
    )
    op.drop_table("household_invitations")

    op.drop_index(
        "ix_household_memberships_household_user_status",
        table_name="household_memberships",
    )
    op.drop_index(
        "ix_household_memberships_user_status",
        table_name="household_memberships",
    )
    op.drop_index(
        "ix_household_memberships_household_status",
        table_name="household_memberships",
    )
    op.drop_index(
        "uq_active_household_owner",
        table_name="household_memberships",
    )
    op.drop_index(
        "uq_active_household_membership",
        table_name="household_memberships",
    )
    op.drop_table("household_memberships")

    op.drop_index("ix_households_is_active_id", table_name="households")
    op.drop_index("ix_households_created_by_user", table_name="households")
    op.drop_table("households")
