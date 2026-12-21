"""Unit tests for Candidate Truth RAG Retrieval, Confidentiality Masking, and Zero Hallucination (FR-32)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import OperationalError
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.tests.evidence_fixtures import attach_text_source, seed_legacy_verified_fact
from backend.app.adapters.storage import EvidenceStorage
from backend.app.evidence_config import EvidenceSettings
from backend.app.db.models import (
    AuditEvent,
    CandidateDocument,
    CandidateDocumentVersion,
    CandidateDocumentBlob,
    CandidateEvidenceStorageReservation,
    CandidateEvidenceStorageUsage,
    CandidateFact,
    CandidateFactEvidence,
    CandidateProfile,
)
from backend.app.domain.candidate_evidence import FactType, FactVerificationState
from backend.app.services.candidate_evidence import create_fact, reject_fact
from backend.app.services.rag_retrieval import (
    CandidateTruthRAG,
    RAGResponse,
    mask_confidential_and_pii,
)
from backend.app.services.vector_store import (
    PersistentVectorStore,
    VectorIndexUnavailable,
    VectorSyncService,
    generate_deterministic_embedding,
)


@pytest.fixture
def temp_vector_store(tmp_path: Path) -> Iterator[PersistentVectorStore]:
    store = PersistentVectorStore(storage_dir=tmp_path / "rag_vec_test")
    try:
        yield store
    finally:
        store.close()


@pytest.fixture
def rag_session() -> Session:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateDocument.__table__.create(engine)
    CandidateDocumentBlob.__table__.create(engine)
    CandidateEvidenceStorageReservation.__table__.create(engine)
    CandidateEvidenceStorageUsage.__table__.create(engine)
    AuditEvent.__table__.create(engine)
    CandidateDocumentVersion.__table__.create(engine)
    CandidateFact.__table__.create(engine)
    CandidateFactEvidence.__table__.create(engine)
    CandidateProfile.__table__.create(engine)
    factory = sessionmaker(bind=engine)
    session = factory()
    session.add(CandidateEvidenceStorageUsage(id=1, committed_bytes=0, reserved_bytes=0, version=1))
    session.commit()
    yield session
    session.close()


def test_mask_confidential_and_pii() -> None:
    """Verify confidential project names, employers, and candidate PII are replaced."""
    text = (
        "Alice Smith built Project Orion for Acme Defense Systems. "
        "Contact: alice.smith@example.com, Phone: +1-555-432-1098, GitHub: https://github.com/alicesmith"
    )

    sanitized, masked = mask_confidential_and_pii(
        text,
        candidate_name="Alice Smith",
        confidential_project_names=["Project Orion"],
        confidential_employers=["Acme Defense Systems"],
    )

    assert "[CONFIDENTIAL_PROJECT_1]" in sanitized
    assert "Project Orion" not in sanitized
    assert "[REDACTED_EMPLOYER]" in sanitized
    assert "Acme Defense Systems" not in sanitized
    assert "[EMAIL_REDACTED]" in sanitized
    assert "alice.smith@example.com" not in sanitized
    assert "[PHONE_REDACTED]" in sanitized
    assert "[URL_REDACTED]" in sanitized
    assert "[CANDIDATE_NAME]" in sanitized
    assert len(masked) >= 4


def test_rag_zero_hallucination_on_ungrounded_query(temp_vector_store: PersistentVectorStore, rag_session: Session) -> None:
    """Verify RAG returns INSUFFICIENT_DATA and explicit evidence gaps for ungrounded topic."""
    # Seed verified facts on Python and Databases
    f1 = create_fact(rag_session, fact_type="SKILL", value={"name": "Python Programming"})
    seed_legacy_verified_fact(rag_session, f1.id)

    sync_service = VectorSyncService(temp_vector_store)
    sync_service.rebuild_from_postgres(rag_session)

    rag = CandidateTruthRAG(store=temp_vector_store)

    # Ask about Quantum Cryptography (completely ungrounded in candidate facts)
    response: RAGResponse = rag.query_and_synthesize(
        session=rag_session,
        question="Describe your background in Quantum Cryptography and Post-Quantum Algorithms.",
    )

    # Must NOT hallucinate claims
    assert response.status == "INSUFFICIENT_DATA"
    assert response.source == "NONE"
    assert response.confidence == 0.0
    assert response.answer == ""
    assert len(response.evidence_gaps) > 0
    assert "Quantum Cryptography" in response.evidence_gaps[0]
    assert response.fact_ids == []


def test_rag_grounded_query_with_coordinate_provenance(
    temp_vector_store: PersistentVectorStore, rag_session: Session, tmp_path: Path,
) -> None:
    """Verify grounded retrieval returns verified claims and byte-span provenance."""
    # 1. Create verified skill fact
    fact = create_fact(
        rag_session,
        fact_type="SKILL",
        value={"name": "FastAPI", "years": 4, "text": "Architected high-throughput REST APIs with FastAPI"},
    )
    seed_legacy_verified_fact(rag_session, fact.id)

    # 2. Attach a saved, active source passage.
    storage = EvidenceStorage(EvidenceSettings(storage_root=tmp_path / "evidence"))
    ev = attach_text_source(rag_session, storage, fact.id, "Architected high-throughput REST APIs with FastAPI")
    rag_session.commit()

    # Sync into vector index
    sync_service = VectorSyncService(temp_vector_store)
    sync_service.rebuild_from_postgres(rag_session)

    rag = CandidateTruthRAG(store=temp_vector_store)

    response = rag.query_and_synthesize(
        session=rag_session,
        question="What experience do you have with FastAPI backend frameworks?",
    )

    assert response.status == "GROUNDED"
    assert response.source == "VERIFIED_EVIDENCE"
    assert response.confidence == 1.0
    assert fact.id in response.fact_ids
    assert "FastAPI" in response.answer

    # Verify coordinate provenance
    assert len(response.provenance) == 1
    prov = response.provenance[0]
    assert prov["fact_id"] == fact.id
    assert prov["document_version_id"] == ev.document_version_id
    assert prov["byte_start"] == 0
    assert prov["byte_end"] == len("Architected high-throughput REST APIs with FastAPI".encode())
    assert prov["evidence_hash"] == ev.evidence_hash


def test_rag_confidential_project_protection(temp_vector_store: PersistentVectorStore, rag_session: Session) -> None:
    """Verify confidential project names are masked in synthesized RAG response."""
    fact = create_fact(
        rag_session,
        fact_type="PROJECT",
        value={
            "name": "ClassifiedStealthProject",
            "is_confidential": True,
            "description": "Distributed real-time anomaly detection system.",
            "technologies": ["Python", "Kafka"],
        },
    )
    seed_legacy_verified_fact(rag_session, fact.id)

    sync_service = VectorSyncService(temp_vector_store)
    sync_service.rebuild_from_postgres(rag_session)

    rag = CandidateTruthRAG(store=temp_vector_store)

    response = rag.query_and_synthesize(
        session=rag_session,
        question="Tell me about your real-time anomaly detection projects.",
    )

    assert response.status == "GROUNDED"
    # Project name must be masked
    assert "ClassifiedStealthProject" not in response.answer
    assert "[CONFIDENTIAL_PROJECT_1]" in response.answer
    assert response.masked_entities == ["PROJECT:[CONFIDENTIAL_PROJECT_1]"]


def test_rag_reconciles_missing_and_same_size_index(
    temp_vector_store: PersistentVectorStore, rag_session: Session,
) -> None:
    prior = create_fact(rag_session, fact_type="SKILL", value={"name": "Docker"})
    seed_legacy_verified_fact(rag_session, prior.id)
    rag = CandidateTruthRAG(store=temp_vector_store)

    assert rag.query_and_synthesize(rag_session, "Docker").fact_ids == [prior.id]
    assert temp_vector_store.get()["ids"] == [prior.id]

    replacement = create_fact(rag_session, fact_type="SKILL", value={"name": "Kubernetes"})
    seed_legacy_verified_fact(rag_session, replacement.id)
    reject_fact(rag_session, prior.id)

    assert rag.query_and_synthesize(rag_session, "Docker").status == "INSUFFICIENT_DATA"
    assert rag.query_and_synthesize(rag_session, "Kubernetes").fact_ids == [replacement.id]
    assert temp_vector_store.get()["ids"] == [replacement.id]

    # A restored or older index can contain the right IDs and still contain incorrect values.
    old_record = temp_vector_store.get()
    temp_vector_store.add(ids=[replacement.id], documents=["Skill: Old value"], metadatas=old_record["metadatas"])
    assert rag.query_and_synthesize(rag_session, "Kubernetes").fact_ids == [replacement.id]
    assert temp_vector_store.get()["documents"] == ["Skill: Kubernetes"]

    # Select a missing generation without renaming Windows-held native index files.
    old_generation = temp_vector_store.chroma_dir
    temp_vector_store.quarantine()
    assert old_generation.is_dir()
    assert not temp_vector_store.chroma_dir.exists()
    assert rag.query_and_synthesize(rag_session, "Kubernetes").fact_ids == [replacement.id]
    assert temp_vector_store.get()["ids"] == [replacement.id]


def test_rag_uses_canonical_facts_when_derived_store_is_unavailable(
    temp_vector_store: PersistentVectorStore, rag_session: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    fact = create_fact(rag_session, fact_type="SKILL", value={"name": "PostgreSQL"})
    seed_legacy_verified_fact(rag_session, fact.id)

    def fail_to_open():
        raise VectorIndexUnavailable("unable to open database file")

    monkeypatch.setattr(temp_vector_store, "_open_collection", fail_to_open)
    response = CandidateTruthRAG(store=temp_vector_store).query_and_synthesize(rag_session, "PostgreSQL")
    assert response.status == "GROUNDED"
    assert response.fact_ids == [fact.id]


def test_rag_uses_index_order_before_limiting_verified_claims(
    temp_vector_store: PersistentVectorStore, rag_session: Session,
) -> None:
    early = create_fact(rag_session, fact_type="SKILL", value={
        "name": "PostgreSQL backup archival snapshot retention restore policy and storage operations",
    })
    seed_legacy_verified_fact(rag_session, early.id)
    nearest = create_fact(rag_session, fact_type="SKILL", value={"name": "PostgreSQL"})
    seed_legacy_verified_fact(rag_session, nearest.id)

    response = CandidateTruthRAG(store=temp_vector_store).query_and_synthesize(
        rag_session, "Skill: PostgreSQL", top_k=1,
    )

    assert response.fact_ids == [nearest.id]


def test_rag_does_not_treat_canonical_database_failure_as_empty_evidence(
    temp_vector_store: PersistentVectorStore, rag_session: Session, monkeypatch: pytest.MonkeyPatch,
) -> None:
    def unavailable(*args, **kwargs):
        raise OperationalError("fixture database read failed", {}, RuntimeError("unavailable"))

    monkeypatch.setattr(rag_session, "scalars", unavailable)
    with pytest.raises(OperationalError):
        CandidateTruthRAG(store=temp_vector_store).query_and_synthesize(rag_session, "PostgreSQL")


@pytest.mark.parametrize(
    "corruption", ["unnormalized", "wrong-but-normalized"],
)
def test_rag_rebuilds_same_count_embedding_corruption(
    temp_vector_store: PersistentVectorStore, rag_session: Session, corruption: str,
) -> None:
    fact = create_fact(rag_session, fact_type="SKILL", value={"name": "PostgreSQL"})
    seed_legacy_verified_fact(rag_session, fact.id)
    VectorSyncService(temp_vector_store).rebuild_from_postgres(rag_session)
    embedding = temp_vector_store.get()["embeddings"][0]
    invalid = ([2 * value for value in embedding] if corruption == "unnormalized"
               else generate_deterministic_embedding("Wrong source"))
    temp_vector_store._open_collection().update(ids=[fact.id], embeddings=[invalid])

    response = CandidateTruthRAG(store=temp_vector_store).query_and_synthesize(rag_session, "PostgreSQL")

    assert response.fact_ids == [fact.id]
    assert temp_vector_store.count() == 1
    assert temp_vector_store.get()["embeddings"] == [embedding]
