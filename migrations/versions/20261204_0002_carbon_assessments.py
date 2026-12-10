"""Add carbon factors and user-owned assessments.

Revision ID: 20261204_0002
Revises: 20241204_0001
Create Date: 2026-12-04
"""
import uuid
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261204_0002"
down_revision: Union[str, None] = "20241204_0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

CEA_SOURCE_URL = "https://cea.nic.in/api/cdm-report-version/view-excel/en/83"


def upgrade() -> None:
    op.create_table(
        "emission_factors",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("factor_code", sa.String(length=100), nullable=False),
        sa.Column("version", sa.String(length=40), nullable=False),
        sa.Column("domain", sa.String(length=40), nullable=False),
        sa.Column("factor_value", sa.Numeric(precision=16, scale=9), nullable=False),
        sa.Column("activity_unit", sa.String(length=40), nullable=False),
        sa.Column("emissions_unit", sa.String(length=40), nullable=False),
        sa.Column("geography", sa.String(length=120), nullable=False),
        sa.Column("reference_period", sa.String(length=40), nullable=False),
        sa.Column("source_name", sa.String(length=255), nullable=False),
        sa.Column("source_url", sa.String(length=500), nullable=False),
        sa.Column("source_version", sa.String(length=40), nullable=False),
        sa.Column("methodology", sa.String(length=500), nullable=False),
        sa.Column("is_current", sa.Boolean(), nullable=False),
        sa.CheckConstraint("factor_value >= 0", name="ck_emission_factors_value_nonnegative"),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("factor_code", "version", name="uq_emission_factors_code_version"),
    )
    op.create_index("ix_emission_factors_factor_code", "emission_factors", ["factor_code"])
    op.create_index("ix_emission_factors_domain", "emission_factors", ["domain"])
    op.create_index(
        "uq_emission_factors_one_current",
        "emission_factors",
        ["factor_code"],
        unique=True,
        postgresql_where=sa.text("is_current"),
        sqlite_where=sa.text("is_current = 1"),
    )

    op.create_table(
        "carbon_assessments",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("user_id", sa.Uuid(), nullable=False),
        sa.Column("period_start", sa.Date(), nullable=False),
        sa.Column("period_end", sa.Date(), nullable=False),
        sa.Column("activity_data", sa.JSON(), nullable=False),
        sa.Column("domain_results", sa.JSON(), nullable=False),
        sa.Column("total_kg_co2", sa.Numeric(precision=16, scale=6), nullable=True),
        sa.Column("coverage_status", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "coverage_status IN ('complete', 'partial', 'unavailable')",
            name="ck_carbon_assessments_coverage_status",
        ),
        sa.CheckConstraint(
            "total_kg_co2 IS NULL OR total_kg_co2 >= 0",
            name="ck_carbon_assessments_total_nonnegative",
        ),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"], ondelete="CASCADE"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_carbon_assessments_user_id", "carbon_assessments", ["user_id"])

    factors = sa.table(
        "emission_factors",
        sa.column("id", sa.Uuid()),
        sa.column("factor_code", sa.String()),
        sa.column("version", sa.String()),
        sa.column("domain", sa.String()),
        sa.column("factor_value", sa.Numeric(16, 9)),
        sa.column("activity_unit", sa.String()),
        sa.column("emissions_unit", sa.String()),
        sa.column("geography", sa.String()),
        sa.column("reference_period", sa.String()),
        sa.column("source_name", sa.String()),
        sa.column("source_url", sa.String()),
        sa.column("source_version", sa.String()),
        sa.column("methodology", sa.String()),
        sa.column("is_current", sa.Boolean()),
    )
    op.bulk_insert(
        factors,
        [
            {
                "id": uuid.UUID("9288adf1-d4c2-4473-9c4a-000000000022"),
                "factor_code": "grid_electricity_kwh",
                "version": "cea-v22.0-fy2025-26",
                "domain": "home_energy",
                "factor_value": 0.675098683,
                "activity_unit": "kWh",
                "emissions_unit": "kgCO2",
                "geography": "India unified grid",
                "reference_period": "FY 2025-26",
                "source_name": "Central Electricity Authority, CO2 Baseline Database Version 22.0",
                "source_url": CEA_SOURCE_URL,
                "source_version": "22.0",
                "methodology": (
                    "Weighted average emission factor including renewable energy and "
                    "grid-connected captive generation, adjusted for cross-border electricity transfers; "
                    "0.675098683 tCO2/MWh converted to 0.675098683 kgCO2/kWh."
                ),
                "is_current": True,
            }
        ],
    )


def downgrade() -> None:
    op.drop_index("ix_carbon_assessments_user_id", table_name="carbon_assessments")
    op.drop_table("carbon_assessments")
    op.drop_index("ix_emission_factors_domain", table_name="emission_factors")
    op.drop_index("ix_emission_factors_factor_code", table_name="emission_factors")
    op.drop_index("uq_emission_factors_one_current", table_name="emission_factors")
    op.drop_table("emission_factors")
