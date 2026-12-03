"""Unit tests for Persistent Vector Store and PostgreSQL Fact Synchronization (FR-29)."""

from __future__ import annotations

import math
from collections.abc import Iterator
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.tests.evidence_fixtures import seed_legacy_verified_fact
from backend.app.db.models import CandidateDocument, CandidateDocumentVersion, CandidateFact, CandidateFactEvidence
from backend.app.domain.candidate_evidence import FactType, FactVerificationState
from backend.app.services.candidate_evidence import create_fact, verify_fact, reject_fact
from backend.app.services.vector_store import (
    DEFAULT_EMBEDDING_DIM,
    PersistentVectorStore,
    VectorIndexUnavailable,
    VectorSyncService,
    cosine_similarity,
    generate_deterministic_embedding,
)


@pytest.fixture
def temp_vector_store(tmp_path: Path) -> Iterator[PersistentVectorStore]:
    store = PersistentVectorStore(storage_dir=tmp_path / "vec_test")
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def db_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateDocument.__table__.create(engine)
    CandidateDocumentVersion.__table__.create(engine)
    CandidateFact.__table__.create(engine)
    CandidateFactEvidence.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


def test_generate_deterministic_embedding() -> None:
    """Verify deterministic unit-normalized vector generation."""
    emb1 = generate_deterministic_embedding("Python programming language", dimension=128)
    emb2 = generate_deterministic_embedding("Python programming language", dimension=128)
    emb3 = generate_deterministic_embedding("Frontend React UI development", dimension=128)

    assert len(emb1) == 128
    # Exact reproducibility
    assert emb1 == emb2
    # Semantic difference
    assert emb1 != emb3

    # Check L2 unit normalization (norm ~= 1.0)
    norm = math.sqrt(sum(x * x for x in emb1))
    assert math.isclose(norm, 1.0, rel_tol=1e-4)

    # Cosine similarity self vs other
    sim_self = cosine_similarity(emb1, emb1)
    sim_diff = cosine_similarity(emb1, emb3)
    assert math.isclose(sim_self, 1.0, rel_tol=1e-4)
    assert sim_diff < 0.99


def test_persistent_vector_store_crud(temp_vector_store: PersistentVectorStore) -> None:
    """Verify add, get, query, delete, count, and wipe operations on vector store."""
    store = temp_vector_store

    assert store.count() == 0

    # Add records
    doc_ids = ["fact_py", "fact_sql", "fact_react"]
    documents = [
        "Skill: Python backend development with FastAPI",
        "Skill: PostgreSQL database performance tuning",
        "Skill: React TypeScript frontend engineering",
    ]
    metadatas = [
        {"fact_type": "SKILL", "verification_state": "USER_VERIFIED"},
        {"fact_type": "SKILL", "verification_state": "DOCUMENT_SUPPORTED"},
        {"fact_type": "SKILL", "verification_state": "UNREVIEWED"},
    ]
    store.add(ids=doc_ids, documents=documents, metadatas=metadatas)

    assert store.count() == 3

    # Get by ID
    res = store.get(ids=["fact_py"])
    assert len(res["ids"]) == 1
    assert res["ids"][0] == "fact_py"
    assert "FastAPI" in res["documents"][0]
    assert res["metadatas"][0]["model_id"] == store.model_id
    assert res["metadatas"][0]["dimension"] == store.dimension
    assert res["metadatas"][0]["normalized"] is True

    # Get with where filter
    filtered = store.get(where={"verification_state": "USER_VERIFIED"})
    assert len(filtered["ids"]) == 1
    assert filtered["ids"][0] == "fact_py"

    # Query by similarity
    query_res = store.query(query_texts=["FastAPI Python web services"], n_results=2)
    top_ids = query_res["ids"][0]
    assert len(top_ids) == 2
    assert top_ids[0] == "fact_py"  # Python should rank first
    assert query_res["distances"][0][0] < query_res["distances"][0][1]

    # Delete record
    store.delete(ids=["fact_react"])
    assert store.count() == 2
    assert "fact_react" not in store.get()["ids"]

    # Wipe
    store.wipe()
    assert store.count() == 0


def test_chroma_vectors_are_readable_by_a_new_process(tmp_path: Path) -> None:
    import subprocess
    import sys

    store = PersistentVectorStore(tmp_path)
    store.add(ids=["verified-1"], documents=["Skill: PostgreSQL"], metadatas=[{"fact_type": "SKILL"}])
    store.close()
    check = """
import sys
import chromadb
from chromadb.config import Settings

with chromadb.PersistentClient(path=sys.argv[1], settings=Settings(anonymized_telemetry=False)) as client:
    collection = client.get_collection("facts", embedding_function=None)
    result = collection.get(ids=["verified-1"], include=["documents", "embeddings", "metadatas"])
    assert result["documents"] == ["Skill: PostgreSQL"]
    assert result["metadatas"][0]["fact_type"] == "SKILL"
    assert len(result["embeddings"][0]) == 128
"""
    subprocess.run([sys.executable, "-c", check, str(tmp_path / "chroma-v1")], check=True, timeout=30)


