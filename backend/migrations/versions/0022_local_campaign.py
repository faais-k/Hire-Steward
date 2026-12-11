"""Persist revocable local campaign settings and per-posting review outcomes."""

import sqlalchemy as sa
from alembic import op

revision = "0022_local_campaign"
down_revision = "0021_public_snapshot_observation"
branch_labels = None
depends_on = None


def upgrade() -> None:
    campaign = op.create_table(
        "local_campaign",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("enabled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("scheduled", sa.Boolean(), server_default=sa.false(), nullable=False),
        sa.Column("revision", sa.Integer(), server_default="1", nullable=False),
        sa.Column("candidate_limit", sa.Integer(), server_default="25", nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("id = 'default'", name="ck_local_campaign_singleton"),
        sa.CheckConstraint("revision >= 1", name="ck_local_campaign_revision"),
        sa.CheckConstraint("candidate_limit BETWEEN 1 AND 100", name="ck_local_campaign_limit"),
        sa.CheckConstraint("NOT scheduled OR enabled", name="ck_local_campaign_schedule_permission"),
    )
    op.bulk_insert(campaign, [{"id": "default"}])
    op.create_table(
        "campaign_candidates",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("campaign_revision", sa.Integer(), nullable=False),
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="CASCADE"), nullable=False),
        sa.Column(
            "snapshot_id", sa.String(36), sa.ForeignKey("job_posting_snapshots.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("stage", sa.String(24), nullable=False),
        sa.Column("reason_code", sa.String(80)),
        sa.Column("fit_tier", sa.String(40)),
        sa.Column("fit_score", sa.Float()),
        sa.Column("resume_markdown", sa.Text()),
        sa.Column("cover_letter_markdown", sa.Text()),
        sa.Column("fact_hashes", sa.JSON()),
        sa.Column("created_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("campaign_revision", "posting_id", "snapshot_id", name="uq_campaign_candidate_snapshot"),
        sa.CheckConstraint(
            "stage IN ('DISCOVERED', 'MATCHED', 'POLICY_CHECKED', 'READY_FOR_REVIEW', "
            "'REVIEW_REQUIRED', 'BLOCKED', 'STALE', 'STOPPED')",
            name="ck_campaign_candidate_stage",
        ),
    )
    op.create_index("ix_campaign_candidates_updated", "campaign_candidates", ["updated_at", "id"])


def downgrade() -> None:
    op.drop_index("ix_campaign_candidates_updated", table_name="campaign_candidates")
    op.drop_table("campaign_candidates")
    op.drop_table("local_campaign")
