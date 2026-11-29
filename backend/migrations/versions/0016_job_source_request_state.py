"""Persist public job source rate limits and provider pauses."""

import sqlalchemy as sa
from alembic import op

revision = "0016_job_source_request_state"
down_revision = "0015_ai_spend_approvals"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "job_source_request_state",
        sa.Column(
            "source_name",
            sa.String(32),
            sa.ForeignKey("job_sources.source_name", ondelete="RESTRICT"),
            primary_key=True,
        ),
        sa.Column("request_times", sa.JSON(), nullable=False),
        sa.Column("blocked_until", sa.Float(), nullable=False),
        sa.CheckConstraint("blocked_until >= 0", name="ck_job_source_request_state_blocked"),
    )


def downgrade() -> None:
    op.drop_table("job_source_request_state")
