"""Persist campaign pause and local daily start hour."""

from alembic import op
import sqlalchemy as sa

revision = "0033_campaign_operating_controls"
down_revision = "0032_gmail_drafts"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("local_campaign", sa.Column("paused", sa.Boolean(), nullable=False, server_default=sa.false()))
    op.add_column("local_campaign", sa.Column(
        "schedule_hour", sa.Integer(), sa.CheckConstraint("schedule_hour BETWEEN 0 AND 23", name="ck_local_campaign_hour"),
        nullable=False, server_default="23",
    ))


def downgrade():
    op.drop_column("local_campaign", "schedule_hour")
    op.drop_column("local_campaign", "paused")
