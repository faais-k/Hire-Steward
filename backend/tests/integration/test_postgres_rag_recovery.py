"""Verify local RAG cache recovery with canonical PostgreSQL evidence."""

from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from conftest import PostgresDatabase, local_headers, upgrade
from backend.tests.evidence_fixtures import seed_legacy_verified_fact
from backend.app.api.routes import ai_router
from backend.app.main import create_app
from backend.app.services.candidate_evidence import create_fact, reject_fact
from backend.app.services.rag_retrieval import CandidateTruthRAG
from backend.app.services.vector_store import PersistentVectorStore, VectorIndexUnavailable, VectorSyncService


@pytest.mark.postgres
def test_answer_question_rebuilds_from_verified_postgres_facts(
    postgres_database: PostgresDatabase, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
) -> None:
    upgrade(postgres_database)
    store = PersistentVectorStore(tmp_path / "vectors")
    monkeypatch.setattr(ai_router, "rag_service", CandidateTruthRAG(store))
    with postgres_database.session_factory() as session:
        old = create_fact(session, fact_type="SKILL", value={"name": "Docker"}).id
        seed_legacy_verified_fact(session, old)

    app = create_app(session_factory=postgres_database.session_factory, enable_background_services=False)
    with TestClient(app) as client:
        def answer(question: str) -> dict:
            response = client.post("/api/v1/ai/answer-question", headers=local_headers(), json={"question": question})
            assert response.status_code == 200, response.text
            return response.json()

        assert answer("Docker")["fact_ids"] == [old]
        assert store.get()["ids"] == [old]

        # Replace the canonical set in another session while keeping the same index row count.
        with postgres_database.session_factory() as session:
            new = create_fact(session, fact_type="SKILL", value={"name": "Kubernetes"}).id
            seed_legacy_verified_fact(session, new)
            reject_fact(session, old)
        assert answer("Docker")["source"] == "NONE"
        assert answer("Kubernetes")["fact_ids"] == [new]
        assert store.get()["ids"] == [new]

        store.close()
        (store.chroma_dir / "chroma.sqlite3").write_bytes(b"unreadable derived index")
        assert answer("Kubernetes")["source"] == "VERIFIED_EVIDENCE"
        assert store.get()["ids"] == [new]

        def rebuild() -> int:
            with postgres_database.session_factory() as session:
                return VectorSyncService(store).rebuild_from_postgres(session)

        with ThreadPoolExecutor(max_workers=2) as workers:
            first = workers.submit(rebuild)
            second = workers.submit(rebuild)
            assert (first.result(timeout=20), second.result(timeout=20)) == (1, 1)
        assert store.get()["ids"] == [new]

        def index_unavailable():
            raise VectorIndexUnavailable("unable to open database file")

        monkeypatch.setattr(store, "_open_collection", index_unavailable)
        assert answer("Kubernetes")["fact_ids"] == [new]
        assert answer("Docker")["source"] == "NONE"
        store.close()
