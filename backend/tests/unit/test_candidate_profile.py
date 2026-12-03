"""Unit tests for Candidate Profile domain, completeness engine, and API routes (Stage 2)."""

from __future__ import annotations

from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool

from backend.app.db.models import CandidateFact, CandidateProfile, CandidateProfileRevision
from backend.app.domain.candidate_profile import (
    calculate_profile_completeness,
)
from backend.app.main import create_app
from backend.app.services import candidate_profile as profile_service


def local_headers() -> dict[str, str]:
    return {"host": "localhost", "origin": "http://localhost"}


def test_completeness_scoring_progression() -> None:
    # 1. Empty profile
    empty_report = calculate_profile_completeness({})
    assert empty_report.score == 0.0
    assert empty_report.percentage == 0
    assert len(empty_report.missing_elements) > 3

    # 2. Add Name & Contact
    step1_report = calculate_profile_completeness({
        "name": "Jane Developer",
        "contact_info": {
            "email": "jane@example.com",
            "phone": "+1-555-0199",
            "location": "Bengaluru, India",
        },
    })
    assert step1_report.score == 0.30
    assert step1_report.percentage == 30
    assert step1_report.strengths == ["Full name provided", "Contact information provided"]

    # 3. Add Headline & Summary
    step2_report = calculate_profile_completeness({
        "name": "Jane Developer",
        "headline": "Lead Staff Architect",
        "summary": "Experienced distributed systems and AI systems engineer.",
        "contact_info": {
            "email": "jane@example.com",
            "phone": "+1-555-0199",
        },
    })
    assert step2_report.score == 0.40

    # 4. Add Employment & Education & Skills
    complete_report = calculate_profile_completeness({
        "name": "Jane Developer",
        "headline": "Lead Staff Architect",
        "summary": "Experienced distributed systems and AI systems engineer.",
        "contact_info": {
            "email": "jane@example.com",
            "phone": "+1-555-0199",
            "location": "Bengaluru, India",
        },
        "employment": [
            {"company": "Tech Corp", "role": "Senior Engineer"},
            {"company": "Global Solutions", "role": "Staff Architect"},
        ],
        "education": [
            {"institution": "National University", "degree": "B.Tech Computer Science"},
        ],
        "skills": [
            {"name": "Python"},
            {"name": "PostgreSQL"},
            {"name": "FastAPI"},
            {"name": "Docker"},
            {"name": "Machine Learning"},
        ],
    })
    assert complete_report.score == 1.00
    assert complete_report.percentage == 100
    assert len(complete_report.missing_elements) == 0
    assert len(complete_report.strengths) >= 5


def test_duplicate_profile_entries_do_not_inflate_field_presence() -> None:
    report = calculate_profile_completeness({
        "employment": [
            {"company": "Example Systems", "role": "Engineer", "start_date": "2024-07"},
            {"company": " example systems ", "role": "ENGINEER", "start_date": "2024-07"},
        ],
        "skills": ["Python", {"name": "python"}, " PYTHON ", "SQL", {"name": " sql"}],
    })
    assert report.percentage == 30
    assert "1 work experience recorded" in report.strengths
    assert "Add up to 5 distinct relevant skills to complete this section" in report.missing_elements


def test_candidate_profile_service_sqlite() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CandidateProfileRevision.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    session: Session = session_factory()

    try:
        # Retrieve initialized singleton
        prof = profile_service.get_or_create_profile(session)
        assert prof.id == "default"
        assert prof.completeness_score == 0.0

        # Update profile
        updated = profile_service.update_profile(
            session,
            {
                "name": "Alex Mercer",
                "headline": "Security Engineer",
                "summary": "Specialist in appsec and offline AI pipelines.",
                "contact_info": {"email": "alex@mercer.dev", "location": "Remote"},
                "employment": [{"company": "SecureNet", "role": "Lead Analyst"}],
                "education": [{"institution": "MIT", "degree": "BS CS"}],
                "skills": [{"name": "Python"}, {"name": "Cryptography"}, {"name": "Linux"}],
            },
        )
        assert updated.name == "Alex Mercer"
        assert updated.completeness_score > 0.70

        # Report matches
        report = profile_service.get_profile_report(session)
        assert report.score == updated.completeness_score
    finally:
        session.close()


