"""Persist paid AI approvals and reservations."""

import sqlalchemy as sa
from alembic import op

revision = "0015_ai_spend_approvals"
down_revision = "0014_interview_attempts"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "ai_spend_approvals",
        sa.Column("token_digest", sa.String(64), primary_key=True),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("task", sa.String(128), nullable=False),
        sa.Column("approved_micros", sa.BigInteger(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("reserved_micros", sa.BigInteger()),
        sa.Column("settled_micros", sa.BigInteger()),
        sa.CheckConstraint("approved_micros >= 0", name="ck_ai_spend_approved_amount"),
        sa.CheckConstraint(
            "reserved_micros IS NULL OR (reserved_micros >= 0 AND reserved_micros <= approved_micros)",
            name="ck_ai_spend_reserved_amount",
        ),
        sa.CheckConstraint(
            "settled_micros IS NULL OR (reserved_micros IS NOT NULL AND settled_micros >= 0)",
            name="ck_ai_spend_settled_amount",
        ),
    )


def downgrade() -> None:
    op.drop_table("ai_spend_approvals")
