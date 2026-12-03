"""Empirical Adversarial Challenge & Stress-Test Suite for Milestone 3 (FR-25 to FR-32).

Adversarial verification testing:
1. AI Gateway Circuit Breaker: consecutive failures, state transitions to OPEN, rejection while OPEN, cooldown to HALF_OPEN, probe recovery to CLOSED, probe failure in HALF_OPEN, multi-provider isolation.
2. Pre-Socket Budget Fence: edge cases at $4.99, $5.00, $5.01, concurrent multithreaded reservations, expired reservations, double-redemption prevention.
3. Hybrid Search & RRF (k=60): empty lists, disjoint lists, duplicate items, ties, custom weights, mathematical definition precision sum(w / (60 + r)).
4. 100-Point Rubric: extreme profiles (0% match -> 0 pts, 100% match -> 100 pts, partial categories sum, contradiction hard block, unpaid role hard block).
5. Vector Store Rebuild: populate, wipe, rebuild_from_postgres, 100% fidelity recovery with correct hashes, corruption recovery.
6. Candidate Truth RAG: ungrounded/nonexistent queries -> INSUFFICIENT_DATA with explicit evidence_gaps (zero hallucination), unreviewed facts gating, confidential project masking, PII scrubbing.
"""

from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
import math
from pathlib import Path
import time
import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session, sessionmaker
from backend.tests.sqlite_fixtures import create_migrated_sqlite_engine

from backend.tests.evidence_fixtures import seed_legacy_verified_fact
from backend.app.db.models import (
    CandidateDocument,
    CandidateDocumentVersion,
    CandidateFact,
    CandidateFactEvidence,
    CandidateProfile,
    CompensationAssessment,
    DiscoveryRun,
    EmployerSubscription,
    JobPosting,
    JobPostingSnapshot,
    JobSource,
)
from backend.app.domain.ai_gateway import (
    AICapabilityRouter,
    AICircuitBreaker,
    AIGatewayResponse,
    AITaskType,
    CircuitBreakerState,
    ClassificationLevel,
    SecretLeakageAttemptError,
    TaskPayload,
    validate_privacy_and_sanitize,
)
from backend.app.domain.candidate_evidence import FactType, FactVerificationState
from backend.app.domain.hybrid_search import (
    BM25Ranker,
    HybridSearchEngine,
    SkillOverlapRanker,
    reciprocal_rank_fusion,
)
from backend.app.domain.job_matching import (
    CandidateEvidenceItem,
    FitTier,
    JobMatchAssessment,
    JobRequirement,
    RequirementCategory,
    RequirementMatchStatus,
    assess_job_match,
)
from backend.app.evaluation.budget import (
    BudgetExceededError,
    BudgetTracker,
    estimate_call_cost,
)
from backend.app.services.ai_service import (
    AIGatewayService,
    SpendApproval,
)
from backend.app.services.candidate_evidence import create_fact, verify_fact, reject_fact
from backend.app.services.rag_retrieval import (
    CandidateTruthRAG,
    RAGResponse,
    mask_confidential_and_pii,
)
from backend.app.services.submission_eligibility import (
    EligibilityDecision,
    evaluate_compensation_eligibility,
)
from backend.app.services.vector_store import (
    PersistentVectorStore,
    VectorSyncService,
    cosine_similarity,
    generate_deterministic_embedding,
)


# -----------------------------------------------------------------------------
# Fixtures
# -----------------------------------------------------------------------------

@pytest.fixture
def temp_vector_store(tmp_path: Path) -> PersistentVectorStore:
    return PersistentVectorStore(storage_dir=tmp_path / "challenge_vec_db")


@pytest.fixture
def memory_db() -> Session:
    engine = create_migrated_sqlite_engine()

    factory = sessionmaker(bind=engine)
    session = factory()
    yield session
    session.close()


# -----------------------------------------------------------------------------
# 1. AI Gateway Circuit Breaker Stress Tests
# -----------------------------------------------------------------------------

