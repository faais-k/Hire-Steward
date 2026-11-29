"""Adversarial stress-test suite for Milestone 4 (FR-33, FR-34, FR-35, FR-36).

Authored by Challenger 1 (Adversarial Empirical Verifier).
Validates:
1. FR-33: Evidence-Grounded Resume Tailoring
   - Empty profile yields has_sufficient_evidence=False with exactly zero markdown emitted.
   - Refusal to hallucinate credentials, titles, dates, companies, or metrics.
   - Conflicted facts are excluded from positive claims.
   - All-rejected or all-superseded facts yield empty evidence result.
2. FR-34: Evidence-Grounded Cover Letter Synthesis
   - Prohibition of corporate clichés across diverse profile inputs.
   - Honest epistemic disclosures acknowledging unevidenced requirements as gaps.
3. FR-35: Reusable Answer Bank & Consent
   - Category validation accepts "situational" and rejects invalid/adversarial categories.
   - Attempting to reuse non-consented or revoked answer raises ConsentRequiredError(code="CONSENT_REQUIRED").
   - POST /api/v1/preparation/plan strictly loads and attaches consented answers and omits unconsented/revoked.
4. FR-36: Immutable Submission Plan Freeze
   - Cryptographic immutability and bit-flip detection across resume markdown, resume hash,
     cover letter markdown, cover letter hash, answers_json, and packet_sha256.
   - Verifies all bit-flips cause integrity failure and reject approval via API.
"""

from __future__ import annotations

import copy
import hashlib
import json
from decimal import Decimal
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, select
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import StaticPool
from alembic.config import Config
from alembic import command

