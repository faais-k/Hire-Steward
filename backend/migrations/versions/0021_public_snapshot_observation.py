"""Record the current snapshot observed by the approved public ATS transport."""

import sqlalchemy as sa
from alembic import op

revision = "0021_public_snapshot_observation"
down_revision = "0020_profile_revisions"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("job_postings", sa.Column("public_snapshot_observation", sa.JSON(), nullable=True))


def downgrade() -> None:
    op.drop_column("job_postings", "public_snapshot_observation")
