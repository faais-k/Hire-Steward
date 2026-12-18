"""Keep candidate browser questions and answers outside the delivery audit log."""

from alembic import op
import sqlalchemy as sa

revision = "0037_browser_question_reviews"
down_revision = "0036_unicode_job_lexemes"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "browser_question_reviews",
        sa.Column("plan_id", sa.String(36), sa.ForeignKey("submission_plans.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("channel", sa.String(24), primary_key=True),
        sa.Column("packet_fingerprint", sa.String(64), nullable=False),
        sa.Column("form_sha256", sa.String(64), nullable=False),
        sa.Column("question", sa.String(250), nullable=False),
        sa.Column("answer", sa.Text(), nullable=True),
        sa.Column("revision", sa.Integer(), nullable=False),
    )


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM browser_question_reviews LIMIT 1")).first():
        raise RuntimeError("Restore a compatible backup to preserve browser question reviews.")
    op.drop_table("browser_question_reviews")
