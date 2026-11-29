"""Persist local interview rehearsal attempts."""

import sqlalchemy as sa
from alembic import op

revision = "0014_interview_attempts"
down_revision = "0013_user_settings_broadened"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "interview_attempts",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("question_id", sa.String(128), nullable=False),
        sa.Column("question_text", sa.Text(), nullable=False),
        sa.Column("category", sa.String(16), nullable=False),
        sa.Column("role", sa.String(128), nullable=False),
        sa.Column("job_posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="SET NULL")),
        sa.Column("candidate_answer", sa.Text(), nullable=False),
        sa.Column("evaluation", sa.JSON(), nullable=False),
        sa.Column("duration_seconds", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("duration_seconds BETWEEN 0 AND 86400", name="ck_interview_duration"),
    )
    op.create_index("ix_interview_attempts_created_at", "interview_attempts", ["created_at"])


def downgrade() -> None:
    op.drop_index("ix_interview_attempts_created_at", table_name="interview_attempts")
    op.drop_table("interview_attempts")
