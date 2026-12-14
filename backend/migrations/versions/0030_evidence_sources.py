"""Persist authorized local evidence sources and reconciliation history."""

from alembic import op
import sqlalchemy as sa

revision = "0030_evidence_sources"
down_revision = "0029_integration_connections"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "registered_evidence_sources",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("path", sa.Text(), nullable=False),
        sa.Column("path_key", sa.String(64), nullable=False, unique=True),
        sa.Column("label", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("active", sa.Boolean(), nullable=False),
        sa.Column("extensions", sa.JSON(), nullable=False),
        sa.Column("next_sync_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_full_at", sa.DateTime(timezone=True)),
        sa.Column("task_id", sa.String(36)),
        sa.CheckConstraint("kind IN ('FOLDER', 'LOCAL_GIT')", name="ck_evidence_source_kind"),
    )
    op.create_index("ix_evidence_source_due", "registered_evidence_sources", ["active", "next_sync_at"])
    op.create_table(
        "registered_evidence_files",
        sa.Column("source_id", sa.String(36), sa.ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("relative_path", sa.String(700), primary_key=True),
        sa.Column("signature", sa.String(200), nullable=False),
        sa.Column("content_hash", sa.String(64), nullable=False),
        sa.Column("document_id", sa.String(36), sa.ForeignKey("candidate_documents.id", ondelete="RESTRICT")),
        sa.Column("error_code", sa.String(64)),
        sa.Column("active", sa.Boolean(), nullable=False),
    )
    op.create_table(
        "registered_evidence_runs",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("state", sa.String(20), nullable=False),
        sa.Column("revision", sa.String(64)),
        sa.Column("imported", sa.Integer(), nullable=False),
        sa.Column("removed", sa.Integer(), nullable=False),
        sa.Column("unchanged", sa.Integer(), nullable=False),
        sa.Column("errors", sa.Integer(), nullable=False),
        sa.Column("error_code", sa.String(64)),
    )
    op.create_index("ix_evidence_source_run_finished", "registered_evidence_runs", ["source_id", "finished_at"])


def downgrade():
    op.drop_table("registered_evidence_runs")
    op.drop_table("registered_evidence_files")
    op.drop_table("registered_evidence_sources")
