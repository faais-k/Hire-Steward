"""Persist posting-scoped public form checkpoints and candidate handoff answers."""

from alembic import op
import sqlalchemy as sa

revision = "0035_greenhouse_question_reviews"
down_revision = "0034_standing_lever_authority"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "greenhouse_question_reviews",
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("snapshot_id", sa.String(36), sa.ForeignKey("job_posting_snapshots.id", ondelete="CASCADE"), nullable=False),
        sa.Column("form_sha256", sa.String(64), nullable=False),
        sa.Column("form", sa.JSON(), nullable=False),
        sa.Column("answers", sa.JSON(), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("observed_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM greenhouse_question_reviews LIMIT 1")).first():
        raise RuntimeError("Restore a compatible backup to preserve saved application questions and answers.")
    op.drop_table("greenhouse_question_reviews")
