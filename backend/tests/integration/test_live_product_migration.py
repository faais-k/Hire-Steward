"""Upgrade a populated candidate workspace in a disposable PostgreSQL schema."""
import pytest
from sqlalchemy import text

from backend.tests.integration.conftest import upgrade


@pytest.mark.postgres
def test_operating_migration_preserves_existing_enabled_campaign(postgres_database):
    upgrade(postgres_database, "0031_repository_sources")
    with postgres_database.engine.begin() as connection:
        connection.execute(text("UPDATE local_campaign SET enabled = true, scheduled = true, revision = 13 WHERE id = 'default'"))
    upgrade(postgres_database, "0033_campaign_operating_controls")
    with postgres_database.engine.begin() as connection:
        state = connection.execute(text(
            "SELECT enabled, scheduled, paused, schedule_hour, revision FROM local_campaign WHERE id = 'default'"
        )).one()
        assert state == (True, True, False, 23, 13)
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0033_campaign_operating_controls"
        assert connection.scalar(text("SELECT count(*) FROM gmail_drafts")) == 0

    upgrade(postgres_database)
    with postgres_database.engine.begin() as connection:
        state = connection.execute(text(
            "SELECT enabled, scheduled, paused, schedule_hour, revision FROM local_campaign WHERE id = 'default'"
        )).one()
        assert state == (True, True, False, 23, 13)
        assert connection.scalar(text("SELECT count(*) FROM standing_lever_authorities")) == 0
        assert connection.scalar(text("SELECT count(*) FROM greenhouse_question_reviews")) == 0
        assert connection.scalar(text("SELECT count(*) FROM browser_question_reviews")) == 0
        assert connection.scalar(text("SELECT version_num FROM alembic_version")) == "0037_browser_question_reviews"
