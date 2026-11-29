"""Preserve the current candidate profile as the first local revision."""

from alembic import op
import sqlalchemy as sa

revision = "0020_profile_revisions"
down_revision = "0019_ashby_board_case"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column(
        "candidate_profiles", sa.Column("revision", sa.Integer, nullable=False, server_default="0"),
    )
    op.create_table(
        "candidate_profile_revisions",
        sa.Column("profile_id", sa.String(36), sa.ForeignKey("candidate_profiles.id", ondelete="CASCADE"), primary_key=True),
        sa.Column("revision", sa.Integer, primary_key=True),
        sa.Column("snapshot", sa.JSON, nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    sqlite = op.get_context().dialect.name == "sqlite"
    fields = ["'name', name", "'headline', headline", "'summary', summary", "'completeness_score', completeness_score"]
    for column in ("contact_info", "education", "employment", "projects", "skills", "certifications"):
        value = f"json({column})" if sqlite else column
        fields.append(f"'{column}', {value}")
    constructor = "json_object" if sqlite else "json_build_object"
    op.execute("UPDATE candidate_profiles SET revision = 1")
    op.execute(
        "INSERT INTO candidate_profile_revisions (profile_id, revision, snapshot, updated_at) "
        f"SELECT id, revision, {constructor}({', '.join(fields)}), updated_at FROM candidate_profiles"
    )


def downgrade() -> None:
    op.drop_table("candidate_profile_revisions")
    op.drop_column("candidate_profiles", "revision")
