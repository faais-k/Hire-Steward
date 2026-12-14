"""Add exact GitHub selections and immutable source observations."""

from alembic import op
import sqlalchemy as sa

revision = "0031_repository_sources"
down_revision = "0030_evidence_sources"
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table("registered_evidence_sources") as table:
        table.drop_constraint("ck_evidence_source_kind", type_="check")
        table.create_check_constraint("ck_evidence_source_kind", "kind IN ('FOLDER', 'LOCAL_GIT', 'GITHUB_PUBLIC', 'GITHUB_PRIVATE')")
        table.add_column(sa.Column("selected_paths", sa.JSON(), nullable=False, server_default=sa.text("'[]'")))
        table.add_column(sa.Column("last_revision", sa.String(64)))
    op.create_table(
        "registered_evidence_observations",
        sa.Column("version_id", sa.String(36), sa.ForeignKey("candidate_document_versions.id", ondelete="RESTRICT"), primary_key=True),
        sa.Column("source_id", sa.String(36), sa.ForeignKey("registered_evidence_sources.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("relative_path", sa.String(700), nullable=False),
        sa.Column("provider_revision", sa.String(64)),
        sa.Column("content_hash", sa.String(64), nullable=False),
    )


def downgrade():
    op.drop_table("registered_evidence_observations")
    with op.batch_alter_table("registered_evidence_sources") as table:
        table.drop_column("last_revision")
        table.drop_column("selected_paths")
        table.drop_constraint("ck_evidence_source_kind", type_="check")
        table.create_check_constraint("ck_evidence_source_kind", "kind IN ('FOLDER', 'LOCAL_GIT')")
