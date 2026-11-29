"""Exercise the indexed lexical path through the isolated PostgreSQL API."""

from datetime import timedelta
from uuid import uuid4

from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
import pytest
from sqlalchemy import event, func, inspect, select

from conftest import local_headers, upgrade
from backend.app.db.models import JobPosting, JobPostingSnapshot
from backend.app.main import create_app


pytestmark = pytest.mark.postgres


def test_job_search_uses_gin_and_ranks_latest_snapshot_after_upgrade(postgres_database):
    upgrade(postgres_database)
    app = create_app(session_factory=postgres_database.session_factory, enable_background_services=False)
    with TestClient(app) as client:
        def intake(title, workplace="remote", lists=None, company="Search Contract Lab"):
            response = client.post(
                "/api/v1/jobs/intake",
                headers=local_headers(),
                json={
                    "title": title, "company": company, "workplace_type": workplace,
                    "description": "Maintain reliable deployments for distributed production workloads.",
                    "lists_json": lists,
                },
            )
            assert response.status_code == 201, response.text
            return response.json()["id"]

        first_id = intake("Queue Latency Engineer")
        second_id = intake("Release Engineer", lists=[
            {"title": "Required Qualifications", "items": ["Test queue worker leases using C++"]},
        ])
        intake("Queue Latency Researcher", "onsite")
        superseded_id = intake("Old ArchiveKeyword")
        employer_id = intake("Platform Engineer", company="Zephyr Systems")

        with postgres_database.session_factory() as session:
            old = session.scalar(select(JobPostingSnapshot).where(JobPostingSnapshot.posting_id == superseded_id))
            fields = {
                column.name: getattr(old, column.name)
                for column in JobPostingSnapshot.__table__.columns
            }
            fields.update(
                id=str(uuid4()), source_raw_hash="e" * 64, title="Updated Archive Engineer",
                captured_at=old.captured_at + timedelta(minutes=1),
            )
            session.add(JobPostingSnapshot(**fields))
            session.get(JobPosting, superseded_id).current_raw_hash = fields["source_raw_hash"]
            session.commit()

        with postgres_database.engine.begin() as connection:
            config = Config("backend/alembic.ini")
            config.attributes["connection"] = connection
            command.downgrade(config, "0016_job_source_request_state")
        upgrade(postgres_database)
        emitted_queries = []
        snapshot_loads = []

        def capture(_connection, _cursor, statement, parameters, _context, _many):
            if "to_tsquery" in statement:
                emitted_queries.append((statement, parameters))
            if statement.startswith("SELECT DISTINCT ON (job_posting_snapshots.posting_id)"):
                snapshot_loads.append(statement)

        event.listen(postgres_database.engine, "before_cursor_execute", capture)
        try:
            result = client.get("/api/v1/jobs", params={"search": "queue latency", "workplace_type": "remote"})
        finally:
            event.remove(postgres_database.engine, "before_cursor_execute", capture)

        assert result.status_code == 200, result.text
        assert [item["id"] for item in result.json()["items"]] == [first_id, second_id]
        assert all(item["search_scores"]["bm25_score"] > 0 for item in result.json()["items"])
        assert all(item["search_scores"]["dense_score"] is not None for item in result.json()["items"])
        rebuilt = client.post("/api/v1/ai/vector/rebuild", headers=local_headers())
        assert rebuilt.status_code == 200, rebuilt.text
        assert rebuilt.json()["indexed_jobs"] == 5
        vectors = client.get("/api/v1/ai/vector/status", headers=local_headers())
        assert vectors.json()["storage_engine"] == "chroma"
        assert vectors.json()["job_vector_count"] == 5
        assert len(emitted_queries) == 1
        assert len(snapshot_loads) == 1
        statement, parameters = emitted_queries[0]
        with postgres_database.engine.begin() as connection:
            # Check eligibility for the API statement independent of the small fixture's scan costs.
            connection.exec_driver_sql("SET LOCAL enable_seqscan = off")
            connection.exec_driver_sql("SET LOCAL enable_indexscan = off")
            plan = connection.exec_driver_sql("EXPLAIN (FORMAT JSON) " + statement, parameters).scalar_one()
        assert "ix_snapshots_search_fts" in str(plan)
        assert "ix_subscriptions_employer_fts" in str(plan)

        def search(query, **params):
            response = client.get("/api/v1/jobs", params={"search": query, **params})
            assert response.status_code == 200, response.text
            return response.json()

        assert search("ArchiveKeyword")["items"] == []
        assert [item["id"] for item in search("Zephyr")["items"]] == [employer_id]
        assert [item["id"] for item in search("Zephyr Platform")["items"]] == [employer_id]
        assert [item["id"] for item in search("C++")["items"]] == [second_id]
        assert [item["id"] for item in search("++")["items"]] == [second_id]
        assert search("")["total"] == 5
        page = search("queue latency", workplace_type="remote", offset=1, limit=1)
        assert page["total"] == 2
        assert [item["id"] for item in page["items"]] == [second_id]

        new_id = intake("Cluster Retention Straße Engineer")
        assert [item["id"] for item in search("retenti")["items"]] == [new_id]
        assert [item["id"] for item in search("STRAßE")["items"]] == [new_id]
        assert search("tention")["items"] == []
        assert search("STRASSE")["items"] == []

        with postgres_database.engine.begin() as connection:
            config = Config("backend/alembic.ini")
            config.attributes["connection"] = connection
            command.downgrade(config, "0016_job_source_request_state")
            inspector = inspect(connection)
            assert "ix_snapshots_search_fts" not in {
                index["name"] for index in inspector.get_indexes("job_posting_snapshots")
            }
            assert "ix_subscriptions_employer_fts" not in {
                index["name"] for index in inspector.get_indexes("employer_subscriptions")
            }
            assert connection.exec_driver_sql(
                "SELECT proname FROM pg_proc WHERE pronamespace = current_schema()::regnamespace "
                "AND proname IN ('hire_steward_job_lexemes', 'hire_steward_snapshot_lexemes')"
            ).all() == []
            assert connection.scalar(select(func.count()).select_from(JobPostingSnapshot)) == 7

        upgrade(postgres_database)
        assert [item["id"] for item in search("retenti")["items"]] == [new_id]
