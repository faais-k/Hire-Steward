"""Record exactly one durable Lever attempt per posting."""

from alembic import op
import sqlalchemy as sa

revision = "0025_lever_dispatches"
down_revision = "0024_application_policy"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "lever_dispatches",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("submission_sha256", sa.String(64), nullable=False),
        sa.Column("resume_pdf_sha256", sa.String(64), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("provider_application_id", sa.String(128)),
        sa.Column("error_code", sa.String(64)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint("posting_id", name="uq_lever_dispatch_posting"),
        sa.CheckConstraint("status IN ('CLAIMED', 'CONFIRMED', 'REJECTED', 'CONFIRMATION_UNKNOWN')", name="ck_lever_dispatch_status"),
    )
    op.create_index("ix_lever_dispatches_created", "lever_dispatches", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_lever_dispatches_created", table_name="lever_dispatches")
    op.drop_table("lever_dispatches")
