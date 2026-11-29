"""Expand simulated_receipt from VARCHAR(128) to Text to support full receipts.

Revision ID: 0012_expand_simulated_receipt
Revises: 0011_plan_frozen_material
Create Date: 2026-11-16
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0012_expand_simulated_receipt"
down_revision: str | None = "0011_plan_frozen_material"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("application_attempts") as batch_op:
        batch_op.alter_column(
            "simulated_receipt",
            existing_type=sa.String(length=128),
            type_=sa.Text(),
            existing_nullable=True,
        )


def downgrade() -> None:
    # Fail explicitly if any existing receipt exceeds 128 characters to prevent silent data truncation
    conn = op.get_bind()
    long_receipts = conn.execute(
        sa.text("SELECT COUNT(*) FROM application_attempts WHERE length(simulated_receipt) > 128")
    ).scalar()
    if long_receipts and long_receipts > 0:
        raise RuntimeError(
            f"Cannot downgrade migration 0012: {long_receipts} application attempt(s) contain "
            "simulated receipts exceeding 128 characters. Downgrading would cause data truncation."
        )
    with op.batch_alter_table("application_attempts") as batch_op:
        batch_op.alter_column(
            "simulated_receipt",
            existing_type=sa.Text(),
            type_=sa.String(length=128),
            existing_nullable=True,
        )
