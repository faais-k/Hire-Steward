"""The shared fixture image must yield a new, migrated database each time."""

from alembic.config import Config
from alembic.script import ScriptDirectory
from sqlalchemy import select, text, update
from sqlalchemy.orm import Session

from backend.app.db.models import CandidateFact, CompensationPreference
from backend.app.services.candidate_evidence import create_fact
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


def test_migrated_fixture_does_not_commit_nested_writes_before_outer_transaction():
    engine = create_migrated_sqlite_engine()
    try:
        with Session(engine) as session:
            session.begin()
            create_fact(session, "SKILL", {"name": "Rollback fixture"})
            session.rollback()
        with Session(engine) as session:
            assert list(session.scalars(select(CandidateFact))) == []
    finally:
        engine.dispose()


def test_migrated_engines_start_at_head_with_independent_seed_rows():
    first = create_migrated_sqlite_engine()
    try:
        with first.begin() as connection:
            connection.execute(update(CompensationPreference).where(CompensationPreference.id == 1).values(amount=42))

        second = create_migrated_sqlite_engine()
        try:
            with second.connect() as connection:
                assert connection.scalar(text("SELECT version_num FROM alembic_version")) == (
                    ScriptDirectory.from_config(Config("backend/alembic.ini")).get_current_head()
                )
                assert connection.scalar(select(CompensationPreference.amount)) == 100_000
            with first.connect() as connection:
                assert connection.scalar(select(CompensationPreference.amount)) == 42
        finally:
            second.dispose()
    finally:
        first.dispose()
