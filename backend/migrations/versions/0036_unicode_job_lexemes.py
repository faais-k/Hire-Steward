"""Preserve Unicode letters in PostgreSQL job search lexemes."""

from alembic import op


revision = "0036_unicode_job_lexemes"
down_revision = "0035_greenhouse_question_reviews"
branch_labels = None
depends_on = None


_OLD_BODY = """
    SELECT pg_catalog.to_tsvector(
        'pg_catalog.simple'::pg_catalog.regconfig,
        pg_catalog.regexp_replace(pg_catalog.lower(document), '[^[:alnum:]]+', ' ', 'g')
    )
"""

_NEW_BODY = """
    SELECT pg_catalog.to_tsvector(
        'pg_catalog.simple'::pg_catalog.regconfig,
        pg_catalog.lower(document)
    )
"""


def _replace_function(body: str) -> None:
    op.execute(f"""
        CREATE OR REPLACE FUNCTION hire_steward_job_lexemes(document text)
        RETURNS pg_catalog.tsvector LANGUAGE sql IMMUTABLE PARALLEL SAFE STRICT
        AS $$ {body} $$;
    """)
    # Function-backed indexes retain old lexemes until their expressions are rebuilt.
    op.execute("REINDEX INDEX ix_snapshots_search_fts")
    op.execute("REINDEX INDEX ix_subscriptions_employer_fts")


def upgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    _replace_function(_NEW_BODY)


def downgrade() -> None:
    if op.get_context().dialect.name != "postgresql":
        return
    _replace_function(_OLD_BODY)
