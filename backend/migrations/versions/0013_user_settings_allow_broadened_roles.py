"""Add allow_broadened_roles column to user_settings table.

Revision ID: 0013_user_settings_allow_broadened_roles
Revises: 0012_expand_simulated_receipt
Create Date: 2026-11-17
"""

from typing import Sequence

from alembic import op
import sqlalchemy as sa


revision: str = "0013_user_settings_broadened"
down_revision: str | None = "0012_expand_simulated_receipt"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    with op.batch_alter_table("user_settings") as batch_op:
        batch_op.add_column(
            sa.Column(
                "allow_broadened_roles",
                sa.Boolean(),
                server_default=sa.text("false"),
                nullable=False,
            )
        )


def downgrade() -> None:
    with op.batch_alter_table("user_settings") as batch_op:
        batch_op.drop_column("allow_broadened_roles")
