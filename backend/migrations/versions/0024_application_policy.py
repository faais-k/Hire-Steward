"""Persist workplace-specific compensation floors and an optional daily cap."""

from alembic import op
import sqlalchemy as sa

revision = "0024_application_policy"
down_revision = "0023_gmail_dispatches"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.batch_alter_table("compensation_preferences") as batch:
        batch.add_column(sa.Column("remote_compensation_floor_inr_monthly", sa.Numeric(17, 2)))
        batch.add_column(sa.Column("onsite_hybrid_compensation_floor_inr_monthly", sa.Numeric(17, 2)))
        batch.create_check_constraint(
            "ck_comp_preferences_workplace_floors",
            "(remote_compensation_floor_inr_monthly IS NULL AND onsite_hybrid_compensation_floor_inr_monthly IS NULL) "
            "OR (remote_compensation_floor_inr_monthly IS NOT NULL AND onsite_hybrid_compensation_floor_inr_monthly IS NOT NULL "
            "AND remote_compensation_floor_inr_monthly BETWEEN 0 AND 833333333333333.33 "
            "AND onsite_hybrid_compensation_floor_inr_monthly BETWEEN 0 AND 833333333333333.33)",
        )
    # An untouched seed with no user settings receives the new defaults. Stored
    # universal preferences and existing settings retain their original values.
    op.execute(sa.text(
        "UPDATE compensation_preferences "
        "SET remote_compensation_floor_inr_monthly = 25000, onsite_hybrid_compensation_floor_inr_monthly = 30000 "
        "WHERE id = 1 AND version = 1 AND amount = 100000 AND NOT EXISTS (SELECT 1 FROM user_settings)"
    ))
    with op.batch_alter_table("user_settings") as batch:
        batch.alter_column("same_company_cooldown_days", existing_type=sa.Integer(), server_default="14")
        batch.alter_column("daily_application_cap", existing_type=sa.Integer(), nullable=True, server_default=None)


def downgrade() -> None:
    op.execute(sa.text("UPDATE user_settings SET daily_application_cap = 5 WHERE daily_application_cap IS NULL"))
    op.execute(sa.text(
        "UPDATE compensation_preferences SET amount = 12 * CASE "
        "WHEN remote_compensation_floor_inr_monthly >= onsite_hybrid_compensation_floor_inr_monthly "
        "THEN remote_compensation_floor_inr_monthly ELSE onsite_hybrid_compensation_floor_inr_monthly END "
        "WHERE remote_compensation_floor_inr_monthly IS NOT NULL"
    ))
    with op.batch_alter_table("user_settings") as batch:
        batch.alter_column("daily_application_cap", existing_type=sa.Integer(), nullable=False, server_default="5")
        batch.alter_column("same_company_cooldown_days", existing_type=sa.Integer(), server_default="30")
    with op.batch_alter_table("compensation_preferences") as batch:
        batch.drop_constraint("ck_comp_preferences_workplace_floors", type_="check")
        batch.drop_column("onsite_hybrid_compensation_floor_inr_monthly")
        batch.drop_column("remote_compensation_floor_inr_monthly")
