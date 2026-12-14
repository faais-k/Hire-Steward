"""Bind scoped standing authorization to the existing Lever delivery ledger."""

from alembic import op
import sqlalchemy as sa

revision = "0034_standing_lever_authority"
down_revision = "0033_campaign_operating_controls"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "standing_lever_authorities",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace_identity.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("subscription_id", sa.String(36), sa.ForeignKey("employer_subscriptions.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("connection_id", sa.String(36), sa.ForeignKey("integration_connections.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("connection_epoch", sa.Integer(), nullable=False),
        sa.Column("site", sa.String(128), nullable=False),
        sa.Column("profile_revision", sa.Integer(), nullable=False),
        sa.Column("state", sa.String(12), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("daily_cap", sa.Integer(), nullable=False),
        sa.Column("minimum_fit", sa.Float(), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("workspace_id", "subscription_id", name="uq_standing_lever_subscription"),
        sa.CheckConstraint("state IN ('ACTIVE', 'PAUSED', 'REVOKED') AND revision > 0", name="ck_standing_lever_state"),
        sa.CheckConstraint("daily_cap BETWEEN 1 AND 25 AND minimum_fit BETWEEN 0 AND 1", name="ck_standing_lever_limits"),
    )
    op.create_table(
        "standing_lever_uses",
        sa.Column("attempt_id", sa.String(36), sa.ForeignKey("delivery_attempts.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("authority_id", sa.String(36), sa.ForeignKey("standing_lever_authorities.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("revision", sa.Integer(), nullable=False),
        sa.Column("day", sa.String(10), nullable=False),
    )
    op.create_index("ix_standing_lever_use_day", "standing_lever_uses", ["authority_id", "day"])


def downgrade():
    if op.get_bind().execute(sa.text("SELECT 1 FROM standing_lever_authorities LIMIT 1")).first():
        raise RuntimeError("Restore a compatible backup to preserve standing authority and its attempt history.")
    op.drop_table("standing_lever_uses")
    op.drop_table("standing_lever_authorities")
