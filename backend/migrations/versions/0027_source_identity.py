"""Add workspace-scoped posting identity projections and exact public read permissions."""

from uuid import uuid4

from alembic import op
import sqlalchemy as sa

revision = "0027_source_identity"
down_revision = "0026_browser_dispatches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    workspace = op.create_table(
        "workspace_identity",
        sa.Column("singleton", sa.Integer(), primary_key=True),
        sa.Column("id", sa.String(36), nullable=False, unique=True),
        sa.CheckConstraint("singleton = 1", name="ck_workspace_identity_singleton"),
    )
    op.bulk_insert(workspace, [{"singleton": 1, "id": str(uuid4())}])
    op.create_table(
        "canonical_jobs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace_identity.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(32)),
        sa.Column("region", sa.String(16)),
        sa.Column("tenant_key", sa.String(128)),
        sa.Column("native_posting_id", sa.String(128)),
        sa.Column("identity_key", sa.String(64)),
        sa.Column("provenance_hash", sa.String(64)),
        sa.UniqueConstraint("id", "workspace_id", name="uq_canonical_job_workspace"),
        sa.UniqueConstraint("workspace_id", "provider", "region", "tenant_key", "native_posting_id", name="uq_canonical_job_native"),
        sa.UniqueConstraint("workspace_id", "identity_key", name="uq_canonical_job_key"),
        sa.CheckConstraint(
            "(provider IS NULL AND region IS NULL AND tenant_key IS NULL AND native_posting_id IS NULL "
            "AND identity_key IS NULL AND provenance_hash IS NULL) OR "
            "(provider IS NOT NULL AND region IS NOT NULL AND tenant_key IS NOT NULL AND native_posting_id IS NOT NULL "
            "AND identity_key IS NOT NULL AND provenance_hash IS NOT NULL)", name="ck_canonical_job_identity",
        ),
    )
    op.create_table(
        "job_identity_aliases",
        sa.Column("posting_id", sa.String(36), sa.ForeignKey("job_postings.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("workspace_id", sa.String(36), nullable=False),
        sa.Column("canonical_job_id", sa.String(36), nullable=False),
        sa.Column("state", sa.String(16), nullable=False),
        sa.Column("possible_key", sa.String(64)),
        sa.Column("witness_hash", sa.String(64), nullable=False),
        sa.Column("checked_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.ForeignKeyConstraint(["canonical_job_id", "workspace_id"], ["canonical_jobs.id", "canonical_jobs.workspace_id"],
                                ondelete="RESTRICT", name="fk_job_alias_workspace"),
        sa.CheckConstraint("state IN ('UNRESOLVED', 'POSSIBLE', 'VERIFIED', 'REJECTED')", name="ck_job_alias_state"),
        sa.CheckConstraint("version >= 1", name="ck_job_alias_version"),
    )
    op.create_index("ix_job_alias_canonical", "job_identity_aliases", ["workspace_id", "canonical_job_id"])
    op.execute("INSERT INTO canonical_jobs (id, workspace_id) "
               "SELECT p.id, w.id FROM job_postings p CROSS JOIN workspace_identity w WHERE w.singleton = 1")
    op.execute("INSERT INTO job_identity_aliases (posting_id, workspace_id, canonical_job_id, state, witness_hash) "
               "SELECT p.id, c.workspace_id, c.id, 'UNRESOLVED', p.current_raw_hash FROM job_postings p "
               "JOIN canonical_jobs c ON c.id = p.id")
    op.create_table(
        "capability_permissions",
        sa.Column("subscription_id", sa.String(36), sa.ForeignKey("employer_subscriptions.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("operation", sa.String(32), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace_identity.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("region", sa.String(16), nullable=False),
        sa.Column("tenant_key", sa.String(128), nullable=False),
        sa.Column("channel", sa.String(24), nullable=False),
        sa.Column("contract_version", sa.String(24), nullable=False),
        sa.Column("endpoint", sa.String(512), nullable=False),
        sa.Column("method", sa.String(8), nullable=False),
        sa.Column("principal", sa.String(24), nullable=False),
        sa.Column("review_digest", sa.String(64), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("revoked_at", sa.DateTime(timezone=True)),
        sa.Column("revision", sa.Integer(), nullable=False, server_default="1"),
        sa.CheckConstraint("operation IN ('DISCOVER_LIST', 'READ_QUESTIONS')", name="ck_capability_read_only"),
        sa.CheckConstraint("channel = 'PUBLIC_API' AND principal = 'LOCAL_OPERATOR' AND method = 'GET'",
                           name="ck_capability_read_authority"),
        sa.CheckConstraint("expires_at >= approved_at AND revision >= 1", name="ck_capability_window"),
    )
    op.create_index("ix_capability_provider", "capability_permissions", ["provider"])


def downgrade() -> None:
    op.drop_table("capability_permissions")
    op.drop_table("job_identity_aliases")
    op.drop_table("canonical_jobs")
    op.drop_table("workspace_identity")