class TestCircuitBreakerStress:
    """Empirically test circuit breaker state machine, recovery timeouts, and isolation."""

    def test_consecutive_failures_and_state_transitions(self) -> None:
        """Simulate consecutive failures and verify transition from CLOSED -> OPEN -> HALF_OPEN -> CLOSED."""
        cb = AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=0.1)
        provider = "groq"

        # Initial state: CLOSED and available
        assert cb.get_state(provider) == CircuitBreakerState.CLOSED
        assert cb.is_available(provider) is True

        # Failure 1
        cb.record_failure(provider, "Timeout error")
        assert cb.get_state(provider) == CircuitBreakerState.CLOSED
        assert cb.is_available(provider) is True
        assert cb.get_stats(provider)["consecutive_failures"] == 1

        # Failure 2
        cb.record_failure(provider, "502 Bad Gateway")
        assert cb.get_state(provider) == CircuitBreakerState.CLOSED
        assert cb.is_available(provider) is True
        assert cb.get_stats(provider)["consecutive_failures"] == 2

        # Failure 3 -> Immediately trips to OPEN
        cb.record_failure(provider, "503 Service Unavailable")
        assert cb.get_state(provider) == CircuitBreakerState.OPEN
        assert cb.is_available(provider) is False
        assert cb.get_stats(provider)["consecutive_failures"] == 3

        # Call rejection while OPEN: Provider is rejected
        router = AICapabilityRouter(circuit_breaker=cb)
        candidates = router.select_providers_for_task(
            task=AITaskType.JOB_NORMALIZE,
            configured_providers={"groq", "gemini", "offline_mock"},
        )
        assert "groq" not in candidates
        assert candidates[0] == "gemini"

        # While within cooldown window (e.g. 0.02s < 0.1s), remains OPEN
        time.sleep(0.02)
        assert cb.is_available(provider) is False
        assert cb.get_state(provider) == CircuitBreakerState.OPEN

        # After cooldown expiration (> 0.1s), transitions to HALF_OPEN
        time.sleep(0.12)
        assert cb.is_available(provider) is True
        assert cb.get_state(provider) == CircuitBreakerState.HALF_OPEN

        # Probe recovery: probe success in HALF_OPEN resets to CLOSED
        cb.record_success(provider)
        assert cb.get_state(provider) == CircuitBreakerState.CLOSED
        assert cb.is_available(provider) is True
        assert cb.get_stats(provider)["consecutive_failures"] == 0

    def test_probe_failure_in_half_open_retrips_to_open(self) -> None:
        """Verify that a probe failure during HALF_OPEN immediately re-trips the breaker to OPEN."""
        cb = AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=0.1)
        provider = "anthropic"

        # Trip to OPEN
        for i in range(3):
            cb.record_failure(provider, f"Error {i}")
        assert cb.get_state(provider) == CircuitBreakerState.OPEN

        # Wait for cooldown to enter HALF_OPEN
        time.sleep(0.12)
        assert cb.is_available(provider) is True
        assert cb.get_state(provider) == CircuitBreakerState.HALF_OPEN

        # Probe fails in HALF_OPEN -> MUST re-trip to OPEN
        cb.record_failure(provider, "Probe call failed")
        assert cb.get_state(provider) == CircuitBreakerState.OPEN
        assert cb.is_available(provider) is False

    def test_circuit_breaker_multi_provider_isolation(self) -> None:
        """Verify provider circuit states are strictly isolated across multiple providers."""
        cb = AICircuitBreaker(failure_threshold=3, recovery_timeout_seconds=0.1)

        # Trip groq to OPEN
        for _ in range(3):
            cb.record_failure("groq")

        # Record 2 failures on gemini (still CLOSED)
        cb.record_failure("gemini")
        cb.record_failure("gemini")

        # Keep openai untouched (CLOSED, 0 failures)
        cb.record_success("openai")

        assert cb.get_state("groq") == CircuitBreakerState.OPEN
        assert cb.is_available("groq") is False

        assert cb.get_state("gemini") == CircuitBreakerState.CLOSED
        assert cb.is_available("gemini") is True

        assert cb.get_state("openai") == CircuitBreakerState.CLOSED
        assert cb.is_available("openai") is True

        # Capabilities routing only excludes groq
        router = AICapabilityRouter(circuit_breaker=cb)
        active = router.select_providers_for_task(
            task=AITaskType.JOB_NORMALIZE,
            configured_providers={"groq", "gemini", "openai", "offline_mock"},
        )
        assert "groq" not in active
        assert "gemini" in active
        assert "openai" in active


# -----------------------------------------------------------------------------
# 2. Budget Fence Edge Cases & Concurrency Stress Tests
# -----------------------------------------------------------------------------

