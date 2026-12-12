"""Persist revocable connection authority without provider credentials."""

from alembic import op
import sqlalchemy as sa

revision = "0029_integration_connections"
down_revision = "0028_submission_ledger"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "integration_connections",
        sa.Column("id", sa.String(36), primary_key=True),
        sa.Column("workspace_id", sa.String(36), sa.ForeignKey("workspace_identity.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("provider", sa.String(12), nullable=False),
        sa.Column("scope_sha256", sa.String(64)),
        sa.Column("epoch", sa.Integer(), nullable=False),
        sa.Column("revoked", sa.Boolean(), nullable=False),
        sa.UniqueConstraint("workspace_id", "provider", name="uq_connection_workspace_provider"),
        sa.CheckConstraint("provider IN ('GMAIL', 'LEVER') AND epoch > 0", name="ck_integration_connection"),
        sa.CheckConstraint("revoked OR scope_sha256 IS NOT NULL", name="ck_integration_connection_scope"),
    )
    with op.batch_alter_table("delivery_action_grants") as table:
        table.add_column(sa.Column("connection_id", sa.String(36)))
        table.add_column(sa.Column("connection_epoch", sa.Integer()))
        table.create_foreign_key("fk_delivery_grant_connection", "integration_connections", ["connection_id"], ["id"], ondelete="RESTRICT")
        table.create_check_constraint(
            "ck_delivery_grant_connection",
            "(connection_id IS NULL AND connection_epoch IS NULL) OR "
            "(connection_id IS NOT NULL AND connection_epoch IS NOT NULL AND connection_epoch > 0)",
        )


def downgrade():
    with op.batch_alter_table("delivery_action_grants") as table:
        table.drop_constraint("ck_delivery_grant_connection", type_="check")
        table.drop_constraint("fk_delivery_grant_connection", type_="foreignkey")
        table.drop_column("connection_epoch")
        table.drop_column("connection_id")
    op.drop_table("integration_connections")
