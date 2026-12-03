"""Unit tests for Interview Simulator service, router, rubric scoring, and CSRF protection."""

from __future__ import annotations

import hashlib
from typing import Generator
from uuid import uuid4
import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session, sessionmaker


from backend.app.db.models import (
    CandidateFact,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
    UserSettingsModel,
)
from backend.app.domain.candidate_evidence import FactVerificationState
from backend.app.main import create_app
from backend.app.services.interview_simulator import (
    CANONICAL_INTERVIEW_ROLES,
    evaluate_interview_answer,
    generate_interview_questions,
)
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine


@pytest.fixture
def db_engine_and_factory():
    engine = create_migrated_sqlite_engine()

    session_factory = sessionmaker(autocommit=False, autoflush=False, bind=engine)
    return engine, session_factory


@pytest.fixture
def in_memory_session(db_engine_and_factory) -> Generator[Session, None, None]:
    _, session_factory = db_engine_and_factory
    session = session_factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture
def test_client(db_engine_and_factory) -> Generator[TestClient, None, None]:
    _, session_factory = db_engine_and_factory
    app = create_app(session_factory=session_factory)
    with TestClient(app, base_url="http://localhost") as client:
        yield client


class TestInterviewSimulatorService:
    def test_generate_questions_default_role(self, in_memory_session: Session) -> None:
        questions, job_title = generate_interview_questions(in_memory_session, role="AI Engineer", count=3)
        assert len(questions) == 3
        assert job_title is None
        for q in questions:
            assert q.role == "AI Engineer"
            assert q.id
            assert q.text
            assert q.category in {"technical", "behavioral", "situational"}
            assert len(q.rubric_criteria) == 4
            assert "Technical Depth" in q.rubric_criteria

    def test_generate_questions_all_canonical_roles(self, in_memory_session: Session) -> None:
        for role in CANONICAL_INTERVIEW_ROLES:
            questions, _ = generate_interview_questions(in_memory_session, role=role, count=2)
            assert len(questions) == 2
            assert all(q.role == role for q in questions)

    def test_generate_questions_category_filter(self, in_memory_session: Session) -> None:
        questions, _ = generate_interview_questions(
            in_memory_session, role="AI/backend", category="behavioral", count=1
        )
        assert len(questions) == 1
        assert questions[0].category == "behavioral"

    def test_generate_questions_job_grounded(self, in_memory_session: Session) -> None:
        sub = EmployerSubscription(
            id=str(uuid4()),
            source_name="greenhouse",
            employer_handle="deepmind-ai",
            display_name="DeepMind AI",
            is_enabled=True,
        )
        in_memory_session.add(sub)

        posting = JobPosting(
            id=str(uuid4()),
            subscription_id=sub.id,
            posting_id="gh_ai_eng_456",
            current_raw_hash="1" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid4()),
        )
        in_memory_session.add(posting)

        snapshot = JobPostingSnapshot(
            id=str(uuid4()),
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=posting.last_seen_run_id,
            source_raw_hash="1" * 64,
            title="Senior Staff AI Engineer",
            description_plain="Build high-performance LLM RAG pipelines and vector search.",
            workplace_type="Remote",
            location="Bengaluru",
        )
        in_memory_session.add(snapshot)
        in_memory_session.commit()

        questions, job_title = generate_interview_questions(
            in_memory_session, role="AI Engineer", job_id=posting.id, count=2
        )
        assert job_title == "Senior Staff AI Engineer"
        assert len(questions) == 2
        assert any("Senior Staff AI Engineer" in q.text for q in questions)
        assert all("DeepMind AI" in question.text and sub.id not in question.text for question in questions)

    def test_evaluate_empty_answer(self, in_memory_session: Session) -> None:
        result = evaluate_interview_answer(
            session=in_memory_session,
            question_id="q_test_1",
            question_text="How do you handle vector search latency?",
            category="technical",
            candidate_answer="",
            role="AI Engineer",
        )
        assert result.score == 0
        assert result.category_scores["technical_depth"] == 0
        assert result.category_scores["clarity_structure"] == 0
        assert result.category_scores["relevance"] == 0
        assert result.category_scores["evidence_grounding"] == 0
        assert len(result.gaps) > 0
        assert result.evaluation_mode == "OFFLINE_MOCK"
        assert result.cost_usd == 0.0

    def test_evaluate_substantive_technical_answer(self, in_memory_session: Session) -> None:
        answer = (
            "In our production RAG pipeline, we balanced semantic vector search with BM25 lexical search "
            "using Reciprocal Rank Fusion with k=60. To optimize latency under 85ms for 500 QPS, we introduced "
            "a Redis cache layer for popular embeddings and utilized PostgreSQL pgvector with HNSW indexing. "
            "When evaluating hallucinations, we implemented an offline evaluation harness scoring faithfulness and relevance."
        )
        result = evaluate_interview_answer(
            session=in_memory_session,
            question_id="q_aie_tech_01",
            question_text="How do you design a high-throughput RAG retrieval pipeline?",
            category="technical",
            candidate_answer=answer,
            role="AI Engineer",
        )
        assert result.score >= 60
        assert result.category_scores["technical_depth"] >= 15
        assert result.category_scores["clarity_structure"] >= 15
        assert result.category_scores["relevance"] >= 15
        assert result.category_scores["evidence_grounding"] >= 12
        assert len(result.strengths) >= 2
        assert result.evaluation_mode == "OFFLINE_MOCK"
        assert result.cost_usd == 0.0

    def test_evaluate_with_candidate_fact_alignment(self, in_memory_session: Session) -> None:
        fact = CandidateFact(
            id="fact_vector_search",
            fact_type="SKILL",
            value_json={"skill": "ChromaDB and pgvector optimization"},
            value_hash=hashlib.sha256(b'{"skill": "ChromaDB and pgvector optimization"}').hexdigest(),
            verification_state=FactVerificationState.USER_VERIFIED.value,
        )
        in_memory_session.add(fact)
        in_memory_session.commit()

        answer = "I built ChromaDB vector indexing pipelines and benchmarked pgvector optimization with HNSW."
        result = evaluate_interview_answer(
            session=in_memory_session,
            question_id="q_test_2",
            question_text="Tell me about your vector database experience.",
            category="technical",
            candidate_answer=answer,
            role="AI Engineer",
        )
        assert "fact_vector_search" in result.evidence_alignment["matched_facts"]
        assert result.evidence_alignment["citations_count"] >= 1