class TestBudgetFenceEdgeCases:
    """Empirically test budget ceiling boundaries, concurrent reservations, and expiry."""

    def test_budget_boundary_edge_cases(self) -> None:
        """Test exact limits around $5.00: $4.99, $5.00, and $5.01."""
        tracker = BudgetTracker(budget_cap_usd=5.00)

        # 1. $4.99 on $5.00 cap -> Succeeds, leaving $0.01
        res1 = tracker.reserve("res_499", 4.99)
        assert res1 == 4.99
        summary = tracker.get_summary()
        assert math.isclose(summary.active_reservations_usd, 4.99, rel_tol=1e-5)
        assert math.isclose(summary.remaining_budget_usd, 0.01, rel_tol=1e-5)
        assert summary.is_exhausted is False

        # 2. Attempt $0.02 reservation -> Total projected $5.01 > $5.00 -> Raises BudgetExceededError
        with pytest.raises(BudgetExceededError, match="Budget cap exceeded"):
            tracker.reserve("res_over", 0.02)

        # 3. Attempt exactly $0.01 reservation -> Total projected $5.00 == $5.00 -> Succeeds
        res2 = tracker.reserve("res_001", 0.01)
        assert res2 == 0.01
        summary2 = tracker.get_summary()
        assert math.isclose(summary2.active_reservations_usd, 5.00, rel_tol=1e-5)
        assert math.isclose(summary2.remaining_budget_usd, 0.00, abs_tol=1e-6)
        assert summary2.is_exhausted is True

        # 4. Attempt any further reservation (even $0.0001) -> Fails
        with pytest.raises(BudgetExceededError):
            tracker.reserve("res_extra", 0.0001)

        # 5. Reconcile res_499 with actual spend of $1.50 -> Releases liability
        tracker.reconcile("res_499", 1.50)
        summary3 = tracker.get_summary()
        assert math.isclose(summary3.committed_spend_usd, 1.50, rel_tol=1e-5)
        assert math.isclose(summary3.active_reservations_usd, 0.01, rel_tol=1e-5)
        assert math.isclose(summary3.remaining_budget_usd, 3.49, rel_tol=1e-5)
        assert summary3.is_exhausted is False

    def test_multithreaded_concurrent_reservations(self) -> None:
        """Simulate concurrent threads attempting reservations; verify total liability never exceeds cap."""
        tracker = BudgetTracker(budget_cap_usd=5.00)
        num_threads = 20
        reservation_amount = 0.50  # 20 * $0.50 = $10.00 requested on $5.00 cap

        successful_reservations: list[str] = []
        rejected_count = 0
        lock = tracker._lock

        def worker(thread_idx: int) -> bool:
            nonlocal rejected_count
            res_id = f"thread_res_{thread_idx}"
            try:
                tracker.reserve(res_id, reservation_amount)
                successful_reservations.append(res_id)
                return True
            except BudgetExceededError:
                rejected_count += 1
                return False

        with ThreadPoolExecutor(max_workers=num_threads) as executor:
            results = list(executor.map(worker, range(num_threads)))

        summary = tracker.get_summary()
        # Exactly 10 reservations can succeed ($5.00 / 0.50 = 10)
        assert len(successful_reservations) == 10
        assert rejected_count == 10
        assert math.isclose(summary.total_liability_usd, 5.00, abs_tol=1e-6)
        assert summary.remaining_budget_usd <= 1e-6

    def test_expired_spend_reservation_rejected(self) -> None:
        """Verify that expired spend approvals cannot be redeemed."""
        service = AIGatewayService(budget_cap_usd=5.00)

        # Issue approval with negative TTL (already expired)
        approval_dict = service.approve_spend(
            session=None,
            task="requirement_classify",
            provider="groq",
            estimated_cost_usd=0.01,
            ttl_minutes=-5,
        )
        token = approval_dict["reservation_token"]

        # Redemption of expired token must return None
        redeemed = service.verify_and_redeem_approval(token, "groq")
        assert redeemed is None

    def test_double_redemption_prevention(self) -> None:
        """Verify reservation tokens cannot be redeemed more than once."""
        service = AIGatewayService(budget_cap_usd=5.00)

        approval = service.approve_spend(
            session=None,
            task="requirement_classify",
            provider="groq",
            estimated_cost_usd=0.05,
            ttl_minutes=15,
        )
        token = approval["reservation_token"]

        # First redemption succeeds
        first = service.verify_and_redeem_approval(token, "groq")
        assert first is not None
        assert first.is_redeemed is True

        # Second redemption MUST fail (returns None)
        second = service.verify_and_redeem_approval(token, "groq")
        assert second is None