def test_candidate_profile_api_endpoints() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CandidateProfileRevision.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    app = create_app(session_factory=session_factory)
    app.state.evidence_storage = None
    app.state.evidence_settings = None
    client = TestClient(app)

    # 1. GET profile
    resp = client.get("/api/v1/profile", headers=local_headers())
    assert resp.status_code == 200
    data = resp.json()
    assert "profile" in data
    assert "completeness" in data
    assert data["completeness"]["basis"] == "FIELD_PRESENCE"
    assert data["profile"]["id"] == "default"

    # 2. PUT profile
    update_payload = {
        "name": "Sarah Connor",
        "headline": "Systems Defense Architect",
        "summary": "Resilient systems and autonomous agent protection.",
        "contact_info": {"email": "sarah@resistance.org", "phone": "555-0100"},
        "skills": [{"name": "Python"}, {"name": "Linux"}, {"name": "Hardening"}],
    }
    put_resp = client.put("/api/v1/profile", json=update_payload, headers=local_headers())
    assert put_resp.status_code == 200
    res_data = put_resp.json()
    assert res_data["profile"]["name"] == "Sarah Connor"
    assert res_data["completeness"]["score"] > 0.40
    assert res_data["completeness"]["basis"] == "FIELD_PRESENCE"

    for field, limit in (("name", 255), ("full_name", 255), ("headline", 500)):
        rejected = client.put(
            "/api/v1/profile",
            json={field: "A" * (limit + 1)},
            headers=local_headers(),
        )
        assert rejected.status_code == 422
        assert rejected.json() == {"detail": "INVALID_REQUEST"}

    unchanged = client.get("/api/v1/profile", headers=local_headers())
    assert unchanged.json()["profile"] == res_data["profile"]

    # 3. POST /api/v1/profile/completeness (stateless assessment)
    assess_resp = client.post("/api/v1/profile/completeness", json={"name": "Only Name"}, headers=local_headers())
    assert assess_resp.status_code == 200
    assert assess_resp.json()["score"] == 0.10
    assert assess_resp.json()["basis"] == "FIELD_PRESENCE"

    # 4. POST /api/v1/profile/parse-document
    resume_text = "# Sarah Connor\n\nExperienced Architect.\n\n## Skills\n- Python\n- Rust"
    headers = local_headers()
    headers["x-filename"] = "resume.md"
    parse_resp = client.post(
        "/api/v1/profile/parse-document",
        headers=headers,
        content=resume_text.encode("utf-8"),
    )
    assert parse_resp.status_code == 200
    parsed_json = parse_resp.json()
    assert parsed_json["filename"] == "resume.md"
    assert parsed_json["sections_count"] > 0


def test_candidate_profile_projects_completeness_strength() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CandidateProfileRevision.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)
    session: Session = session_factory()

    try:
        updated = profile_service.update_profile(
            session,
            {
                "name": "Alex Mercer",
                "headline": "Security Engineer",
                "summary": "Specialist in appsec and offline AI pipelines.",
                "contact_info": {"email": "alex@mercer.dev", "location": "Remote"},
                "employment": [{"company": "SecureNet", "role": "Lead Analyst"}],
                "education": [{"institution": "MIT", "degree": "BS CS"}],
                "skills": [{"name": "Python"}, {"name": "Cryptography"}, {"name": "Linux"}],
                "projects": [
                    {"title": "Autonomous Agent", "role": "Creator", "description": "Local-first agent"},
                    {"title": "Job Search Engine", "role": "Maintainer", "description": "Deterministic matcher"},
                ],
            },
        )
        report = profile_service.get_profile_report(session)
        assert report.score == updated.completeness_score
        assert "2 project(s) recorded" in report.strengths
    finally:
        session.close()


def test_map_fact_skill_populates_name() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CandidateProfileRevision.__table__.create(engine)
    CandidateFact.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    app = create_app(session_factory=session_factory)
    app.state.evidence_storage = None
    app.state.evidence_settings = None
    client = TestClient(app)

    # Map fact with section_text and fact_type="SKILL"
    map_resp = client.post(
        "/api/v1/profile/map-fact",
        headers=local_headers(),
        json={
            "fact_type": "SKILL",
            "section_text": "PostgreSQL Database Administration",
        },
    )
    assert map_resp.status_code == 201
    fact_data = map_resp.json()
    assert fact_data["value"]["name"] == "PostgreSQL Database Administration"
    assert fact_data["value"]["text"] == "PostgreSQL Database Administration"


def test_profile_accepts_flat_keys_and_string_skills() -> None:
    engine = create_engine(
        "sqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    CandidateProfile.__table__.create(engine)
    CandidateProfileRevision.__table__.create(engine)
    session_factory = sessionmaker(bind=engine)

    app = create_app(session_factory=session_factory)
    app.state.evidence_storage = None
    app.state.evidence_settings = None
    client = TestClient(app)

    payload = {
        "full_name": "Alex Example",
        "headline": "AI Engineer | Generative AI",
        "summary": "Applied AI engineer focused on LLM applications.",
        "contact_email": "candidate@example.test",
        "phone": "+1-202-555-0148",
        "location": "Example City",
        "linkedin_url": "https://example.test/profile",
        "github_url": "https://example.test/profile",
        "portfolio_url": "https://example.test/profile",
        "skills": ["Python", "FastAPI", "PostgreSQL", "Docker", "PyTorch"],
        "experiences": [
            {"company": "Example Research", "role": "AI Intern", "start_date": "2026-05"},
            {"company": "Example Systems", "role": "Software Engineer Intern", "start_date": "2024-07"},
        ],
        "educations": [
            {"institution": "Example University", "degree": "B.Sc. Computer Science"},
        ],
    }

    put_resp = client.put("/api/v1/profile", json=payload, headers=local_headers())
    assert put_resp.status_code == 200, put_resp.text
    data = put_resp.json()

    assert data["profile"]["name"] == "Alex Example"
    assert data["full_name"] == "Alex Example"
    assert data["contact_email"] == "candidate@example.test"
    assert data["profile"]["contact_info"]["email"] == "candidate@example.test"
    assert data["profile"]["contact_info"]["phone"] == "+1-202-555-0148"
    assert len(data["profile"]["skills"]) == 5
    assert data["profile"]["skills"][0]["name"] == "Python"
    assert "Python" in data["skills_flat"]
    assert len(data["profile"]["employment"]) == 2
    assert len(data["profile"]["education"]) == 1
    assert data["completeness"]["percentage"] == 100

    # Verify GET returns same normalized data
    get_resp = client.get("/api/v1/profile", headers=local_headers())
    assert get_resp.status_code == 200
    get_data = get_resp.json()
    assert get_data["name"] == "Alex Example"
    assert get_data["full_name"] == "Alex Example"
    assert get_data["contact_email"] == "candidate@example.test"
    assert get_data["completeness"]["percentage"] == 100

