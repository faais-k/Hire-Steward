"""Unit tests for Answer Bank consent enforcement remediation."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session
from fastapi.testclient import TestClient

from decimal import Decimal
from backend.app.db.models import (
    AnswerBankItem,
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
)
from backend.app.domain.answer_bank import (
    AnswerBankEntry,
    AnswerBankError,
    ConsentRequiredError,
    VALID_CATEGORIES,
    validate_answer_reuse,
)
from backend.app.services.answer_bank import (
    create_answer_item,
    get_answer_item,
    list_answer_items,
    revoke_answer_item,
)
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.api.dependencies import get_session
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine
from sqlalchemy import select
from sqlalchemy.pool import StaticPool
from sqlalchemy.orm import sessionmaker
from uuid import uuid4


@pytest.fixture
def test_db():
    engine = create_migrated_sqlite_engine()
    session_factory = sessionmaker(bind=engine)
    try:
        with session_factory() as session:
            yield session
    finally:
        engine.dispose()


def test_answer_bank_entry_default_consent_false():
    entry = AnswerBankEntry(
        id="test-1",
        question="Why Hire-Steward?",
        answer="Because it is transparent.",
    )
    assert entry.reuse_consent is False


def test_create_answer_item_defaults_to_no_consent(test_db: Session):
    item = create_answer_item(
        test_db,
        question="What is your greatest strength?",
        answer="Attention to detail and code quality.",
        category="behavioral",
    )
    assert item.reuse_consent is False
    assert item.is_revoked is False

    # Listed without consent_only
    all_items = list_answer_items(test_db, consent_only=False)
    assert len(all_items) == 1

    # Listed with consent_only
    consented_items = list_answer_items(test_db, consent_only=True)
    assert len(consented_items) == 0


def test_consent_only_filtering(test_db: Session):
    # Item 1: No consent
    create_answer_item(
        test_db,
        question="Q1",
        answer="A1",
        category="technical",
        reuse_consent=False,
    )
    # Item 2: Explicit consent granted
    create_answer_item(
        test_db,
        question="Q2",
        answer="A2",
        category="technical",
        reuse_consent=True,
    )

    consented = list_answer_items(test_db, consent_only=True)
    assert len(consented) == 1
    assert consented[0].question == "Q2"


def test_revocation_clears_consent_and_blocks_selection(test_db: Session):
    item = create_answer_item(
        test_db,
        question="Q_revoke",
        answer="A_revoke",
        category="general",
        reuse_consent=True,
    )
    assert item.reuse_consent is True

    # Revoke it
    revoked = revoke_answer_item(test_db, item.id)
    assert revoked.is_revoked is True
    assert revoked.reuse_consent is False

    # Should not appear in consent_only list
    consented = list_answer_items(test_db, consent_only=True)
    assert len(consented) == 0

    # Should not appear in standard list either (include_revoked=False)
    standard = list_answer_items(test_db, include_revoked=False)
    assert len(standard) == 0


def test_ai_answer_question_ignores_unconsented_answers(test_db: Session):
    # Create an answer with consent=False
    create_answer_item(
        test_db,
        question="Tell me about your Python experience",
        answer="5 years of Python development.",
        category="technical",
        reuse_consent=False,
    )

    app = create_app()

    def override_get_session():
        yield test_db

    app.dependency_overrides[get_session] = override_get_session
    try:
        client = TestClient(app)
        res = client.post(
            "/api/v1/ai/answer-question",
            json={"question": "Tell me about your Python experience", "category": "technical"},
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert res.status_code == 200
        data = res.json()
        # Should NOT match unconsented answer from answer bank
        assert data["source"] != "ANSWER_BANK"
        assert data["is_pre_approved"] is False
    finally:
        app.dependency_overrides.pop(get_session, None)


def test_database_migration_resets_historical_consent_raw_sql(tmp_path):
    """Verify at the database SQL level that migration 0008 resets historical consent and sets default to false."""
    from alembic.config import Config
    from alembic import command
    import sqlite3

    db_path = str(tmp_path / "migration_test.db")
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    # Upgrade to 0006 where reuse_consent default was true
    command.upgrade(cfg, "0006_candidate_profile")

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    # Insert legacy item with default (which was true in 0006)
    cur.execute(
        "INSERT INTO answer_bank_items (id, question, answer, category, fact_ids, version, is_revoked, created_at, updated_at) "
        "VALUES ('legacy-default', 'Q default', 'A default', 'general', '[]', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    # Insert legacy item with explicit true
    cur.execute(
        "INSERT INTO answer_bank_items (id, question, answer, category, fact_ids, reuse_consent, version, is_revoked, created_at, updated_at) "
        "VALUES ('legacy-explicit-true', 'Q explicit', 'A explicit', 'general', '[]', 1, 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    conn.commit()

    # Verify both were 1 (true)
    cur.execute("SELECT id, reuse_consent FROM answer_bank_items ORDER BY id")
    rows = cur.fetchall()
    assert rows == [("legacy-default", 1), ("legacy-explicit-true", 1)]
    conn.close()

    # Upgrade to 0008
    command.upgrade(cfg, "0008_consent_cooldown_plans")

    conn = sqlite3.connect(db_path)
    cur = conn.cursor()
    # Verify migration 0008 reset all historical items to 0 (false)
    cur.execute("SELECT id, reuse_consent FROM answer_bank_items ORDER BY id")
    rows_after = cur.fetchall()
    assert rows_after == [("legacy-default", 0), ("legacy-explicit-true", 0)]

    # Insert new record without reuse_consent, verify new default is 0 (false)
    cur.execute(
        "INSERT INTO answer_bank_items (id, question, answer, category, fact_ids, version, is_revoked, created_at, updated_at) "
        "VALUES ('new-post-0008', 'Q new', 'A new', 'general', '[]', 1, 0, CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)"
    )
    conn.commit()
    cur.execute("SELECT reuse_consent FROM answer_bank_items WHERE id = 'new-post-0008'")
    new_val = cur.fetchone()[0]
    assert new_val == 0
    conn.close()


def test_answer_bank_situational_category_supported(test_db: Session) -> None:
    """Verify FR-35 situational category in validation and database creation."""
    assert "situational" in VALID_CATEGORIES

    entry = AnswerBankEntry(
        id="sit-entry-1",
        question="How do you resolve a high-stakes disagreement with a tech lead?",
        answer="I present empirical metrics, align on business impact, and document the agreed trade-off.",
        category="situational",
        reuse_consent=True,
    )
    # validate should succeed without AnswerBankError
    entry.validate()
    assert entry.category == "situational"

    # Database service creation with category situational
    item = create_answer_item(
        test_db,
        question="Describe how you handled an unexpected cloud outage.",
        answer="Activated incident response playbook and failed over to replica.",
        category="situational",
        reuse_consent=True,
    )
    assert item.category == "situational"
    assert item.reuse_consent is True

    fetched = get_answer_item(test_db, item.id)
    assert fetched is not None
    assert fetched.category == "situational"


def test_consent_required_error_defined_and_raised_on_reuse() -> None:
    """Verify ConsentRequiredError definition and failure mode when attempting to reuse unconsented answer."""
    # Check inheritance and defaults
    assert issubclass(ConsentRequiredError, AnswerBankError)
    err = ConsentRequiredError()
    assert err.code == "CONSENT_REQUIRED"
    assert "ConsentRequiredError" in err.message
    assert ConsentRequiredError.__doc__ == "Attempting to reuse non-consented answer raises ConsentRequiredError."

    # Unconsented answer raises on reuse validation
    unconsented_entry = AnswerBankEntry(
        id="ans-unconsented",
        question="What are your compensation expectations?",
        answer="Confidential",
        category="compensation",
        reuse_consent=False,
    )
    with pytest.raises(ConsentRequiredError) as exc_info:
        unconsented_entry.validate_for_reuse()
    assert exc_info.value.code == "CONSENT_REQUIRED"

    with pytest.raises(ConsentRequiredError):
        validate_answer_reuse(unconsented_entry)

    with pytest.raises(ConsentRequiredError):
        unconsented_entry.check_reuse_consent()

    # Revoked answer raises on reuse validation
    revoked_entry = AnswerBankEntry(
        id="ans-revoked",
        question="Revoked question",
        answer="Outdated response",
        category="technical",
        reuse_consent=False,
        is_revoked=True,
    )
    with pytest.raises(ConsentRequiredError) as exc_rev:
        revoked_entry.validate_for_reuse()
    assert exc_rev.value.code == "CONSENT_REQUIRED"

    # Consented, non-revoked answer passes reuse validation
    consented_entry = AnswerBankEntry(
        id="ans-consented",
        question="Situational problem solving",
        answer="Systematic root-cause analysis",
        category="situational",
        reuse_consent=True,
        is_revoked=False,
    )
    consented_entry.validate_for_reuse()  # Does not raise
    validate_answer_reuse(consented_entry)  # Does not raise


def test_preparation_plan_attaches_consented_answers_and_excludes_unconsented(tmp_path) -> None:
    """Verify POST /api/v1/preparation/plan attaches consented answers and excludes unconsented ones."""
    from alembic.config import Config
    from alembic import command

    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    config = Config("backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")

    session_factory = sessionmaker(bind=engine, expire_on_commit=False)
    storage_root = tmp_path / "evidence_prep_answers"
    storage_root.mkdir(parents=True, exist_ok=True)
    settings = EvidenceSettings(storage_root=storage_root)

    with session_factory() as session:
        # Seed Employer & Posting
        sub = EmployerSubscription(
            id="sub_prep_ans_01",
            source_name="lever",
            employer_handle="test-employer",
            display_name="Test Employer",
            is_enabled=True,
        )
        session.add(sub)

        posting = JobPosting(
            id="post_prep_ans_01",
            subscription_id=sub.id,
            posting_id="test_role_01",
            current_raw_hash="2" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid4()),
        )
        session.add(posting)

        snapshot = JobPostingSnapshot(
            id="snap_prep_ans_01",
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=posting.last_seen_run_id,
            source_raw_hash="2" * 64,
            title="Senior AI Engineer",
            location="Remote",
            description_plain="Full-lifecycle AI systems development using Python and PyTorch.",
        )
        session.add(snapshot)

        # Compensation floor
        comp = session.get(CompensationPreference, 1)
        if comp:
            comp.amount = 1500000
        else:
            session.add(
                CompensationPreference(
                    id=1,
                    amount=1500000,
                    currency="INR",
                    period="YEAR",
                    version=1,
                )
            )

        # Seed verified compensation assessment to satisfy deterministic policy gate
        comp_assess = CompensationAssessment(
            id="assess_prep_ans_01",
            job_reference=posting.id,
            reported_status="PAID",
            evidence_verification_state="VERIFIED",
            source_period="YEAR",
            source_amount=Decimal("2000000.00"),
            threshold_amount=Decimal("1500000.00"),
            threshold_currency="INR",
            threshold_period="YEAR",
            threshold_version=1,
            outcome="MEETS_THRESHOLD",
            reason_code="MEETS_THRESHOLD",
            explanation="Verified compensation satisfies floor.",
        )
        session.add(comp_assess)

        # Seed Answer Bank items: 1 consented, 1 unconsented, 1 revoked
        ans_consented = AnswerBankItem(
            id="ans_consented_01",
            question="Tell me about your Python architecture experience.",
            answer="Designed modular monoliths with strict typing and domain isolation.",
            category="situational",
            reuse_consent=True,
            is_revoked=False,
            version=1,
        )
        ans_unconsented = AnswerBankItem(
            id="ans_unconsented_02",
            question="What is your current notice period?",
            answer="30 days",
            category="logistics",
            reuse_consent=False,
            is_revoked=False,
            version=1,
        )
        ans_revoked = AnswerBankItem(
            id="ans_revoked_03",
            question="Legacy behavioral question",
            answer="Old answer",
            category="behavioral",
            reuse_consent=False,
            is_revoked=True,
            version=1,
        )
        session.add_all([ans_consented, ans_unconsented, ans_revoked])
        session.commit()

    app = create_app(session_factory=session_factory, evidence_settings=settings)
    with TestClient(app, base_url="http://localhost") as client:
        resp = client.post(
            "/api/v1/preparation/plan",
            json={
                "job_posting_id": "post_prep_ans_01",
                "resume_text": "# Resume Markdown\n10 years experience",
                "cover_letter_text": "# Cover Letter Markdown\nExcited to apply",
                "approve": False,
            },
            headers={"host": "localhost", "origin": "http://localhost"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "plan_id" in data
        plan_id = data["plan_id"]

    # Inspect persisted SubmissionPlanModel in database
    with session_factory() as session:
        plan_model = session.scalar(
            select(SubmissionPlanModel).where(SubmissionPlanModel.id == plan_id)
        )
        assert plan_model is not None
        answers_json = plan_model.answers_json
        assert len(answers_json) == 1
        assert answers_json[0]["question"] == "Tell me about your Python architecture experience."
        assert answers_json[0]["category"] == "situational"
        assert answers_json[0]["reuse_consent"] is True

        # Confirm unconsented and revoked answers are NOT included
        stored_questions = [a["question"] for a in answers_json]
        assert "What is your current notice period?" not in stored_questions
        assert "Legacy behavioral question" not in stored_questions

    engine.dispose()
