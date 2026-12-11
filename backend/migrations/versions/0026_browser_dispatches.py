"""Persist one exact browser claim and receipt per posting."""

from alembic import op
import sqlalchemy as sa

revision = "0026_browser_dispatches"
down_revision = "0025_lever_dispatches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "browser_dispatches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("destination", sa.String(256), nullable=False),
        sa.Column("approval_sha256", sa.String(64), nullable=False),
        sa.Column("packet_fingerprint", sa.String(64), nullable=False),
        sa.Column("approval_expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("task_id", sa.String(36), sa.ForeignKey("background_tasks.id", ondelete="SET NULL"), unique=True),
        sa.Column("form_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("provider_application_id", sa.String(128)),
        sa.Column("receipt_sha256", sa.String(64)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("posting_id", name="uq_browser_dispatch_posting"),
        sa.UniqueConstraint("destination", "provider_application_id", name="uq_browser_dispatch_receipt"),
        sa.CheckConstraint("status IN ('QUEUED', 'CLAIMED', 'CONFIRMED', 'REJECTED', 'CONFIRMATION_UNKNOWN')", name="ck_browser_dispatch_status"),
    )
    op.create_index("ix_browser_dispatches_created", "browser_dispatches", ["created_at"])


def downgrade() -> None:
    op.drop_table("browser_dispatches")