class TestInterviewRoutesAndSecurity:
    LOOPBACK_HEADERS = {
        "Host": "localhost",
        "Origin": "http://localhost",
        "Referer": "http://localhost/",
    }

    def test_questions_endpoint_authorized(self, test_client: TestClient) -> None:
        payload = {
            "role": "AI Developer",
            "category": "technical",
            "count": 2,
        }
        res = test_client.post(
            "/api/v1/interview/questions",
            json=payload,
            headers=self.LOOPBACK_HEADERS,
        )
        assert res.status_code == 200
        data = res.json()
        assert len(data["questions"]) == 2
        assert data["role"] == "AI Developer"
        assert data["category"] == "technical"

    def test_questions_endpoint_csrf_blocked(self, test_client: TestClient) -> None:
        evil_headers = {
            "Host": "localhost",
            "Origin": "https://malicious-site.com",
            "Referer": "https://malicious-site.com/",
        }
        res = test_client.post(
            "/api/v1/interview/questions",
            json={"role": "AI Engineer"},
            headers=evil_headers,
        )
        assert res.status_code == 403
        assert "LOCAL_SAME_ORIGIN_REQUIRED" in res.text or "LOCAL_LOOPBACK_REQUIRED" in res.text

    def test_evaluate_endpoint_authorized(self, test_client: TestClient) -> None:
        payload = {
            "question_id": "q_aib_tech_01",
            "question_text": "How do you architect a durable queue in PostgreSQL?",
            "category": "technical",
            "candidate_answer": "We used SELECT FOR UPDATE SKIP LOCKED with lease fencing and a 60-second reaper.",
            "role": "AI/backend",
        }
        res = test_client.post(
            "/api/v1/interview/evaluate",
            json=payload,
            headers=self.LOOPBACK_HEADERS,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["score"] > 0
        assert "technical_depth" in data["category_scores"]
        assert data["evaluation_mode"] == "OFFLINE_MOCK"
        assert data["cost_usd"] == 0.0

    def test_attempt_persists_across_app_instances(self, db_engine_and_factory) -> None:
        _, session_factory = db_engine_and_factory
        payload = {
            "question_id": "q_aib_tech_01",
            "question_text": "How do you design a reliable queue?",
            "candidate_answer": "I use committed task rows and renewable leases.",
            "duration_seconds": 45,
        }
        with TestClient(create_app(session_factory=session_factory), base_url="http://localhost") as client:
            created = client.post("/api/v1/interview/evaluate", json=payload, headers=self.LOOPBACK_HEADERS)
        assert created.status_code == 200
        with TestClient(create_app(session_factory=session_factory), base_url="http://localhost") as client:
            history = client.get("/api/v1/interview/attempts", headers=self.LOOPBACK_HEADERS)
        assert history.status_code == 200
        assert history.headers["cache-control"] == "no-store"
        attempt, = history.json()
        assert attempt["id"] == created.json()["attempt_id"]
        assert attempt["question"]["text"] == payload["question_text"]
        assert attempt["candidate_answer"] == payload["candidate_answer"]
        assert attempt["duration_seconds"] == 45
        assert attempt["word_count"] == 8
        assert attempt["evaluation"]["score"] == created.json()["score"]

    def test_invalid_attempt_is_not_saved(self, test_client: TestClient) -> None:
        payload = {"question_id": "test", "question_text": "Question", "candidate_answer": " "}
        response = test_client.post("/api/v1/interview/evaluate", json=payload, headers=self.LOOPBACK_HEADERS)
        assert response.status_code == 422
        assert test_client.get("/api/v1/interview/attempts", headers=self.LOOPBACK_HEADERS).json() == []

    def test_evaluate_endpoint_csrf_blocked(self, test_client: TestClient) -> None:
        evil_headers = {
            "Host": "localhost",
            "Origin": "http://evil.com",
        }
        res = test_client.post(
            "/api/v1/interview/evaluate",
            json={"question_id": "q1", "question_text": "Text", "candidate_answer": "Answer"},
            headers=evil_headers,
        )
        assert res.status_code == 403


class TestSettingsAndSourceSyncEndpoints:
    LOOPBACK_HEADERS = {
        "Host": "localhost",
        "Origin": "http://localhost",
        "Referer": "http://localhost/",
    }

    def test_settings_patch_and_aliases(self, test_client: TestClient) -> None:
        patch_payload = {
            "ai_budget_cap_usd": 12.50,
            "simulation_mode": True,
            "auto_tailor_enabled": False,
            "visa_sponsorship_required": "required",
            "ai_operation_mode": "OFFLINE_MOCK",
        }
        res = test_client.patch(
            "/api/v1/settings",
            json=patch_payload,
            headers=self.LOOPBACK_HEADERS,
        )
        assert res.status_code == 200
        data = res.json()
        assert data["ai_budget_limit_usd"] == 12.50
        assert data["ai_budget_cap_usd"] == 12.50
        assert data["dry_run_simulation_mode"] is True
        assert data["simulation_mode"] is True
        assert data["auto_tailor_resume"] is False
        assert data["auto_tailor_enabled"] is False
        assert data["sponsorship_requirement"] == "required"
        assert data["visa_sponsorship_required"] == "required"

        get_res = test_client.get("/api/v1/settings", headers=self.LOOPBACK_HEADERS)
        assert get_res.status_code == 200
        get_data = get_res.json()
        assert get_data["ai_budget_cap_usd"] == 12.50
        assert get_data["simulation_mode"] is True

    def test_source_sync_endpoint(self, test_client: TestClient) -> None:
        res = test_client.post(
            "/api/v1/sources/greenhouse/sync",
            headers=self.LOOPBACK_HEADERS,
        )
        assert res.status_code == 409
        assert res.json()["detail"] == "LIVE_DISCOVERY_DISABLED"

    def test_source_sync_csrf_blocked(self, test_client: TestClient) -> None:
        res = test_client.post(
            "/api/v1/sources/greenhouse/sync",
            headers={"Host": "localhost", "Origin": "http://attacker.com"},
        )
        assert res.status_code == 403
