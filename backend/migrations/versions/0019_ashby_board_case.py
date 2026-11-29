"""Preserve exact spelling of public Ashby board identifiers."""

from alembic import op

revision = "0019_ashby_board_case"
down_revision = "0018_approval_provenance"
branch_labels = None
depends_on = None


def _replace_postgres_check(expression: str) -> None:
    # The legacy SQLite migration already allows mixed-case board names.
    if op.get_bind().dialect.name == "postgresql":
        op.drop_constraint("ck_subscriptions_handle_format", "employer_subscriptions", type_="check")
        op.create_check_constraint("ck_subscriptions_handle_format", "employer_subscriptions", expression)


def upgrade() -> None:
    _replace_postgres_check(
        "employer_handle ~ '^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$' "
        "AND (source_name = 'ashby' OR employer_handle = lower(employer_handle))"
    )


def downgrade() -> None:
    # PostgreSQL refuses this transaction if mixed-case subscriptions exist.
    _replace_postgres_check("employer_handle ~ '^[a-z0-9][a-z0-9_-]{0,127}$' AND employer_handle NOT IN ('.', '..')")
