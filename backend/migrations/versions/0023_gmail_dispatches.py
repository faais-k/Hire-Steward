"""Persist exact Gmail consent and one delivery outcome per posting."""

from alembic import op
import sqlalchemy as sa

revision = "0023_gmail_dispatches"
down_revision = "0022_local_campaign"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "gmail_dispatches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("recipient", sa.String(254), nullable=False),
        sa.Column("subject", sa.String(200), nullable=False),
        sa.Column("message_sha256", sa.String(64), nullable=False),
        sa.Column("body_sha256", sa.String(64), nullable=False),
        sa.Column("attachment_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("provider_message_id", sa.String(256)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("posting_id", name="uq_gmail_dispatch_posting"),
        sa.CheckConstraint("status IN ('CLAIMED', 'ACCEPTED', 'REJECTED', 'CONFIRMATION_UNKNOWN')", name="ck_gmail_dispatch_status"),
    )
    op.create_index("ix_gmail_dispatches_created", "gmail_dispatches", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_gmail_dispatches_created", table_name="gmail_dispatches")
    op.drop_table("gmail_dispatches")
