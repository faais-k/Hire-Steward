"""Index local job and employer lexical retrieval in PostgreSQL."""

from alembic import op

revision = "0017_job_lexical_search"
down_revision = "0016_job_source_request_state"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    op.execute("""
        CREATE FUNCTION hire_steward_job_lexemes(document text)
        RETURNS pg_catalog.tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
        AS $$
            SELECT pg_catalog.to_tsvector(
                'pg_catalog.simple'::pg_catalog.regconfig,
                pg_catalog.regexp_replace(pg_catalog.lower(document), '[^[:alnum:]]+', ' ', 'g')
            )
        $$;
        """)
    op.execute("""
        CREATE FUNCTION hire_steward_snapshot_lexemes(
            title text, location text, team text, department text, requirements json, description text
        )
        RETURNS pg_catalog.tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE
        RETURN hire_steward_job_lexemes(
            title || ' ' || coalesce(location, '') || ' ' || coalesce(team, '') || ' '
            || coalesce(department, '') || ' ' || left(CAST(requirements AS text), 50000)
            || ' ' || left(description, 50000)
        );
        """)
    op.execute("""
        CREATE INDEX ix_snapshots_search_fts ON job_posting_snapshots USING gin (
            hire_steward_snapshot_lexemes(title, location, team, department, lists_json, description_plain)
        );
        """)
    op.execute("""
        CREATE INDEX ix_subscriptions_employer_fts ON employer_subscriptions USING gin (
            hire_steward_job_lexemes(employer_handle)
        );
        """)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return

    op.drop_index("ix_subscriptions_employer_fts", table_name="employer_subscriptions")
    op.drop_index("ix_snapshots_search_fts", table_name="job_posting_snapshots")
    op.execute("DROP FUNCTION hire_steward_snapshot_lexemes(text, text, text, text, json, text)")
    op.execute("DROP FUNCTION hire_steward_job_lexemes(text)")