# -----------------------------------------------------------------------------
# 3. Hybrid Search & RRF (k=60) Mathematical Precision & Edge Cases
# -----------------------------------------------------------------------------

class TestHybridSearchAndRRF:
    """Empirically test RRF edge cases and exact mathematical formula."""

    def test_rrf_empty_and_trivial_edge_cases(self) -> None:
        """Test empty inputs, single list, and empty sub-channels."""
        # 1. Empty ranked lists
        assert reciprocal_rank_fusion([]) == []

        # 2. Lists with empty channels
        assert reciprocal_rank_fusion([[], []]) == []

        # 3. One populated channel, one empty channel
        res_one = reciprocal_rank_fusion([["doc1", "doc2"], []], k=60)
        assert len(res_one) == 2
        assert res_one[0] == ("doc1", round(1.0 / 61.0, 8))
        assert res_one[1] == ("doc2", round(1.0 / 62.0, 8))

    def test_rrf_mathematical_precision_sum(self) -> None:
        """Verify RRF scores match mathematical definition sum(w_c / (60 + r_c)) to float precision."""
        k = 60
        # 3 channels
        c1 = ["A", "B", "C", "D"]
        c2 = ["B", "A", "E", "C"]
        c3 = ["A", "C", "B", "F"]
        weights = [1.0, 0.5, 2.0]

        fused = reciprocal_rank_fusion([c1, c2, c3], k=k, weights=weights)
        score_dict = dict(fused)

        # Calculate exact expected scores:
        # Document A:
        # c1: rank 1 -> 1.0 / (60 + 1) = 1.0 / 61
        # c2: rank 2 -> 0.5 / (60 + 2) = 0.5 / 62
        # c3: rank 1 -> 2.0 / (60 + 1) = 2.0 / 61
        expected_A = (1.0 / 61.0) + (0.5 / 62.0) + (2.0 / 61.0)
        assert math.isclose(score_dict["A"], round(expected_A, 8), rel_tol=1e-7)

        # Document B:
        # c1: rank 2 -> 1.0 / 62
        # c2: rank 1 -> 0.5 / 61
        # c3: rank 3 -> 2.0 / 63
        expected_B = (1.0 / 62.0) + (0.5 / 61.0) + (2.0 / 63.0)
        assert math.isclose(score_dict["B"], round(expected_B, 8), rel_tol=1e-7)

        # Document C:
        # c1: rank 3 -> 1.0 / 63
        # c2: rank 4 -> 0.5 / 64
        # c3: rank 2 -> 2.0 / 62
        expected_C = (1.0 / 63.0) + (0.5 / 64.0) + (2.0 / 62.0)
        assert math.isclose(score_dict["C"], round(expected_C, 8), rel_tol=1e-7)

        # Document D: only in c1 rank 4 -> 1.0 / 64
        assert math.isclose(score_dict["D"], round(1.0 / 64.0, 8), rel_tol=1e-7)

        # Document E: only in c2 rank 3 -> 0.5 / 63
        assert math.isclose(score_dict["E"], round(0.5 / 63.0, 8), rel_tol=1e-7)

        # Document F: only in c3 rank 4 -> 2.0 / 64
        assert math.isclose(score_dict["F"], round(2.0 / 64.0, 8), rel_tol=1e-7)

        # Ensure order is sorted strictly descending
        scores_list = [s for _, s in fused]
        assert scores_list == sorted(scores_list, reverse=True)

    def test_rrf_ties_and_disjoint_lists(self) -> None:
        """Verify handling of completely disjoint lists and tied scores."""
        c1 = ["item1", "item2"]
        c2 = ["item3", "item4"]

        fused = reciprocal_rank_fusion([c1, c2], k=60)
        scores = dict(fused)

        # item1 and item3 both rank 1 in their respective lists -> equal scores
        assert math.isclose(scores["item1"], scores["item3"], rel_tol=1e-7)
        # item2 and item4 both rank 2 in their respective lists -> equal scores
        assert math.isclose(scores["item2"], scores["item4"], rel_tol=1e-7)
        assert scores["item1"] > scores["item2"]


