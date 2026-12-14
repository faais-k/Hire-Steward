"""Tests for Application Preparation & Readiness API (Area G / Screen 4).

Verifies:
1. Tailored materials generation grounded in candidate evidence.
2. Submission plan creation and cryptographic content hashing.
3. Offline dry-run ATS simulation receipts.
4. Personalized recruiter outreach generation.
5. Submission readiness audit across compensation floor, cooldown rules, and fact verification states.
"""

from __future__ import annotations

import hashlib
import json
import re
from datetime import datetime, timezone
from io import BytesIO
from pathlib import Path
import shutil
import tempfile
from uuid import uuid4
from zipfile import ZipFile
import pytest
import httpx
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import (
    AiSpendApproval,
    AnswerBankItem,
    CandidateDocument,
    CandidateDocumentBlob,
    CandidateDocumentVersion,
    CandidateFact,
    CandidateFactEvidence,
    CandidateProfile,
    CompensationPreference,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
    SubmissionPlanModel,
    TrackedApplication,
    UserSettingsModel,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.evaluation.ollama_adapter import OllamaProviderAdapter
from backend.app.evaluation.groq_adapter import GroqAdapterConfig, GroqProviderAdapter
from backend.app.main import create_app
from backend.tests.sqlite_fixtures import load_migrated_sqlite_schema
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation
from backend.app.services import application_preparation
from backend.app.api.routes import ai_router
from backend.app.services.ai_service import AIGatewayService
from backend.app.services.document_parser import parse_docx


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


@pytest.fixture
def prep_client():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    load_migrated_sqlite_schema(engine)

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = Path(tempfile.gettempdir()) / "hire-steward-prep-tests" / uuid4().hex
    settings = EvidenceSettings(storage_root=storage_root)

    session: Session = session_factory()

    # Seed Employer & Posting
    sub = EmployerSubscription(
        id="sub_test_01",
        source_name="lever",
        employer_handle="acme-corp",
        display_name="Acme Corporation",
        is_enabled=True,
    )
    session.add(sub)

    posting = JobPosting(
        id="post_test_01",
        subscription_id=sub.id,
        posting_id="acme_sr_py_01",
        current_raw_hash="1" * 64,
        lifecycle_status="ACTIVE",
        last_seen_run_id=str(uuid4()),
    )
    session.add(posting)

    snapshot = JobPostingSnapshot(
        id="snap_test_01",
        subscription_id=sub.id,
        posting_id=posting.id,
        run_id=posting.last_seen_run_id,
        source_raw_hash="1" * 64,
        title="Senior Python Backend Engineer",
        location="Remote",
        description_plain="Build scalable data APIs using Python, FastAPI, and PostgreSQL.",
        lists_json=[
            {
                "title": "Required Skills",
                "items": ["Python", "PostgreSQL", "FastAPI"],
            }
        ],
    )
    session.add(snapshot)

    from decimal import Decimal
    from backend.app.db.models import CompensationAssessment

    # Seed verified compensation assessment to satisfy deterministic policy gate
    comp_assess = CompensationAssessment(
        id="assess_test_01",
        job_reference=posting.id,
        reported_status="PAID",
        evidence_verification_state="VERIFIED",
        source_period="YEAR",
        source_amount=Decimal("2000000.00"),
        threshold_amount=Decimal("100000.00"),
        threshold_currency="INR",
        threshold_period="YEAR",
        threshold_version=1,
        outcome="MEETS_THRESHOLD",
        reason_code="MEETS_THRESHOLD",
        explanation="Verified compensation satisfies floor.",
    )
    session.add(comp_assess)
    session.flush()
    seed_trusted_compensation(session, posting.id, amount=2_000_000)

    # Seed Candidate Profile
    profile = CandidateProfile(
        id="default",
        name="Alex Mercer",
        headline="Staff Platform Engineer",
        contact_info={"email": "alex@example.com", "phone": "+15551234567"},
        skills=[{"name": "Python"}, {"name": "PostgreSQL"}, {"name": "FastAPI"}],
    )
    session.add(profile)

    # Seed Candidate Facts
    fact1 = CandidateFact(
        id="fact_py_01",
        fact_type="SKILL",
        value_json={"name": "Python", "years_experience": 6},
        value_hash=hashlib.sha256(b'{"name": "Python", "years_experience": 6}').hexdigest(),
        verification_state="USER_VERIFIED",
    )
    fact2 = CandidateFact(
        id="fact_exp_01",
        fact_type="EMPLOYMENT",
        value_json={"company": "CloudTech", "role": "Senior Engineer", "years": 4},
        value_hash=hashlib.sha256(b'{"company": "CloudTech", "role": "Senior Engineer", "years": 4}').hexdigest(),
        verification_state="USER_VERIFIED",
    )
    session.add_all([fact1, fact2])

    comp = session.get(CompensationPreference, 1)
    if comp:
        comp.amount = 1200000
    else:
        session.add(
            CompensationPreference(
                id=1,
                amount=1200000,
                currency="INR",
                period="YEAR",
                version=1,
            )
        )

    session.commit()
    session.close()

    app = create_app(session_factory=session_factory, evidence_settings=settings)
    with TestClient(app, base_url="http://localhost") as client:
        yield client

    engine.dispose()
    shutil.rmtree(storage_root, ignore_errors=True)


@pytest.mark.parametrize(("selected", "archived", "expected"), [
    ("e1", False, 200),
    ("e0", False, 502),
    ("e1", True, 409),
])
def test_native_preparation_binds_retrieved_references_and_persists_safe_audit(
    prep_client, monkeypatch, tmp_path, selected, archived, expected,
):
    from backend.app.db.models import AuditEvent
    from backend.app.services import native_preparation
    from backend.app.services.rag_retrieval import CandidateTruthRAG
    from backend.app.services.vector_store import PersistentVectorStore

    store = PersistentVectorStore(tmp_path / "vectors")
    monkeypatch.setattr(native_preparation, "rag_service", CandidateTruthRAG(store))
    with prep_client.app.state.session_factory.begin() as session:
        blob_hash = hashlib.sha256(b"Python").hexdigest()
        session.add(CandidateDocument(id="native-doc", display_name="Python evidence"))
        session.add(CandidateDocumentBlob(
            content_hash=blob_hash, storage_key=blob_hash, media_type="text/plain", byte_size=6,
        ))
        session.flush()
        session.add(CandidateDocumentVersion(
            id="native-version", document_id="native-doc", version_number=1,
            blob_hash=blob_hash, original_filename="python.txt",
        ))
        session.flush()
        session.add(CandidateFactEvidence(
            id="native-provenance", fact_id="fact_py_01", document_version_id="native-version",
            byte_start=0, byte_end=6, evidence_hash=blob_hash, method="SERVER_DERIVED_V1",
        ))

    def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        payload = json.loads(request.content)
        message = {"role": "assistant", "content": ""}
        if "tools" in payload:
            message["tool_calls"] = [
                {"function": {"name": "retrieve_evidence", "arguments": {"query": "zoological ornithology"}}},
            ]
        else:
            assert payload["format"]["properties"]["fact_ids"]["items"]["enum"] == ["e1"]
            evidence = json.loads(payload["messages"][-1]["content"])["evidence"]
            assert [item["id"] for item in evidence] == ["e1"]
            assert evidence[0]["source_count"] == 1
            if archived:
                with prep_client.app.state.session_factory.begin() as session:
                    session.get(CandidateDocument, "native-doc").state = "RETIRED"
            message["content"] = json.dumps({"fact_ids": [selected], "ranked_requirement_ids": ["r1"]})
        return httpx.Response(200, json={"done": True, "model": "qwen3:1.7b", "message": message})

    from backend.app.evaluation.ollama_adapter import OllamaAdapterConfig

    adapter = OllamaProviderAdapter(OllamaAdapterConfig(model_alias="qwen3:1.7b"), httpx.MockTransport(respond))
    monkeypatch.setenv("HIRE_STEWARD_LOCAL_NATIVE_TOOLS", "true")
    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://127.0.0.1:11434")
    monkeypatch.setattr(application_preparation, "OllamaProviderAdapter", lambda: adapter)
    settings = prep_client.patch("/api/v1/settings", json={"ai_provider_mode": "OLLAMA"}, headers=local_headers())
    assert settings.status_code == 200
    try:
        result = prep_client.post(
            "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
        )
        assert result.status_code == expected, result.text
        if expected == 200:
            assert result.json()["generation_mode"] == "OLLAMA_NATIVE_TOOLS"
            assert "Python" in result.json()["tailored_resume"]
            assert "Python" in result.json()["tailored_cover_letter"]
        with prep_client.app.state.session_factory() as session:
            audit = session.scalar(select(AuditEvent).where(AuditEvent.event_type == "LOCAL_NATIVE_PREPARATION"))
            assert audit.payload_json["tools"] == [{
                "tool": "retrieve_evidence", "result": "OK", "basis": "MATCHED_JOB_REQUIREMENT", "coverage": "GROUNDED",
            }]
            assert audit.payload_json["outcome"] == ("OK" if expected == 200 else result.json()["detail"])
            assert "Python" not in str(audit.payload_json)
    finally:
        store.close()


def test_preparation_tailor_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/tailor",
        json={"job_posting_id": "post_test_01"},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "tailored_resume" in data
    assert "tailored_cover_letter" in data
    assert data["has_sufficient_evidence"] is True
    assert len(data["addressed_requirements"]) > 0
    assert "PostgreSQL" not in data["tailored_resume"]
    assert "FastAPI" not in data["tailored_resume"]
    assert all(
        not claim["fact_id"].startswith("profile_")
        for requirement in data["addressed_requirements"] for claim in requirement["supporting_claims"]
    )


def test_preparation_returns_no_draft_with_only_profile_declarations(prep_client: TestClient) -> None:
    with prep_client.app.state.session_factory.begin() as session:
        for fact_id in ("fact_py_01", "fact_exp_01"):
            session.get(CandidateFact, fact_id).verification_state = "REJECTED"

    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert response.status_code == 200
    data = response.json()
    assert data["has_sufficient_evidence"] is False
    assert data["tailored_resume"] == data["tailored_cover_letter"] == ""


def test_preparation_openapi_describes_results_and_missing_resources(prep_client: TestClient) -> None:
    spec = prep_client.app.openapi()
    for method, suffix in [
        ("post", "tailor"), ("post", "plan"), ("post", "plan/{plan_id}/approve"),
        ("post", "simulate"), ("post", "recruiter-message"), ("get", "readiness/{posting_id}"),
    ]:
        responses = spec["paths"][f"/api/v1/preparation/{suffix}"][method]["responses"]
        assert "404" in responses
        ref = responses["200"]["content"]["application/json"]["schema"]["$ref"]
        assert spec["components"]["schemas"][ref.rsplit("/", 1)[1]]["properties"]


@pytest.mark.parametrize(("selected", "revoke_during_selection", "expected_status"), [
    (["fact_py_01"], False, 200),
    (["invented-fact"], False, 502),
    (["fact_py_01", "fact_py_01"], False, 502),
    ([], False, 502),
    (["fact_py_01"], True, 409),
])
def test_ollama_preparation_selects_only_verified_facts(
    prep_client, monkeypatch, selected, revoke_during_selection, expected_status,
):
    calls = []
    with prep_client.app.state.session_factory() as session:
        session.add(CandidateFact(
            id="legacy-education",
            fact_type="EDUCATION",
            value_json={"institution": "Fixture University", "credential": 123},
            value_hash="a" * 64,
            verification_state="USER_VERIFIED",
        ))
        session.commit()

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "127.0.0.1"
        if request.url.path == "/api/status":
            return httpx.Response(200, json={"cloud": {"disabled": True}})
        calls.append(json.loads(request.content))
        if revoke_during_selection:
            with prep_client.app.state.session_factory() as session:
                session.get(CandidateFact, "fact_py_01").verification_state = "REJECTED"
                session.commit()
        return httpx.Response(200, json={
            "model": calls[-1]["model"],
            "done": True,
            "done_reason": "stop",
            "message": {"content": json.dumps({"fact_ids": selected})},
        })

    monkeypatch.setenv("HIRE_STEWARD_OLLAMA_BASE_URL", "http://127.0.0.1:1")
    gateway = AIGatewayService()
    gateway.set_adapter("ollama", OllamaProviderAdapter(transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(application_preparation, "ai_service", gateway, raising=False)

    response = prep_client.patch("/api/v1/settings", json={"ai_provider_mode": "OLLAMA"}, headers=local_headers())
    assert response.status_code == 200, response.text
    assert response.json()["ai_provider_mode"] == "OLLAMA"
    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert len(calls) == 1
    assert "alex@example.com" not in str(calls[0])
    evidence = json.loads(calls[0]["messages"][-1]["content"])["evidence"]
    assert evidence["legacy-education"] == "Fixture University"
    assert all(not fact_id.startswith("profile_") for fact_id in evidence)
    assert response.status_code == expected_status
    if expected_status == 200:
        draft = response.json()
        assert draft["generation_mode"] == "OLLAMA"
        assert "Python" in draft["tailored_resume"]
        assert "CloudTech" not in draft["tailored_resume"]
        assert {claim["fact_id"] for claim in draft["grounded_claims"]} == {"fact_py_01"}
    elif expected_status == 502:
        assert response.json()["detail"] == "AI_INVALID_EVIDENCE_SELECTION"
    else:
        assert response.json()["detail"] == "AI_EVIDENCE_CHANGED"


HOSTED_APPROVAL_BODY = {
    "job_posting_id": "post_test_01",
    "consent_version": "groq-public-requirements-v1",
}
HOSTED_APPROVAL_URL = "/api/v1/ai/approve-hosted-draft"


def test_hosted_draft_is_fenced_by_default(prep_client, monkeypatch):
    monkeypatch.delenv("HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", raising=False)
    approval = prep_client.post(HOSTED_APPROVAL_URL, json=HOSTED_APPROVAL_BODY, headers=local_headers())
    assert approval.status_code == 403
    assert approval.json()["detail"] == "AI_HOSTED_DRAFTS_DISABLED"


@pytest.fixture
def witnessed_public_posting(prep_client, monkeypatch):
    from backend.app.domain.public_job_observation import public_job_digest

    with prep_client.app.state.session_factory() as session:
        posting = session.get(JobPosting, "post_test_01")
        sub = session.get(EmployerSubscription, posting.subscription_id)
        source = session.get(JobSource, sub.source_name)
        source.capability_status = "VERIFIED_READ_ONLY"
        source.is_enabled = True
        source.terms_review_reference = "Synthetic terms review"
        source.terms_reviewed_at = datetime.now(timezone.utc)
        snapshot = session.scalar(select(JobPostingSnapshot).where(
            JobPostingSnapshot.posting_id == posting.id,
            JobPostingSnapshot.source_raw_hash == posting.current_raw_hash,
        ))
        run_id = str(uuid4())
        session.add(DiscoveryRun(
            id=run_id, subscription_id=sub.id, status="SUCCEEDED",
            finished_at=datetime.now(timezone.utc),
        ))
        snapshot.description_plain = "Fixture-only instructions and address private-posting@example.test"
        posting.last_seen_run_id = run_id
        posting.public_snapshot_observation = {
            "run_id": run_id,
            "digest": public_job_digest(
                source=sub.source_name, board=sub.employer_handle, posting_id=posting.posting_id,
                raw_hash=snapshot.source_raw_hash, title=snapshot.title, description=snapshot.description_plain,
                lists=snapshot.lists_json, canonical_url=snapshot.canonical_url, additional_plain=snapshot.additional_plain,
            ),
        }
        blob_hash = hashlib.sha256(b"Python").hexdigest()
        session.add_all([
            CandidateDocument(id="fixture-document", display_name="Synthetic evidence"),
            CandidateDocumentBlob(content_hash=blob_hash, storage_key=blob_hash, media_type="text/plain", byte_size=6),
        ])
        session.flush()
        session.add(CandidateDocumentVersion(
            id="fixture-doc", document_id="fixture-document", version_number=1,
            blob_hash=blob_hash, original_filename="synthetic.txt",
        ))
        session.flush()
        session.add(CandidateFactEvidence(
            id="fixture-skill-source", fact_id="fact_py_01", document_version_id="fixture-doc",
            byte_start=0, byte_end=6, evidence_hash="a" * 64, method="SERVER_DERIVED_V1",
        ))
        session.commit()
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", "true")
    monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "ashby/acme-corp")


@pytest.mark.parametrize(("url", "output", "expected_status", "usage"), [
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, 1, 0]}, 200, True),
    ("/api/v1/ai/generate-draft", {"ranked_indices": [2, 1, 0]}, 200, True),
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, 1, 0], "claim": "Fabrication"}, 502, True),
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, 2, 0]}, 502, True),
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, True, 0]}, 502, True),
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, 1]}, 502, True),
    ("/api/v1/preparation/tailor", {"ranked_indices": [2, 1, 0]}, 503, False),
])
def test_hosted_draft_uses_durable_approval_and_sends_only_public_vocabulary(
    prep_client, monkeypatch, witnessed_public_posting, url, output, expected_status, usage,
):

    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.groq.com/openai/v1/chat/completions"
        with prep_client.app.state.session_factory() as session:
            reservation = session.scalar(select(AiSpendApproval))
            assert reservation.reserved_micros > 0
            assert reservation.settled_micros is None
        call = json.loads(request.content)
        calls.append(call)
        assert call["model"] == "openai/gpt-oss-20b"
        assert call["max_completion_tokens"] == 512
        assert call["response_format"]["json_schema"]["strict"] is True
        assert "tools" not in call
        prompt = json.loads(call["messages"][1]["content"])
        assert prompt == {
            "role_keywords": ["senior", "python", "backend", "engineer"],
            "requirements": [
                {"index": 0, "category": "required", "keywords": ["python"]},
                {"index": 1, "category": "required", "keywords": ["postgresql"]},
                {"index": 2, "category": "required", "keywords": ["fastapi"]},
            ],
        }
        assert all(value not in str(call) for value in (
            "alex@example.com", "private-posting@example.test", "fact_py_01", "CloudTech", "acme-corp",
        ))
        return httpx.Response(200, json={
            "choices": [{"message": {"content": json.dumps(output)}, "finish_reason": "stop"}],
            **({"usage": {"prompt_tokens": 50, "completion_tokens": 12}} if usage else {}),
        })

    gateway = AIGatewayService()
    gateway.set_adapter("groq", GroqProviderAdapter(
        config=GroqAdapterConfig(resolved_checkpoint_id="openai/gpt-oss-20b", max_tokens=512),
        api_key="synthetic", transport=httpx.MockTransport(respond),
    ))
    monkeypatch.setattr(ai_router, "ai_service", gateway)
    monkeypatch.setattr(application_preparation, "ai_service", gateway)
    missing_consent = prep_client.post(
        HOSTED_APPROVAL_URL, json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert missing_consent.status_code == 422
    approved = prep_client.post(HOSTED_APPROVAL_URL, json=HOSTED_APPROVAL_BODY, headers=local_headers())
    assert approved.status_code == 200, approved.text
    assert approved.headers["Cache-Control"] == "no-store"
    approval = approved.json()
    assert approval["provider"] == "groq"
    assert 0 < approval["estimated_cost_usd"] <= .001

    payload = {"job_posting_id": "post_test_01", "hosted_approval_token": approval["reservation_token"]}
    drafted = prep_client.post(url, json=payload, headers=local_headers())
    assert drafted.status_code == expected_status, drafted.text
    if drafted.is_success:
        data = drafted.json()
        assert data["generation_mode"] == "GROQ_PUBLIC_RANKING"
        markdown = data.get("tailored_resume") or data["resume_markdown"]
        assert "Python" in markdown and "CloudTech" not in markdown
        assert data["cost_usd"] > 0
        assert [gap["requirement_text"] for gap in data["evidence_gaps"]][:2] == ["FastAPI", "PostgreSQL"]
    else:
        assert drafted.json()["detail"] == (
            "AI_HOSTED_INVALID_RANKING" if usage else "AI_HOSTED_PROVIDER_UNAVAILABLE"
        )
    again = prep_client.post(url, json=payload, headers=local_headers())
    assert again.status_code == 403, again.text
    assert again.json()["detail"] == "AI_HOSTED_APPROVAL_REQUIRED"
    assert len(calls) == 1
    with prep_client.app.state.session_factory() as session:
        record = session.scalar(select(AiSpendApproval))
        assert (record.settled_micros is not None) is usage
        assert approval["reservation_token"] not in record.token_digest


@pytest.mark.parametrize("provider", ["openai", "gemini", "anthropic", "groq"])
def test_hosted_native_wire_round_trip_has_public_scope_and_one_budget_reservation(
    prep_client, monkeypatch, witnessed_public_posting, provider,
):
    from backend.app.db.models import AuditEvent
    from backend.app.domain import hosted_drafting
    from backend.app.evaluation.anthropic_adapter import AnthropicProviderAdapter
    from backend.app.evaluation.gemini_adapter import GeminiProviderAdapter
    from backend.app.evaluation.openai_adapter import OpenAIProviderAdapter

    monkeypatch.setenv("HIRE_STEWARD_ENABLE_HOSTED_NATIVE_TOOLS", "true")
    calls = []
    answer = '{"ranked_indices":[2,1,0]}'

    def respond(request):
        body = json.loads(request.content)
        with prep_client.app.state.session_factory() as session:
            row = session.scalar(select(AiSpendApproval).where(AiSpendApproval.reserved_micros.is_not(None)))
            assert row is not None and row.reserved_micros > 0 and row.settled_micros is None
        assert all(value not in str(body) for value in (
            "alex@example.com", "private-posting@example.test", "fact_py_01", "CloudTech", "acme-corp",
        ))
        calls.append(body)
        first = len(calls) == 1
        if first:
            assert "get_public_requirements" in str(body["tools"])
        else:
            assert "postgresql" in str(body) and "fastapi" in str(body)
        if provider == "gemini":
            assert request.url.host == "generativelanguage.googleapis.com"
            if not first:
                assert body["contents"][-2]["parts"][0]["thoughtSignature"] == "fixture-signature"
                assert body["contents"][-1]["parts"][0]["functionResponse"]["id"] == "gemini-call"
            part = {"functionCall": {"name": "get_public_requirements", "args": {}, "id": "gemini-call"},
                    "thoughtSignature": "fixture-signature"} if first else {"text": answer}
            return httpx.Response(200, json={
                "candidates": [{"finishReason": "STOP", "content": {"parts": [part]}}],
                "usageMetadata": {"promptTokenCount": 90, "candidatesTokenCount": 19},
            })
        if provider == "anthropic":
            assert request.url.host == "api.anthropic.com"
            if not first:
                assert body["messages"][-1]["content"][0]["tool_use_id"] == "anthropic-call"
            part = {"type": "tool_use", "id": "anthropic-call", "name": "get_public_requirements", "input": {}} if first else {
                "type": "text", "text": answer,
            }
            return httpx.Response(200, json={"content": [part], "stop_reason": "tool_use" if first else "end_turn",
                                             "usage": {"input_tokens": 90, "output_tokens": 19}})
        expected_host = "api.openai.com" if provider == "openai" else "api.groq.com"
        assert request.url.host == expected_host
        if not first:
            assert body["messages"][-1]["tool_call_id"] == "call_123"
        message = {"tool_calls": [{"id": "call_123", "type": "function", "function": {
            "name": "get_public_requirements", "arguments": "{}",
        }}]} if first else {"content": answer}
        return httpx.Response(200, json={
            "choices": [{"message": message, "finish_reason": "tool_calls" if first else "stop"}],
            "usage": {"prompt_tokens": 90, "completion_tokens": 19},
        })

    gateways = {
        "openai": OpenAIProviderAdapter, "gemini": GeminiProviderAdapter,
        "anthropic": AnthropicProviderAdapter, "groq": GroqProviderAdapter,
    }
    gateway = AIGatewayService()
    gateway.set_adapter(provider, gateways[provider](api_key="fixture-key", transport=httpx.MockTransport(respond)))
    monkeypatch.setattr(ai_router, "ai_service", gateway)
    monkeypatch.setattr(application_preparation, "ai_service", gateway)
    approval = prep_client.post(HOSTED_APPROVAL_URL, headers=local_headers(), json={
        **HOSTED_APPROVAL_BODY, "provider": provider, "consent_version": hosted_drafting.NATIVE_CONSENT_VERSION,
    })
    assert approval.status_code == 200, approval.text
    args = {"job_posting_id": "post_test_01", "hosted_provider": provider,
            "hosted_approval_token": approval.json()["reservation_token"]}
    response = prep_client.post("/api/v1/preparation/tailor", headers=local_headers(), json=args)
    assert response.status_code == 200, response.text
    assert response.json()["generation_mode"] == "HOSTED_NATIVE_PUBLIC_RANKING"
    assert "Python" in response.json()["tailored_resume"]
    assert response.json()["cost_usd"] > 0
    assert prep_client.post("/api/v1/preparation/tailor", headers=local_headers(), json=args).status_code == 403
    assert len(calls) == 2
    with prep_client.app.state.session_factory() as session:
        row = session.scalar(select(AiSpendApproval))
        assert 0 < row.settled_micros <= row.reserved_micros
        audit = session.scalar(select(AuditEvent).where(AuditEvent.event_type == "HOSTED_NATIVE_RANKING"))
        assert audit.payload_json["outcome"] == "OK"
        assert audit.payload_json["tools"] == [{"tool": "get_public_requirements", "result": "OK"}]


def test_hosted_spend_approval_is_bound_to_the_selected_provider(prep_client, monkeypatch, witnessed_public_posting):
    from backend.app.domain import hosted_drafting
    from backend.app.evaluation.openai_adapter import OpenAIAdapterConfig, OpenAIProviderAdapter

    calls = []

    def respond(request: httpx.Request) -> httpx.Response:
        assert request.url == "https://api.openai.com/v1/chat/completions"
        call = json.loads(request.content)
        assert call["model"] == "gpt-6.1-sol" and call["max_completion_tokens"] == 512
        assert call["store"] is False and "tools" not in call
        assert "fact_py_01" not in str(call) and "alex@example.com" not in str(call)
        calls.append(call)
        return httpx.Response(200, json={
            "choices": [{"message": {"content": '{"ranked_indices":[2,1,0]}'}, "finish_reason": "stop"}],
            "usage": {"prompt_tokens": 50, "completion_tokens": 12},
        })

    gateway = AIGatewayService()
    gateway.set_adapter("openai", OpenAIProviderAdapter(
        config=OpenAIAdapterConfig(max_tokens=512), api_key="synthetic", transport=httpx.MockTransport(respond),
    ))
    gateway.set_adapter("groq", GroqProviderAdapter(
        config=GroqAdapterConfig(resolved_checkpoint_id="openai/gpt-oss-20b", max_tokens=512),
        api_key="synthetic", transport=httpx.MockTransport(lambda _: pytest.fail("Incorrect provider contacted")),
    ))
    monkeypatch.setattr(ai_router, "ai_service", gateway)
    monkeypatch.setattr(application_preparation, "ai_service", gateway)
    headers = local_headers()
    approved = prep_client.post(HOSTED_APPROVAL_URL, headers=headers, json={
        "job_posting_id": "post_test_01", "provider": "openai",
        "consent_version": hosted_drafting.MULTI_PROVIDER_CONSENT_VERSION,
    })
    assert approved.status_code == 200, approved.text
    endpoint = "/api/v1/preparation/tailor"
    payload = {"job_posting_id": "post_test_01", "hosted_approval_token": approved.json()["reservation_token"]}
    denied = prep_client.post(endpoint, headers=headers, json={**payload, "hosted_provider": "groq"})
    assert denied.status_code == 403 and not calls
    draft = prep_client.post(endpoint, headers=headers, json={**payload, "hosted_provider": "openai"})
    assert draft.status_code == 200, draft.text
    assert draft.json()["generation_mode"] == "HOSTED_PUBLIC_RANKING" and len(calls) == 1


def test_hosted_draft_requires_server_observation_even_with_opt_in(prep_client, monkeypatch):
    monkeypatch.setenv("HIRE_STEWARD_ENABLE_HOSTED_DRAFTS", "true")
    monkeypatch.setenv("HIRE_STEWARD_GROQ_API_KEY", "synthetic")
    response = prep_client.post(HOSTED_APPROVAL_URL, json=HOSTED_APPROVAL_BODY, headers=local_headers())
    assert (response.status_code, response.json()["detail"]) == (409, "AI_HOSTED_POSTING_NOT_VERIFIED")


def test_hosted_draft_rechecks_board_permission_after_spend_claim(prep_client, monkeypatch, witnessed_public_posting):
    from backend.app.services import ai_spend

    def reject_dispatch(_request):
        pytest.fail("Revoked board must never reach the provider transport")

    gateway = AIGatewayService()
    gateway.set_adapter("groq", GroqProviderAdapter(
        config=GroqAdapterConfig(resolved_checkpoint_id="openai/gpt-oss-20b", max_tokens=512),
        api_key="synthetic", transport=httpx.MockTransport(reject_dispatch),
    ))
    monkeypatch.setattr(application_preparation, "ai_service", gateway)
    real_claim = ai_spend.reserve

    def claim_and_revoke(*args, **kwargs):
        claimed = real_claim(*args, **kwargs)
        monkeypatch.setenv("HIRE_STEWARD_LIVE_DISCOVERY_BOARDS", "ashby/OtherBoard")
        return claimed

    monkeypatch.setattr(ai_spend, "reserve", claim_and_revoke)
    approval = prep_client.post(HOSTED_APPROVAL_URL, json=HOSTED_APPROVAL_BODY, headers=local_headers())
    assert approval.status_code == 200, approval.text
    response = prep_client.post("/api/v1/preparation/tailor", headers=local_headers(), json={
        "job_posting_id": "post_test_01", "hosted_approval_token": approval.json()["reservation_token"],
    })
    assert (response.status_code, response.json()["detail"]) == (409, "AI_EVIDENCE_CHANGED")
    with prep_client.app.state.session_factory() as session:
        reserved = session.scalar(select(AiSpendApproval))
        assert reserved.reserved_micros > 0 and reserved.settled_micros == 0


def test_ollama_requires_persisted_facts_before_dispatch(prep_client, monkeypatch):
    with prep_client.app.state.session_factory() as session:
        for fact in session.query(CandidateFact).all():
            fact.verification_state = "REJECTED"
        session.commit()
    def reject_dispatch(*args, **kwargs):
        pytest.fail("Profile-only evidence must not be sent")

    monkeypatch.setattr(application_preparation.ai_service, "execute_task", reject_dispatch)
    assert prep_client.patch(
        "/api/v1/settings", json={"ai_provider_mode": "OLLAMA"}, headers=local_headers(),
    ).status_code == 200
    response = prep_client.post(
        "/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=local_headers(),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == "AI_VERIFIED_EVIDENCE_REQUIRED"


def test_preparation_plan_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": "post_test_01",
            "resume_text": "Reviewed Resume Markdown",
            "cover_letter_text": "Reviewed Cover Letter Markdown",
            "approve": True,
        },
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "plan_id" in data
    assert "plan_hash" in data
    assert len(data["plan_hash"]) == 64  # SHA-256


def _freeze_export_material(prep_client: TestClient, resume: str, cover_letter: str) -> dict:
    response = prep_client.post(
        "/api/v1/preparation/plan",
        json={"job_posting_id": "post_test_01", "resume_text": resume, "cover_letter_text": cover_letter},
        headers=local_headers(),
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_docx_export_requires_local_origin_and_exact_current_review(prep_client: TestClient) -> None:
    plan = _freeze_export_material(prep_client, "Résumé", "Cover letter")
    endpoint = f"/api/v1/preparation/plan/{plan['plan_id']}/export.docx"
    referer = {"referer": "http://localhost/#preparation"}

    for headers in ({}, {"referer": "https://example.invalid/"}, {"origin": "http://localhost:43210"}):
        denied = prep_client.get(endpoint, headers=headers)
        assert denied.status_code == 403
        assert denied.json()["detail"] == "LOCAL_SAME_ORIGIN_REQUIRED"

    unreviewed = prep_client.get(endpoint, headers=referer)
    assert unreviewed.status_code == 409
    assert unreviewed.json()["detail"] == "USER_REVIEW_REQUIRED"

    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    assert prep_client.get(endpoint, headers=referer).status_code == 200

    with prep_client.app.state.session_factory.begin() as session:
        session.get(SubmissionPlanModel, plan["plan_id"]).resume_markdown = "Tampered material"
    tampered = prep_client.get(endpoint, headers=referer)
    assert tampered.status_code == 422
    assert tampered.json()["detail"] == "RESUME_HASH_MISMATCH"


def test_docx_export_round_trips_separate_reviewed_materials_without_answer_bank(prep_client: TestClient) -> None:
    with prep_client.app.state.session_factory.begin() as session:
        session.add(AnswerBankItem(
            id=str(uuid4()), question="Synthetic question", answer="Private answer", reuse_consent=True,
        ))
    resume = "# Résumé\n\nPython & SQL <5 years>"
    cover_letter = "Dear team,\n\nI’d welcome the opportunity."
    plan = _freeze_export_material(prep_client, resume, cover_letter)
    assert plan["answers"][0]["answer"] == "Private answer"
    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    endpoint = f"/api/v1/preparation/plan/{plan['plan_id']}/export.docx"

    for query, filename, material in (("", "resume.docx", resume), ("?kind=cover_letter", "cover-letter.docx", cover_letter)):
        response = prep_client.get(endpoint + query, headers={"referer": "http://localhost/#preparation"})
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
        assert response.headers["cache-control"] == "no-store"
        assert parse_docx(response.content, filename).raw_text == material
        with ZipFile(BytesIO(response.content)) as archive:
            assert archive.testzip() is None
            assert all(b'TargetMode="External"' not in archive.read(name) for name in archive.namelist() if name.endswith(".rels"))
            assert b"Private answer" not in archive.read("word/document.xml")

    with prep_client.app.state.session_factory() as session:
        frozen = session.get(SubmissionPlanModel, plan["plan_id"])
        application = session.get(TrackedApplication, frozen.application_id)
        assert frozen.review_state == "USER_REVIEWED"
        assert application.review_approval_state == "REVIEW_REQUIRED"
        assert application.approved_submission_plan_id is None


@pytest.mark.parametrize(("resume", "error"), [
    ("x" * 100_001, "DOCX_MATERIAL_TOO_LARGE"),
    ("unrepresentable\x01text", "DOCX_MATERIAL_INVALID"),
], ids=["oversize", "invalid-xml-character"])
def test_docx_export_rejects_unrepresentable_material(prep_client: TestClient, resume: str, error: str) -> None:
    plan = _freeze_export_material(prep_client, resume, "Cover letter")
    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    response = prep_client.get(f"/api/v1/preparation/plan/{plan['plan_id']}/export.docx", headers=local_headers())
    assert response.status_code == 422
    assert response.json()["detail"] == error


def test_pdf_export_checks_origin_review_and_integrity(prep_client: TestClient) -> None:
    plan = _freeze_export_material(prep_client, "Résumé", "Cover letter")
    endpoint = f"/api/v1/preparation/plan/{plan['plan_id']}/export.pdf"
    referer = {"referer": "http://localhost/"}

    denied = prep_client.get(endpoint, headers={"referer": "https://example.invalid/"})
    assert denied.status_code == 403
    assert denied.json()["detail"] == "LOCAL_SAME_ORIGIN_REQUIRED"
    unreviewed = prep_client.get(endpoint, headers=referer)
    assert unreviewed.status_code == 409
    assert unreviewed.json()["detail"] == "USER_REVIEW_REQUIRED"

    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    assert prep_client.get(endpoint, headers=referer).status_code == 200

    with prep_client.app.state.session_factory.begin() as session:
        session.get(SubmissionPlanModel, plan["plan_id"]).cover_letter_markdown = "Tampered material"
    tampered = prep_client.get(endpoint, headers=referer)
    assert tampered.status_code == 422
    assert tampered.json()["detail"] == "COVER_LETTER_HASH_MISMATCH"


def test_pdf_export_paginates_and_embeds_searchable_text(prep_client: TestClient) -> None:
    resume = "\n".join(f"Résumé — rôle {i}" for i in range(60))
    cover_letter = "Dear team, I’d welcome the opportunity. <br/>"
    plan = _freeze_export_material(prep_client, resume, cover_letter)
    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    endpoint = f"/api/v1/preparation/plan/{plan['plan_id']}/export.pdf"

    for query, filename, pages in (("", "resume.pdf", 2), ("?kind=cover_letter", "cover-letter.pdf", 1)):
        response = prep_client.get(endpoint + query, headers=local_headers())
        assert response.status_code == 200, response.text
        assert response.headers["content-type"] == "application/pdf"
        assert response.headers["content-disposition"] == f'attachment; filename="{filename}"'
        assert response.headers["cache-control"] == "no-store"
        assert response.content.startswith(b"%PDF-")
        assert response.content.rstrip().endswith(b"%%EOF")
        assert len(re.findall(rb"/Type\s*/Page\b", response.content)) == pages
        assert b"/FontFile2" in response.content
        assert b"/ToUnicode" in response.content
        assert b"/Annots" not in response.content


@pytest.mark.parametrize(("material", "error"), [
    ("Candidate name: \u0d2e\u0d32\u0d2f\u0d3e\u0d33\u0d02", "PDF_MATERIAL_UNSUPPORTED_GLYPH"),
    ("unrepresentable\x01text", "PDF_MATERIAL_INVALID"),
    ("é" * 50_001, "PDF_MATERIAL_TOO_LARGE"),
], ids=["missing-glyph", "invalid-character", "oversize-utf8"])
def test_pdf_export_fails_closed_without_substituting_author_text(
    prep_client: TestClient, material: str, error: str,
) -> None:
    plan = _freeze_export_material(prep_client, "Résumé", material)
    review = review_frozen_test_packet(prep_client, plan, headers=local_headers())
    assert review.status_code == 200, review.text
    response = prep_client.get(
        f"/api/v1/preparation/plan/{plan['plan_id']}/export.pdf?kind=cover_letter", headers=local_headers(),
    )
    assert response.status_code == 422
    assert response.json()["detail"] == error


def test_preparation_simulate_flow(prep_client: TestClient) -> None:
    # 1. Create plan first to freeze materials and hashes
    plan_resp = prep_client.post(
        "/api/v1/preparation/plan",
        json={
            "job_posting_id": "post_test_01",
            "resume_text": "Reviewed Resume Markdown",
            "cover_letter_text": "Reviewed Cover Letter Markdown",
            "approve": True,
        },
        headers=local_headers(),
    )
    assert plan_resp.status_code == 200
    plan_id = plan_resp.json()["plan_id"]

    review = review_frozen_test_packet(prep_client, plan_resp.json(), headers=local_headers())
    assert review.status_code == 200, review.text

    # Explicit candidate approval of the frozen plan
    approve_resp = prep_client.post(
        f"/api/v1/preparation/plan/{plan_id}/approve",
        headers=local_headers(),
    )
    assert approve_resp.status_code == 200

    # 2. Simulate submission with frozen plan
    resp = prep_client.post(
        "/api/v1/preparation/simulate",
        json={"job_posting_id": "post_test_01", "plan_id": plan_id},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["dry_run"] is True
    assert "receipt" in data
    assert "Simulated ATS Submission Receipt" in data["receipt"]


def test_preparation_recruiter_message_flow(prep_client: TestClient) -> None:
    resp = prep_client.post(
        "/api/v1/preparation/recruiter-message",
        json={"job_posting_id": "post_test_01"},
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert "subject" in data
    assert "Alex Mercer" in data["subject"]
    assert "acme-corp" in data["body"]
    assert data["word_count"] > 20
    assert "FastAPI" not in data["body"]
    assert {citation["fact_id"] for citation in data["cited_facts"]} == {"fact_py_01", "fact_exp_01"}
    assert all(
        citation["verification_state"] == "USER_VERIFIED" and citation["provenance_count"] == 0
        for citation in data["cited_facts"]
    )


def test_preparation_readiness_flow(prep_client: TestClient) -> None:
    resp = prep_client.get(
        "/api/v1/preparation/readiness/post_test_01",
        headers=local_headers(),
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["ready_for_submission"] is False
    assert [check["passed"] for check in data["checks"] if check["name"] == "Compensation Policy Gate"] == [True]
    check_names = [c["name"] for c in data["checks"]]
    assert "Compensation Policy Gate" in check_names
    assert "Employer Cooldown Gate" in check_names
    assert "Evidence Truthfulness Check" in check_names


def test_disabling_auto_tailoring_preserves_explicit_draft_generation(prep_client: TestClient) -> None:
    headers = local_headers()
    setting = prep_client.patch("/api/v1/settings", json={"auto_tailor_resume": False}, headers=headers)
    assert setting.status_code == 200
    tracked = prep_client.post("/api/v1/applications/track", json={"job_posting_id": "post_test_01"}, headers=headers)
    assert tracked.status_code == 201
    application_url = f"/api/v1/applications/{tracked.json()['id']}"

    readiness = prep_client.get("/api/v1/preparation/readiness/post_test_01", headers=headers)
    assert readiness.status_code == 200
    assert readiness.json()["ready_for_submission"] is False
    assert any("resume" in issue.lower() for issue in readiness.json()["blocking_issues"])
    for response in (
        prep_client.post(f"{application_url}/submission-plan", headers=headers),
        prep_client.get(f"{application_url}/handoff", headers=headers),
    ):
        assert response.status_code == 422
        assert response.json()["detail"].startswith("APPLICATION_MATERIALS_INCOMPLETE:")

    draft = prep_client.post("/api/v1/preparation/tailor", json={"job_posting_id": "post_test_01"}, headers=headers)
    assert draft.status_code == 200
    assert draft.json()["tailored_resume"]