def test_chroma_ignores_ambient_client_implementation(
    temp_vector_store: PersistentVectorStore, monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("CHROMA_API_IMPL", "unsupported.fixture.Client")
    temp_vector_store.add(ids=["local"], documents=["Skill: PostgreSQL"])
    assert temp_vector_store.get()["ids"] == ["local"]


def test_vector_sync_service_lifecycle(temp_vector_store: PersistentVectorStore, db_session: Session) -> None:
    """Verify synchronization on fact creation, verification, and rejection."""
    sync_service = VectorSyncService(vector_store=temp_vector_store)

    # 1. Create UNREVIEWED fact -> sync_fact skips unreviewed facts from active truth index
    fact1 = create_fact(
        db_session,
        fact_type="SKILL",
        value={"name": "Docker Containerization"},
    )
    indexed1 = sync_service.sync_fact(db_session, fact1.id)
    assert indexed1 is False
    assert temp_vector_store.count() == 0

    # 2. Verify fact -> sync_fact indexes verified fact
    seed_legacy_verified_fact(db_session, fact1.id)
    indexed2 = sync_service.sync_fact(db_session, fact1.id)
    assert indexed2 is True
    assert temp_vector_store.count() == 1

    stored = temp_vector_store.get(ids=[fact1.id])
    assert stored["metadatas"][0]["verification_state"] == "USER_VERIFIED"
    assert stored["metadatas"][0]["source_content_hash"] is not None

    # 3. Reject fact -> sync_fact removes rejected fact from vector index
    reject_fact(db_session, fact1.id)
    indexed3 = sync_service.sync_fact(db_session, fact1.id)
    assert indexed3 is False
    assert temp_vector_store.count() == 0


def test_full_rebuild_from_postgres(temp_vector_store: PersistentVectorStore, db_session: Session) -> None:
    """Verify index can be 100% rebuilt from database facts and recover from corruption."""
    sync_service = VectorSyncService(vector_store=temp_vector_store)

    # Create 3 facts: 2 verified, 1 unreviewed
    f1 = create_fact(db_session, fact_type="SKILL", value={"name": "Kubernetes"})
    seed_legacy_verified_fact(db_session, f1.id)

    f2 = create_fact(db_session, fact_type="EMPLOYMENT", value={"title": "Staff Engineer", "employer": "Acme Corp"})
    seed_legacy_verified_fact(db_session, f2.id)

    f3 = create_fact(db_session, fact_type="PROJECT", value={"name": "Autonomous Search Agent"})
    # f3 remains UNREVIEWED

    # Rebuild from database
    count = sync_service.rebuild_from_postgres(db_session)
    assert count == 2
    assert temp_vector_store.count() == 2

    assert set(temp_vector_store.get()["ids"]) == {f1.id, f2.id}
    temp_vector_store.wipe()
    assert temp_vector_store.count() == 0
    assert sync_service.check_and_recover_index(db_session) is True
    assert temp_vector_store.count() == 2


def test_rebuild_recovers_damaged_native_index(
    temp_vector_store: PersistentVectorStore, db_session: Session,
) -> None:
    store = temp_vector_store
    fact = create_fact(db_session, fact_type="SKILL", value={"name": "PostgreSQL"})
    seed_legacy_verified_fact(db_session, fact.id)
    ids = [f"fixture-{index}" for index in range(1100)]
    vector = generate_deterministic_embedding("Synthetic fixture")
    store.add(ids=ids, documents=["Synthetic fixture"] * len(ids), embeddings=[vector] * len(ids))
    assert store.query(query_embeddings=[vector], n_results=1)["ids"][0]
    store.close()

    headers = list(store.chroma_dir.rglob("header.bin"))
    assert len(headers) == 1
    headers[0].write_bytes(b"damaged native index, isolated test")
    damaged = store.chroma_dir

    assert VectorSyncService(store).check_and_recover_index(db_session)
    assert store.get()["ids"] == [fact.id]
    assert store.chroma_dir != damaged and damaged.is_dir()
    store.close()
    reopened = PersistentVectorStore(store.storage_dir)
    try:
        assert reopened.get()["ids"] == [fact.id]
    finally:
        reopened.close()


def test_unavailable_canonical_store_preserves_last_index(
    temp_vector_store: PersistentVectorStore, db_session: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_vector_store.add(ids=["prior"], documents=["Last indexed fact"])
    sync = VectorSyncService(temp_vector_store)

    def fail_query(*args, **kwargs):
        raise OperationalError("Cannot read candidate facts", {}, RuntimeError("disconnected"))

    monkeypatch.setattr(db_session, "scalars", fail_query)
    with pytest.raises(OperationalError):
        sync.rebuild_from_postgres(db_session)
    assert sync.check_and_recover_index(db_session) is False
    assert temp_vector_store.get()["ids"] == ["prior"]


def test_rebuild_rolls_back_failed_index_write(
    temp_vector_store: PersistentVectorStore, db_session: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    temp_vector_store.add(ids=["prior"], documents=["Last indexed fact"])
    fact = create_fact(db_session, fact_type="SKILL", value={"name": "PostgreSQL"})
    seed_legacy_verified_fact(db_session, fact.id)
    def fail_write(*args, **kwargs):
        raise VectorIndexUnavailable("fixture write failure")

    monkeypatch.setattr(temp_vector_store._open_collection(), "upsert", fail_write)
    with pytest.raises(VectorIndexUnavailable, match="fixture write failure"):
        VectorSyncService(temp_vector_store).rebuild_from_postgres(db_session)
    assert temp_vector_store.get()["ids"] == ["prior"]