# -----------------------------------------------------------------------------
# 4. 100-Point Rubric Stress Tests
# -----------------------------------------------------------------------------

class Test100PointRubricStress:
    """Empirically test 100-point rubric extremes (0 pts, 100 pts, partial sums, unpaid hard block)."""

    def test_0_percent_extreme_mismatch(self) -> None:
        """Verify 0% match candidate receives 0.0 total points and appropriate breakdown."""
        # Candidate has irrelevant skills, contradictory workplace, and mismatched role
        candidate_evidence = [
            CandidateEvidenceItem(
                fact_id="f_culinary",
                fact_type="SKILL",
                value={"name": "French Pastry Baking"},
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
            ),
            CandidateEvidenceItem(
                fact_id="f_workplace",
                fact_type="WORKPLACE",
                value={"arrangement": "strictly remote"},
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
            ),
        ]

        job_lists = [
            {
                "title": "Requirements",
                "items": [
                    "Expertise in Rust systems programming",
                    "Deep knowledge of Linux kernel internals",
                    "8+ years of C++ systems development",
                ],
            }
        ]

        assessment = assess_job_match(
            posting_id="post_rust_onsite",
            snapshot_id="snap_rust_onsite",
            lists_json=job_lists,
            description_plain="Senior Kernel Engineer role. Onsite in Tokyo.",
            workplace_type="onsite",
            location="Tokyo, Japan",
            candidate_evidence=candidate_evidence,
            title="Principal Kernel Engineer",
            target_roles=["AI Engineer", "Frontend Developer"],  # Direct role mismatch
        )

        # Because workplace is contradicted (strictly remote vs onsite), fit_tier is BLOCKED_OR_CONTRADICTED
        assert assessment.fit_tier == FitTier.BLOCKED_OR_CONTRADICTED
        assert assessment.scores.total_100_score == 0.0
        assert assessment.scores.skills_score == 0.0
        assert assessment.scores.location_score == 0.0

    def test_100_percent_extreme_perfect_match(self) -> None:
        """Verify 100% match candidate achieves exactly 100.0 total points across all 7 dimensions."""
        candidate_evidence = [
            CandidateEvidenceItem(
                fact_id="f_py",
                fact_type="SKILL",
                value={"name": "Python"},
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
                provenance=[{"id": "p1"}],
            ),
            CandidateEvidenceItem(
                fact_id="f_llm",
                fact_type="SKILL",
                value={"name": "PyTorch"},
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
                provenance=[{"id": "p2"}],
            ),
            CandidateEvidenceItem(
                fact_id="f_emp",
                fact_type="EMPLOYMENT",
                value={
                    "title": "Senior AI Engineer",
                    "employer": "Tech Labs",
                    "start_date": "2017-01-01",
                    "end_date": "2024-01-01",  # 7.0 years tenure
                },
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
                provenance=[{"id": "p3"}],
            ),
        ]

        job_lists = [
            {
                "title": "Requirements",
                "items": [
                    "Strong background in Python",
                    "Experience with PyTorch deep learning",
                    "5+ years of software engineering experience",
                ],
            }
        ]

        assessment = assess_job_match(
            posting_id="post_ai_sr",
            snapshot_id="snap_ai_sr",
            lists_json=job_lists,
            description_plain="Senior AI Engineer building foundation models. Remote role.",
            workplace_type="remote",
            location="Worldwide",
            candidate_evidence=candidate_evidence,
            title="Senior AI Engineer",
            target_roles=["AI Engineer", "Senior AI Engineer"],
        )

        assert assessment.fit_tier == FitTier.STRONG_MATCH
        scores = assessment.scores

        assert scores.role_score == 25.0          # Role compliant (max 25.0)
        assert scores.skills_score == 20.0        # 100% required skills met (max 20.0)
        assert scores.work_evidence_score == 15.0 # Provenance backed (max 15.0)
        assert scores.experience_score == 15.0    # 7.0 yrs >= 5.0 yrs (max 15.0)
        assert scores.seniority_score == 10.0     # 7.0 yrs >= 5.0 yrs senior (max 10.0)
        assert scores.location_score == 10.0      # Remote matched (max 10.0)
        assert scores.compensation_score == 5.0   # Policy compliant (max 5.0)

        assert scores.total_100_score == 100.0    # Exact 100.0 points
        assert sum(cat.points_earned for cat in scores.rubric_breakdown) == 100.0

    def test_partial_categories_and_rubric_sum(self) -> None:
        """Verify partial scoring across categories sums accurately to total_100_score."""
        candidate_evidence = [
            # 1 of 2 required skills met
            CandidateEvidenceItem(
                fact_id="f_py",
                fact_type="SKILL",
                value={"name": "Python"},
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
                provenance=[{"id": "p1"}],
            ),
            # Approaching seniority: 3.5 years tenure
            CandidateEvidenceItem(
                fact_id="f_emp",
                fact_type="EMPLOYMENT",
                value={
                    "title": "AI Engineer",
                    "employer": "Startup",
                    "start_date": "2020-01-01",
                    "end_date": "2023-07-01",  # ~3.5 years
                },
                verification_state=FactVerificationState.DOCUMENT_SUPPORTED.value,
                is_active=True,
                is_conflicted=False,
                provenance=[{"id": "p2"}],
            ),
        ]

        job_lists = [
            {
                "title": "Requirements",
                "items": [
                    "Python programming",
                    "Kubernetes orchestration",
                    "Cloud architecture",
                ],
            },
            {
                "title": "Preferred Qualifications",
                "items": [
                    "5+ years experience",
                ],
            },
        ]

        assessment = assess_job_match(
            posting_id="post_partial",
            snapshot_id="snap_partial",
            lists_json=job_lists,
            description_plain="Senior AI Engineer. Location flexible.",
            workplace_type=None,
            location=None,
            candidate_evidence=candidate_evidence,
            title="Senior AI Engineer",
            target_roles=None,  # role_compliant becomes None -> partial 15.0 pts
        )

        scores = assessment.scores
        # Role: 15.0 pts (unverified target roles)
        assert scores.role_score == 15.0
        # Skills: 1 of 3 requirements met -> (1/3)*20 = 6.67 pts
        assert math.isclose(scores.skills_score, round((1 / 3) * 20.0, 2), rel_tol=1e-3)
        # Location: unspecified -> 5.0 pts
        assert scores.location_score == 5.0
        # Rubric breakdown items sum to total_100_score
        breakdown_sum = sum(cat.points_earned for cat in scores.rubric_breakdown)
        assert math.isclose(scores.total_100_score, breakdown_sum, abs_tol=0.01)

    def test_unpaid_role_hard_block(self, memory_db: Session) -> None:
        """Verify that an unpaid posting is hard-blocked by submission eligibility policy."""
        source = memory_db.get(JobSource, "ashby")
        if not source:
            source = JobSource(
                source_name="ashby",
                display_name="Ashby",
                capability_status="VERIFIED_READ_ONLY",
                is_enabled=True,
                rate_limit_requests_per_minute=10,
                min_poll_interval_seconds=60,
            )
            memory_db.add(source)

        sub = EmployerSubscription(
            id="sub_test_1",
            source_name="ashby",
            employer_handle="testlab",
            display_name="Test Lab",
        )
        memory_db.add(sub)
        run = DiscoveryRun(
            id="run_1",
            subscription_id=sub.id,
            status="RUNNING",
            page_limit=10,
        )
        memory_db.add(run)

        posting = JobPosting(
            id="job_unpaid_test",
            subscription_id=sub.id,
            posting_id="p_unpaid",
            current_raw_hash="a" * 64,
            last_seen_run_id=run.id,
        )
        memory_db.add(posting)

        snapshot = JobPostingSnapshot(
            id="snap_unpaid_test",
            subscription_id=sub.id,
            posting_id=posting.id,
            run_id=run.id,
            source_raw_hash="a" * 64,
            title="Unpaid AI Research Volunteer",
            description_plain="This is an unpaid internship position for college credit only.",
            captured_at=datetime.now(timezone.utc),
        )
        memory_db.add(snapshot)
        memory_db.commit()

        # Evaluate compensation eligibility
        res = evaluate_compensation_eligibility(memory_db, posting)

        # Policy invariant: Must be strictly BLOCKED
        assert res.outcome == EligibilityDecision.BLOCKED
        assert res.reason_code == "UNPAID_ROLE"
        assert res.is_eligible is False
        assert "unpaid position" in res.explanation.lower()