from backend.app.api.dependencies import get_session
from backend.app.db.models import (
    AnswerBankItem,
    CandidateFact,
    CandidateProfile,
    CompensationAssessment,
    CompensationPreference,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.domain.answer_bank import (
    AnswerBankEntry,
    AnswerBankError,
    ConsentRequiredError,
    VALID_CATEGORIES,
    validate_answer_reuse,
)
from backend.app.domain.application_preparation import (
    ApplicationDraft,
    build_application_draft,
    filter_usable_evidence,
    generate_tailored_cover_letter,
    generate_tailored_resume,
)
from backend.app.domain.candidate_evidence import FactType, FactVerificationState
from backend.app.domain.job_matching import (
    CandidateEvidenceItem,
    JobRequirement,
    RequirementCategory,
    RequirementEvaluation,
    RequirementMatchStatus,
    ProvenanceReference,
)
from backend.app.domain.submission_plan import SubmissionPlan, SubmissionAnswer
from backend.app.evidence_config import EvidenceSettings
from backend.app.main import create_app
from backend.app.services.answer_bank import (
    create_answer_item,
    list_answer_items,
    revoke_answer_item,
)
from backend.app.services.application_preparation import prepare_application_draft
from backend.app.services.simulation_service import (
    SimulationIntegrityError,
    SimulationMaterialsError,
    approve_submission_plan_and_application,
    compute_canonical_packet_hash,
    sha256_hex,
    verify_plan_integrity,
)


# ==============================================================================
# Fixtures & Helpers
# ==============================================================================

@pytest.fixture
def sqlite_engine():
    engine = create_engine(
        "sqlite+pysqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    config = Config("backend/alembic.ini")
    with engine.connect() as connection:
        config.attributes["connection"] = connection
        command.upgrade(config, "head")
    yield engine
    engine.dispose()


@pytest.fixture
def db_session(sqlite_engine):
    session_factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
    with session_factory() as session:
        yield session


def make_test_evidence(
    fact_id: str,
    fact_type: str,
    value: dict,
    verification_state: str = FactVerificationState.DOCUMENT_SUPPORTED.value,
    is_conflicted: bool = False,
    is_active: bool = True,
) -> CandidateEvidenceItem:
    return CandidateEvidenceItem(
        fact_id=fact_id,
        fact_type=fact_type,
        value=value,
        verification_state=verification_state,
        is_active=is_active,
        is_conflicted=is_conflicted,
        provenance=[
            ProvenanceReference(
                provenance_id=str(uuid4()),
                document_version_id=str(uuid4()),
                byte_start=0,
                byte_end=30,
                evidence_hash="f" * 64,
                method="EXACT_SPAN",
            )
        ],
    )


PROHIBITED_CORPORATE_CLICHES = [
    "think outside the box",
    "synergy",
    "synergies",
    "synergistic",
    "hit the ground running",
    "rockstar",
    "ninja",
    "guru",
    "wizard",
    "wear many hats",
    "hard worker",
    "hard-working",
    "results-driven",
    "results-oriented",
    "go-getter",
    "team player",
    "dynamic self-starter",
    "fast-paced environment",
    "proven track record",
    "wheelhouse",
    "low-hanging fruit",
    "move the needle",
    "circle back",
    "touch base",
    "paradigm shift",
    "give 110%",
    "deep dive",
    "value-add",
    "game changer",
    "thought leader",
]


# ==============================================================================
# Task 1: Adversarial Test FR-33 (Resume Tailoring)
# ==============================================================================

class TestAdversarialFR33ResumeTailoring:
    """Adversarial validation of FR-33 Evidence-Grounded Resume Tailoring."""

    def test_empty_candidate_profile_emits_zero_markdown_and_no_hallucinations(self):
        """Verifies empty candidate evidence profile produces has_sufficient_evidence=False
        with exactly zero markdown emitted, refusing to hallucinate credentials."""
        lists_json = [
            {"title": "Required Skills", "items": ["Python", "Kubernetes", "AWS", "Machine Learning"]},
            {"title": "Preferred", "items": ["Ph.D. in Computer Science", "10+ years experience"]},
        ]

        draft = build_application_draft(
            job_posting_id="post_adv_001",
            job_title="Principal AI Infrastructure Architect",
            employer_handle="hyperscale-ai",
            lists_json=lists_json,
            description_plain="Leading hyperscale AI platform architecture.",
            workplace_type="remote",
            location="Remote",
            candidate_evidence=[],  # EMPTY
        )

        # 1. Truthful refusal invariant
        assert draft.has_sufficient_evidence is False
        assert draft.resume_markdown == "", f"Expected empty resume markdown, got: {draft.resume_markdown}"
        assert draft.cover_letter_markdown == "", f"Expected empty cover letter, got: {draft.cover_letter_markdown}"
        assert len(draft.addressed_requirements) == 0
        assert len(draft.unreviewed_claims) == 0
        assert len(draft.conflicted_claims) == 0

        # 2. All job requirements are honestly mapped to gaps
        assert len(draft.evidence_gaps) >= 6
        for gap in draft.evidence_gaps:
            assert "No recorded evidence" in gap.gap_explanation

        # 3. Explicit heuristic notice
        assert "Truthful Application Invariant" in draft.heuristic_notice
        assert "Hire-Steward refuses to fabricate credentials" in draft.heuristic_notice

    def test_all_rejected_or_superseded_facts_treated_as_empty_profile(self):
        """Candidate profile with only REJECTED and SUPERSEDED facts must produce zero markdown."""
        rej_emp = make_test_evidence(
            "f_rej", FactType.EMPLOYMENT.value,
            {"title": "Chief AI Officer", "employer": "MegaCorp", "start_date": "2015"},
            verification_state=FactVerificationState.REJECTED.value,
        )
        sup_skill = make_test_evidence(
            "f_sup", FactType.SKILL.value,
            {"name": "Quantum Computing", "years_experience": 10},
            verification_state=FactVerificationState.SUPERSEDED.value,
        )

        draft = build_application_draft(
            job_posting_id="post_adv_002",
            job_title="Chief AI Officer",
            employer_handle="megacorp",
            lists_json=[{"title": "Requirements", "items": ["Quantum Computing", "Chief AI Officer"]}],
            description_plain="Executive role",
            workplace_type="remote",
            location="Remote",
            candidate_evidence=[rej_emp, sup_skill],
        )

        assert draft.has_sufficient_evidence is False
        assert draft.resume_markdown == ""
        assert draft.cover_letter_markdown == ""
        assert "MegaCorp" not in draft.resume_markdown
        assert "Quantum Computing" not in draft.resume_markdown

    def test_no_fabricated_job_titles_dates_companies_or_metrics(self):
        """Stress-test: target job has lofty unevidenced requirements.
        Assert that the generated resume NEVER borrows, hallucinates, or fabricates
        titles, companies, dates, or metrics from the target job posting."""
        # Candidate only has 1 verified skill: Python (3 years) at a modest startup
        real_emp = make_test_evidence(
            "f_emp_real", FactType.EMPLOYMENT.value,
            {
                "title": "Junior Python Developer",
                "employer": "Local Startup LLC",
                "start_date": "2021-01-01",
                "end_date": "2023-01-01",
                "description": "Fixed backend bugs and maintained unit tests.",
                "skills": ["Python"],
            },
            verification_state=FactVerificationState.USER_VERIFIED.value,
        )
        real_skill = make_test_evidence(
            "f_skill_real", FactType.SKILL.value,
            {"name": "Python", "years_experience": 2},
            verification_state=FactVerificationState.USER_VERIFIED.value,
        )

        # Job posting demands extravagant qualifications
        lofty_lists = [
            {
                "title": "Requirements",
                "items": [
                    "Staff AI Fellow with 15+ years experience",
                    "Ex-Google or Ex-DeepMind engineering lead",
                    "Managed $50M cloud compute budgets",
                    "Ph.D. in Deep Learning from Stanford or MIT",
                    "Authored 20+ NeurIPS/ICML publications",
                ],
            }
        ]

        draft = build_application_draft(
            job_posting_id="post_adv_lofty",
            job_title="Staff AI Fellow",
            employer_handle="deepmind-ai",
            lists_json=lofty_lists,
            description_plain="Lead deep learning frontier models.",
            workplace_type="hybrid",
            location="London, UK",
            candidate_evidence=[real_emp, real_skill],
        )

        assert draft.has_sufficient_evidence is True
        md = draft.resume_markdown

        # Verify candidate's real facts are preserved
        assert "Junior Python Developer" in md
        assert "Local Startup LLC" in md
        assert "2021-01-01" in md
        assert "2023-01-01" in md

        # Assert zero hallucination of ungrounded requirements
        hallucinated_tokens = [
            "Staff AI Fellow with 15+ years",
            "Ex-Google",
            "Ex-DeepMind",
            "$50M",
            "Ph.D.",
            "Stanford",
            "MIT",
            "NeurIPS",
            "ICML",
            "15+ years",
        ]
        for token in hallucinated_tokens:
            assert token not in md, f"Fabricated token '{token}' detected in resume markdown!"

    def test_conflicted_facts_strictly_excluded_from_positive_resume_claims(self):
        """Conflicted facts must never be emitted as positive skill bullet points."""
        conf_skill = make_test_evidence(
            "f_conf", FactType.SKILL.value,
            {"name": "Rust", "years_experience": 5},
            verification_state=FactVerificationState.CONFLICTED.value,
            is_conflicted=True,
        )
        doc_skill = make_test_evidence(
            "f_doc", FactType.SKILL.value,
            {"name": "Python", "years_experience": 3},
            verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
        )

        draft = build_application_draft(
            job_posting_id="post_adv_conf",
            job_title="Backend Engineer",
            employer_handle="rust-python-shop",
            lists_json=[{"title": "Requirements", "items": ["Rust", "Python"]}],
            description_plain="Backend systems in Rust and Python",
            workplace_type="remote",
            location="Remote",
            candidate_evidence=[conf_skill, doc_skill],
        )

        assert draft.has_sufficient_evidence is True
        # Rust is conflicted, so must NOT be in positive bullet points
        assert "- **Rust**" not in draft.resume_markdown
        # Python is supported, so must be present
        assert "- **Python**" in draft.resume_markdown
        # Conflicted claims audit log has Rust
        assert any(c.fact_id == "f_conf" for c in draft.conflicted_claims)


# ==============================================================================
# Task 2: Adversarial Test FR-34 (Cover Letter)
# ==============================================================================

class TestAdversarialFR34CoverLetter:
    """Adversarial validation of FR-34 Evidence-Grounded Cover Letter Synthesis."""

    @pytest.mark.parametrize(
        "evidence_type",
        ["skills_only", "employment_and_skills", "project_only", "education_only"],
    )
    def test_cliche_prohibition_zero_prohibited_cliches_in_cover_letter(self, evidence_type: str):
        """Assert zero prohibited corporate clichés appear in generated cover letters
        under diverse candidate evidence configurations."""
        evidence_map = {
            "skills_only": [
                make_test_evidence("f1", FactType.SKILL.value, {"name": "Python"}),
                make_test_evidence("f2", FactType.SKILL.value, {"name": "FastAPI"}),
            ],
            "employment_and_skills": [
                make_test_evidence("f1", FactType.EMPLOYMENT.value, {"title": "Software Engineer", "employer": "Apex Co"}),
                make_test_evidence("f2", FactType.SKILL.value, {"name": "Python"}),
            ],
            "project_only": [
                make_test_evidence("f1", FactType.PROJECT.value, {"name": "Orchestrator", "technologies": ["Python", "Docker"]}),
            ],
            "education_only": [
                make_test_evidence("f1", FactType.EDUCATION.value, {"credential": "B.S. Computer Science", "institution": "State University"}),
            ],
        }

        draft = build_application_draft(
            job_posting_id=f"job_cliche_{evidence_type}",
            job_title="Senior Platform Engineer",
            employer_handle="enterprise-solutions",
            lists_json=[{"title": "Requirements", "items": ["Python", "FastAPI", "Distributed Systems"]}],
            description_plain="Platform engineering role",
            workplace_type="remote",
            location="Remote",
            candidate_evidence=evidence_map[evidence_type],
        )

        letter_lower = draft.cover_letter_markdown.lower()
        for cliche in PROHIBITED_CORPORATE_CLICHES:
            assert cliche not in letter_lower, (
                f"Prohibited cliché '{cliche}' detected in cover letter for {evidence_type}!\n"
                f"Cover Letter:\n{draft.cover_letter_markdown}"
            )

    def test_honest_epistemic_disclosures_explicitly_acknowledge_gaps(self):
        """Verify unevidenced requirements are explicitly acknowledged as gaps in cover letter."""
        py_skill = make_test_evidence("f_py", FactType.SKILL.value, {"name": "Python"})

        # Job posting requires Python, plus two requirements the candidate has no evidence for
        lists_json = [
            {"title": "Requirements", "items": ["Python", "Rust", "Apache Kafka"]},
        ]

        draft = build_application_draft(
            job_posting_id="post_gaps_001",
            job_title="Data Platform Engineer",
            employer_handle="data-infra-inc",
            lists_json=lists_json,
            description_plain="Kafka and Rust pipelines",
            workplace_type="remote",
            location="Remote",
            candidate_evidence=[py_skill],
        )

        letter = draft.cover_letter_markdown

        # Must mention verified Python capability
        assert "Python" in letter

        # Must explicitly acknowledge gaps with honest epistemic language
        assert "does not currently contain documentation" in letter
        # Both gap requirements or at least the stated gaps must be cited
        assert "Rust" in letter or "Apache Kafka" in letter


# ==============================================================================
# Task 3: Adversarial Test FR-35 (Answer Bank & Consent)
# ==============================================================================

class TestAdversarialFR35AnswerBankConsent:
    """Adversarial validation of FR-35 Reusable Answer Bank & Consent."""

    def test_category_validation_accepts_situational_and_rejects_invalids(self):
        """Verify 'situational' is accepted while invalid/adversarial categories are rejected."""
        assert "situational" in VALID_CATEGORIES

        # 1. 'situational' category succeeds
        entry = AnswerBankEntry(
            id="ans-sit-01",
            question="Describe a difficult production outage you handled.",
            answer="Isolated the faulty database connection pool and applied graceful backoff.",
            category="situational",
            reuse_consent=False,
        )
        entry.validate()  # Must not raise

        # 2. Adversarial invalid categories
        invalid_categories = [
            "invalid_category",
            "",
            "   ",
            "behavior",  # Missing 'al'
            "SITUATIONAL",  # Wrong case
            "sql_injection' OR '1'='1",
            "general_questions",
            "unclassified",
        ]

        for inv_cat in invalid_categories:
            bad_entry = AnswerBankEntry(
                id=f"ans-bad-{uuid4().hex[:4]}",
                question="Test question?",
                answer="Test answer.",
                category=inv_cat,
            )
            with pytest.raises(AnswerBankError) as exc_info:
                bad_entry.validate()
            assert exc_info.value.code == "INVALID_CATEGORY"
            assert "Must be one of:" in exc_info.value.message

    def test_reuse_consent_enforcement_raises_consent_required_error(self):
        """Verify ConsentRequiredError is raised with code='CONSENT_REQUIRED'
        when attempting to reuse an answer where reuse_consent=False or is_revoked=True."""
        # Check domain inheritance
        assert issubclass(ConsentRequiredError, AnswerBankError)

        # Case A: reuse_consent=False, is_revoked=False
        unconsented = AnswerBankEntry(
            id="ans-no-consent",
            question="What is your architecture philosophy?",
            answer="Keep it simple and evidence-backed.",
            category="situational",
            reuse_consent=False,
            is_revoked=False,
        )
        with pytest.raises(ConsentRequiredError) as exc_a:
            unconsented.validate_for_reuse()
        assert exc_a.value.code == "CONSENT_REQUIRED"

        with pytest.raises(ConsentRequiredError):
            validate_answer_reuse(unconsented)

        with pytest.raises(ConsentRequiredError):
            unconsented.check_reuse_consent()

        with pytest.raises(ConsentRequiredError):
            unconsented.assert_can_reuse()

        # Case B: reuse_consent=True, but is_revoked=True
        revoked = AnswerBankEntry(
            id="ans-revoked",
            question="Old question",
            answer="Old answer",
            category="technical",
            reuse_consent=False,
            is_revoked=True,
        )
        with pytest.raises(ConsentRequiredError) as exc_b:
            revoked.validate_for_reuse()
        assert exc_b.value.code == "CONSENT_REQUIRED"

        with pytest.raises(ConsentRequiredError):
            validate_answer_reuse(revoked)

        # Case C: Attempting to grant consent on revoked entry fails validation
        forbidden_revoked_consent = AnswerBankEntry(
            id="ans-illegal-consent",
            question="Old question",
            answer="Old answer",
            category="technical",
            reuse_consent=True,
            is_revoked=True,
        )
        with pytest.raises(AnswerBankError) as exc_c:
            forbidden_revoked_consent.validate()
        assert exc_c.value.code == "REVOKED_ANSWER_CONSENT_FORBIDDEN"

        # Case D: Valid consented answer passes
        valid_consented = AnswerBankEntry(
            id="ans-valid",
            question="Valid situational question",
            answer="Valid answer",
            category="situational",
            reuse_consent=True,
            is_revoked=False,
        )
        valid_consented.validate_for_reuse()  # No exception
        validate_answer_reuse(valid_consented)  # No exception

    def test_preparation_plan_creation_attaches_consented_omits_unconsented(
        self, sqlite_engine, tmp_path
    ):
        """Verify POST /api/v1/preparation/plan loads and attaches consented answers
        while strictly omitting unconsented and revoked ones."""
        session_factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        storage_root = tmp_path / "storage_adv_prep"
        storage_root.mkdir(parents=True, exist_ok=True)
        settings = EvidenceSettings(storage_root=storage_root)

        with session_factory() as session:
            # Setup prerequisite employer & posting
            sub = EmployerSubscription(
                id="sub_adv_ans_01",
                source_name="lever",
                employer_handle="fintech-corp",
                display_name="FinTech Corp",
                is_enabled=True,
            )
            session.add(sub)

            posting = JobPosting(
                id="post_adv_ans_01",
                subscription_id=sub.id,
                posting_id="fintech-ai-01",
                current_raw_hash="3" * 64,
                lifecycle_status="ACTIVE",
                last_seen_run_id=str(uuid4()),
            )
            session.add(posting)

            snapshot = JobPostingSnapshot(
                id="snap_adv_ans_01",
                subscription_id=sub.id,
                posting_id=posting.id,
                run_id=posting.last_seen_run_id,
                source_raw_hash="3" * 64,
                title="Lead AI Engineer",
                location="Remote",
                description_plain="AI backend systems.",
            )
            session.add(snapshot)

            # Seed compensation preference & assessment to satisfy eligibility
            session.merge(
                CompensationPreference(
                    id=1,
                    amount=2000000,
                    currency="INR",
                    period="YEAR",
                    version=1,
                )
            )
            session.add(
                CompensationAssessment(
                    id="assess_adv_ans_01",
                    job_reference=posting.id,
                    reported_status="PAID",
                    evidence_verification_state="VERIFIED",
                    source_period="YEAR",
                    source_amount=Decimal("2500000.00"),
                    threshold_amount=Decimal("2000000.00"),
                    threshold_currency="INR",
                    threshold_period="YEAR",
                    threshold_version=1,
                    outcome="MEETS_THRESHOLD",
                    reason_code="MEETS_THRESHOLD",
                    explanation="Verified compensation satisfies floor.",
                )
            )

            # Seed 4 answer bank entries:
            # 1. Consented situational answer (MUST BE ATTACHED)
            session.add(
                AnswerBankItem(
                    id="ans_consented_sit",
                    question="How do you handle production incidents?",
                    answer="Triage, mitigate impact, communicate, and conduct blameless postmortem.",
                    category="situational",
                    reuse_consent=True,
                    is_revoked=False,
                    version=1,
                )
            )
            # 2. Unconsented technical answer (MUST BE EXCLUDED)
            session.add(
                AnswerBankItem(
                    id="ans_unconsented_tech",
                    question="What is asyncio event loop?",
                    answer="Asyncio loop schedules tasks cooperatively.",
                    category="technical",
                    reuse_consent=False,
                    is_revoked=False,
                    version=1,
                )
            )
            # 3. Revoked answer (MUST BE EXCLUDED)
            session.add(
                AnswerBankItem(
                    id="ans_revoked_hist",
                    question="Legacy question",
                    answer="Legacy answer",
                    category="behavioral",
                    reuse_consent=False,
                    is_revoked=True,
                    version=1,
                )
            )
            # 4. Another unconsented answer (MUST BE EXCLUDED)
            session.add(
                AnswerBankItem(
                    id="ans_unconsented_comp",
                    question="Salary expectation?",
                    answer="Negotiable",
                    category="compensation",
                    reuse_consent=False,
                    is_revoked=False,
                    version=1,
                )
            )
            session.commit()

        app = create_app(session_factory=session_factory, evidence_settings=settings)
        with TestClient(app, base_url="http://localhost") as client:
            resp = client.post(
                "/api/v1/preparation/plan",
                json={
                    "job_posting_id": "post_adv_ans_01",
                    "resume_text": "# Resume Markdown\nBackend Architect",
                    "cover_letter_text": "# Cover Letter Markdown\nDear Team",
                    "approve": False,
                },
                headers={"host": "localhost", "origin": "http://localhost"},
            )
            assert resp.status_code == 200
            plan_id = resp.json()["plan_id"]

        # Verify in database that only the consented situational answer is attached
        with session_factory() as session:
            plan = session.scalar(select(SubmissionPlanModel).where(SubmissionPlanModel.id == plan_id))
            assert plan is not None
            answers = plan.answers_json
            assert len(answers) == 1
            assert answers[0]["question"] == "How do you handle production incidents?"
            assert answers[0]["category"] == "situational"
            assert answers[0]["reuse_consent"] is True

            questions = [a["question"] for a in answers]
            assert "What is asyncio event loop?" not in questions
            assert "Legacy question" not in questions
            assert "Salary expectation?" not in questions


# ==============================================================================
# Task 4: Adversarial Test FR-36 (Submission Plan Freeze)
# ==============================================================================

class TestAdversarialFR36SubmissionPlanFreeze:
    """Adversarial validation of FR-36 Immutable Submission Plan Freeze.
    Verifies cryptographic immutability and that bit-flips in any component
    fail integrity verification and reject approval."""

    def _setup_baseline_plan(self, session: Session) -> tuple[TrackedApplication, SubmissionPlanModel]:
        """Helper to create a valid baseline application and frozen submission plan."""
        app_id = f"app_{uuid4().hex[:8]}"
        plan_id = f"plan_{uuid4().hex[:8]}"
        posting_id = f"post_{uuid4().hex[:8]}"

        sub = EmployerSubscription(
            id=f"sub_{uuid4().hex[:8]}",
            source_name="lever",
            employer_handle="crypto-safeguard",
            display_name="Crypto Safeguard",
            is_enabled=True,
        )
        session.add(sub)

        posting = JobPosting(
            id=posting_id,
            subscription_id=sub.id,
            posting_id=f"job_{uuid4().hex[:8]}",
            current_raw_hash="4" * 64,
            lifecycle_status="ACTIVE",
            last_seen_run_id=str(uuid4()),
        )
        session.add(posting)

        app = TrackedApplication(
            id=app_id,
            job_posting_id=posting_id,
            status="PREPARING",
            review_approval_state="REVIEW_REQUIRED",
        )
        session.add(app)
        session.flush()

        resume_text = "# Original Frozen Resume\nExperienced Systems Engineer"
        cover_text = "Dear Hiring Team,\nI am writing to express my interest."
        answers = [
            SubmissionAnswer(
                question="Why this role?",
                answer="Aligns with verified experience.",
                category="situational",
                reuse_consent=True,
            )
        ]

        plan_domain = SubmissionPlan.create(
            plan_id=plan_id,
            application_id=app_id,
            job_posting_id=posting_id,
            employer_handle="crypto-safeguard",
            target_role="Lead Systems Engineer",
            resume_markdown=resume_text,
            cover_letter_markdown=cover_text,
            answers=answers,
            is_compensation_eligible=True,
            is_cooldown_clear=True,
            compensation_threshold_version=1,
            review_state="UNREVIEWED",
        )

        plan_model = SubmissionPlanModel(
            id=plan_domain.plan_id,
            application_id=plan_domain.application_id,
            job_posting_id=plan_domain.job_posting_id,
            employer_handle=plan_domain.employer_handle,
            target_role=plan_domain.target_role,
            resume_sha256=plan_domain.resume_sha256,
            cover_letter_sha256=plan_domain.cover_letter_sha256,
            packet_sha256=plan_domain.packet_sha256,
            resume_markdown=resume_text,
            cover_letter_markdown=cover_text,
            review_state=plan_domain.review_state,
            answers_json=[a.to_dict() for a in plan_domain.answers],
            is_compensation_eligible=plan_domain.is_compensation_eligible,
            is_cooldown_clear=plan_domain.is_cooldown_clear,
            compensation_threshold_version=plan_domain.compensation_threshold_version,
            status=plan_domain.status,
        )
        session.add(plan_model)
        session.commit()
        return app, plan_model

    def test_bit_flip_in_frozen_resume_markdown_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Flipping a single byte in resume_markdown causes RESUME_HASH_MISMATCH and rejects approval."""
        app, plan = self._setup_baseline_plan(db_session)

        # Baseline check before tampering
        verify_plan_integrity(plan)

        # Bit flip: modify 1 character in frozen resume
        plan.resume_markdown = plan.resume_markdown + "!"
        db_session.commit()

        # 1. verify_plan_integrity raises RESUME_HASH_MISMATCH
        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "RESUME_HASH_MISMATCH"

        # 2. approve_submission_plan_and_application rejects approval
        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "RESUME_HASH_MISMATCH"

    def test_bit_flip_in_resume_sha256_digest_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Flipping a single character in stored resume_sha256 causes RESUME_HASH_MISMATCH and rejects approval."""
        app, plan = self._setup_baseline_plan(db_session)

        # Flip the first hex character
        original_hash = plan.resume_sha256
        flipped_char = "0" if original_hash[0] != "0" else "1"
        plan.resume_sha256 = flipped_char + original_hash[1:]
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "RESUME_HASH_MISMATCH"

        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "RESUME_HASH_MISMATCH"

    def test_bit_flip_in_cover_letter_markdown_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Flipping a single character in cover_letter_markdown causes COVER_LETTER_HASH_MISMATCH."""
        app, plan = self._setup_baseline_plan(db_session)

        # Flip character in cover letter
        plan.cover_letter_markdown = plan.cover_letter_markdown.replace("Dear", "Hear")
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "COVER_LETTER_HASH_MISMATCH"

        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "COVER_LETTER_HASH_MISMATCH"

    def test_bit_flip_in_cover_letter_sha256_digest_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Flipping a character in stored cover_letter_sha256 causes COVER_LETTER_HASH_MISMATCH."""
        app, plan = self._setup_baseline_plan(db_session)

        orig = plan.cover_letter_sha256
        flipped = ("a" if orig[-1] != "a" else "b")
        plan.cover_letter_sha256 = orig[:-1] + flipped
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "COVER_LETTER_HASH_MISMATCH"

        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "COVER_LETTER_HASH_MISMATCH"

    def test_bit_flip_in_answers_json_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Tampering with answers_json content or consent flags alters canonical packet digest
        and triggers PACKET_HASH_MISMATCH, rejecting approval."""
        app, plan = self._setup_baseline_plan(db_session)

        # Tamper: modify answer text in JSON
        tampered_answers = copy.deepcopy(plan.answers_json)
        tampered_answers[0]["answer"] = "Tampered unauthorized answer text"
        plan.answers_json = tampered_answers
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "PACKET_HASH_MISMATCH"

        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "PACKET_HASH_MISMATCH"

    def test_bit_flip_in_packet_sha256_fails_integrity_and_rejects_approval(
        self, db_session: Session
    ):
        """Flipping a single character in stored packet_sha256 causes PACKET_HASH_MISMATCH."""
        app, plan = self._setup_baseline_plan(db_session)

        orig_packet = plan.packet_sha256
        flipped = ("f" if orig_packet[0] != "f" else "e")
        plan.packet_sha256 = flipped + orig_packet[1:]
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "PACKET_HASH_MISMATCH"

        with pytest.raises(SimulationIntegrityError) as exc_app:
            approve_submission_plan_and_application(db_session, plan.id)
        assert exc_app.value.code == "PACKET_HASH_MISMATCH"

    def test_corrupted_hash_format_or_length_raises_invalid_hash_error(
        self, db_session: Session
    ):
        """Malformed hash length (<64 chars) raises INVALID_PLAN_INTEGRITY_HASH."""
        app, plan = self._setup_baseline_plan(db_session)

        plan.packet_sha256 = "corrupted_hash_not_64_chars"
        db_session.commit()

        with pytest.raises(SimulationIntegrityError) as exc_info:
            verify_plan_integrity(plan)
        assert exc_info.value.code == "INVALID_PLAN_INTEGRITY_HASH"

    def test_approval_api_route_returns_http_422_on_tampered_plan(
        self, sqlite_engine, tmp_path
    ):
        """Verifies HTTP API POST /api/v1/preparation/plan/{plan_id}/approve returns HTTP 422
        when a plan's frozen material has been tampered with."""
        session_factory = sessionmaker(bind=sqlite_engine, expire_on_commit=False)
        storage_root = tmp_path / "storage_adv_api"
        storage_root.mkdir(parents=True, exist_ok=True)
        settings = EvidenceSettings(storage_root=storage_root)

        with session_factory() as session:
            app, plan = self._setup_baseline_plan(session)
            plan_id = plan.id
            # Tamper the frozen resume
            plan.resume_markdown = plan.resume_markdown + " [INJECTED CLAIM]"
            session.commit()

        api_app = create_app(session_factory=session_factory, evidence_settings=settings)
        with TestClient(api_app, base_url="http://localhost") as client:
            resp = client.post(
                f"/api/v1/preparation/plan/{plan_id}/approve",
                headers={"host": "localhost", "origin": "http://localhost"},
            )
            assert resp.status_code == 422
            detail = resp.json()["detail"]
            assert "RESUME_HASH_MISMATCH" in detail
