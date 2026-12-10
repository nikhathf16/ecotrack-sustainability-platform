"""Add explicit factor applicability periods.

Revision ID: 20261204_0003
Revises: 20261204_0002
Create Date: 2026-12-04
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = "20261204_0003"
down_revision: Union[str, None] = "20261204_0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("emission_factors", sa.Column("valid_from", sa.Date(), nullable=True))
    op.add_column("emission_factors", sa.Column("valid_to", sa.Date(), nullable=True))
    op.execute(
        sa.text(
            "UPDATE emission_factors "
            "SET valid_from = '2025-04-01', valid_to = '2026-03-31' "
            "WHERE factor_code = 'grid_electricity_kwh' "
            "AND version = 'cea-v22.0-fy2025-26'"
        )
    )


def downgrade() -> None:
    op.drop_column("emission_factors", "valid_to")
    op.drop_column("emission_factors", "valid_from")