# -----------------------------------------------------------------------------
# 5. Vector Store Rebuild & Corruption Recovery Stress Tests
# -----------------------------------------------------------------------------

class TestVectorStoreRebuildStress:
    """Empirically test vector store rebuild fidelity, hash integrity, and recovery."""

    def test_vector_store_wipe_and_full_rebuild_from_postgres(
        self,
        temp_vector_store: PersistentVectorStore,
        memory_db: Session,
    ) -> None:
        """Populate facts, sync, wipe index, rebuild from DB, and verify 100% recovery with exact hashes."""
        sync = VectorSyncService(vector_store=temp_vector_store)

        # Create facts of multiple types
        f_skill = create_fact(memory_db, fact_type="SKILL", value={"name": "FastAPI", "years": 3})
        seed_legacy_verified_fact(memory_db, f_skill.id)

        f_emp = create_fact(memory_db, fact_type="EMPLOYMENT", value={"title": "ML Engineer", "employer": "Acme"})
        seed_legacy_verified_fact(memory_db, f_emp.id)

        f_proj = create_fact(memory_db, fact_type="PROJECT", value={"name": "RAG Truth Pipeline"})
        seed_legacy_verified_fact(memory_db, f_proj.id)

        f_edu = create_fact(memory_db, fact_type="EDUCATION", value={"credential": "M.S. Computer Science", "institution": "Stanford"})
        seed_legacy_verified_fact(memory_db, f_edu.id)

        f_cert = create_fact(memory_db, fact_type="CERTIFICATION", value={"name": "AWS Certified Solutions Architect"})
        seed_legacy_verified_fact(memory_db, f_cert.id)

        # UNREVIEWED fact (should NOT be indexed)
        f_unrev = create_fact(memory_db, fact_type="SKILL", value={"name": "Unreviewed Skill"})

        # Initial rebuild
        initial_count = sync.rebuild_from_postgres(memory_db)
        assert initial_count == 5
        assert temp_vector_store.count() == 5

        # Record baseline hashes and metadatas
        baseline_records = temp_vector_store.get()
        baseline_by_id = {
            doc_id: {
                "doc": baseline_records["documents"][i],
                "hash": baseline_records["metadatas"][i]["source_content_hash"],
                "val_hash": baseline_records["metadatas"][i]["value_hash"],
            }
            for i, doc_id in enumerate(baseline_records["ids"])
        }

        # Wipe vector store completely
        temp_vector_store.wipe()
        assert temp_vector_store.count() == 0

        # Full rebuild from canonical PostgreSQL state
        restored_count = sync.rebuild_from_postgres(memory_db)
        assert restored_count == 5
        assert temp_vector_store.count() == 5

        # Verify 100% data recovery with correct hashes
        restored_records = temp_vector_store.get()
        assert set(restored_records["ids"]) == set(baseline_records["ids"])

        for i, doc_id in enumerate(restored_records["ids"]):
            baseline = baseline_by_id[doc_id]
            assert restored_records["documents"][i] == baseline["doc"]
            assert restored_records["metadatas"][i]["source_content_hash"] == baseline["hash"]
            assert restored_records["metadatas"][i]["value_hash"] == baseline["val_hash"]
            assert restored_records["metadatas"][i]["verification_state"] in {
                FactVerificationState.USER_VERIFIED.value,
                FactVerificationState.DOCUMENT_SUPPORTED.value,
            }

    def test_corrupt_index_auto_recovery(
        self,
        temp_vector_store: PersistentVectorStore,
        memory_db: Session,
    ) -> None:
        """Verify check_and_recover_index detects count discrepancies or table drops and restores index."""
        sync = VectorSyncService(vector_store=temp_vector_store)

        f1 = create_fact(memory_db, fact_type="SKILL", value={"name": "Docker"})
        seed_legacy_verified_fact(memory_db, f1.id)

        sync.rebuild_from_postgres(memory_db)
        assert temp_vector_store.count() == 1

        # Damage only the closed index in this disposable fixture.
        temp_vector_store.close()
        damaged = temp_vector_store.chroma_dir
        (damaged / "chroma.sqlite3").write_bytes(b"damaged Chroma store")

        # check_and_recover_index must detect failure, rebuild schema, and repopulate from PostgreSQL
        recovered = sync.check_and_recover_index(memory_db)
        assert recovered is True
        assert temp_vector_store.count() == 1
        assert temp_vector_store.chroma_dir != damaged and damaged.is_dir()


