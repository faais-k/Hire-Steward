"""Bind reviewed packets and trusted compensation to their source evidence."""

from alembic import op
import sqlalchemy as sa


revision = "0018_approval_provenance"
down_revision = "0017_job_lexical_search"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job_postings", sa.Column("compensation_provenance", sa.JSON(), nullable=True))
    op.add_column("submission_plans", sa.Column("review_evidence", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("submission_plans", "review_evidence")
    op.drop_column("job_postings", "compensation_provenance")