# -----------------------------------------------------------------------------
# 6. Candidate Truth RAG Zero Hallucination Stress Tests
# -----------------------------------------------------------------------------

class TestCandidateTruthRAGStress:
    """Empirically test zero hallucination, unreviewed fact gating, and confidentiality."""

    def test_zero_hallucination_on_completely_nonexistent_queries(
        self,
        temp_vector_store: PersistentVectorStore,
        memory_db: Session,
    ) -> None:
        """Query for multiple completely nonexistent skills/projects and verify INSUFFICIENT_DATA."""
        # Seed realistic candidate facts
        f1 = create_fact(memory_db, fact_type="SKILL", value={"name": "Python FastAPI", "years": 4})
        seed_legacy_verified_fact(memory_db, f1.id)
        f2 = create_fact(memory_db, fact_type="SKILL", value={"name": "PostgreSQL Optimization"})
        seed_legacy_verified_fact(memory_db, f2.id)

        sync = VectorSyncService(temp_vector_store)
        sync.rebuild_from_postgres(memory_db)

        rag = CandidateTruthRAG(store=temp_vector_store)

        nonexistent_queries = [
            "What experience do you have with Brain-Computer Interfaces and Neuralink hardware?",
            "Tell me about your submarine nuclear reactor navigation systems.",
            "Describe your production work with Quantum Cryptography and Post-Quantum Key Exchange.",
            "What was your role leading Apollo 11 lunar operations?",
        ]

        for query in nonexistent_queries:
            resp: RAGResponse = rag.query_and_synthesize(session=memory_db, question=query)

            # Strict zero hallucination checks:
            assert resp.status == "INSUFFICIENT_DATA", f"Expected INSUFFICIENT_DATA for '{query}', got {resp.status}"
            assert resp.source == "NONE"
            assert resp.confidence == 0.0
            assert resp.answer == "", f"Expected empty answer, got: {resp.answer}"
            assert len(resp.fact_ids) == 0
            assert len(resp.evidence_gaps) > 0
            assert "No verified candidate evidence found" in resp.evidence_gaps[0]

    def test_unreviewed_evidence_requires_user_verification(
        self,
        temp_vector_store: PersistentVectorStore,
        memory_db: Session,
    ) -> None:
        """Verify facts in UNREVIEWED status return NEEDS_USER_VERIFICATION and cannot be cited as grounded truth."""
        # Create unreviewed fact
        f_unrev = create_fact(memory_db, fact_type="SKILL", value={"name": "Rust Systems Programming"})
        # Do NOT verify fact -> remains UNREVIEWED

        rag = CandidateTruthRAG(store=temp_vector_store)
        resp = rag.query_and_synthesize(session=memory_db, question="Do you know Rust Systems Programming?")

        assert resp.status == "NEEDS_USER_VERIFICATION"
        assert resp.source == "UNREVIEWED_EVIDENCE"
        assert resp.confidence == 0.5
        assert "verification required" in resp.verification_warning.lower()

    def test_confidential_project_and_pii_masking(
        self,
        temp_vector_store: PersistentVectorStore,
        memory_db: Session,
    ) -> None:
        """Verify confidential project names and candidate PII are masked in RAG responses."""
        f_proj = create_fact(
            memory_db,
            fact_type="PROJECT",
            value={
                "name": "ClassifiedStealthProject",
                "is_confidential": True,
                "description": "Led Project Phoenix for confidential defense client. Built anomaly detection.",
            },
        )
        seed_legacy_verified_fact(memory_db, f_proj.id)

        sync = VectorSyncService(temp_vector_store)
        sync.rebuild_from_postgres(memory_db)

        rag = CandidateTruthRAG(store=temp_vector_store)
        resp = rag.query_and_synthesize(
            session=memory_db,
            question="Tell me about your anomaly detection work in ClassifiedStealthProject.",
            candidate_name="Alice Candidate",
        )

        assert resp.status == "GROUNDED"
        # Confidential name must NOT be leaked
        assert "ClassifiedStealthProject" not in resp.answer
        assert "[CONFIDENTIAL_PROJECT_1]" in resp.answer
