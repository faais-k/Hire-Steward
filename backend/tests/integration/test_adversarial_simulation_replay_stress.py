"""Adversarial stress harness for simulation replay invalidation and anti-stale-success guarantees.

Authored by m3_challenger_1 (Empirical Challenger).
Stress-tests:
1. Probe 1: Posting lifecycle inactive (CLOSED_CONFIRMED, STALE, REMOVED, UNKNOWN).
   Database CheckConstraint restricts lifecycle_status to ('ACTIVE', 'REMOVED', 'STALE', 'UNKNOWN', 'CLOSED_CONFIRMED').
   All 4 inactive states are rigorously tested against HTTP route and service.
2. Probe 2: Posting content raw hash drift.
3. Probe 3: Answer consent revocation (Answer Bank is_revoked, reuse_consent=False, multiple answers).
4. Probe 4: Candidate fact rejection (REJECTED, CONFLICTED, deleted/missing fact, mixed facts).
5. Probe 5: Unchanged conditions (idempotent replay preserves initial receipt).
6. Probe 6: Service-level raise_on_policy_failure=True raises SimulationPolicyError and invalidates approval.
"""

from __future__ import annotations

import uuid
import pytest
from sqlalchemy import delete, select

from backend.app.db.models import (
    AnswerBankItem,
    CandidateFact,
    CandidateFactEvidence,
    JobPosting,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.app.services.simulation_service import (
    SimulationPolicyError,
    execute_simulation,
)
from backend.tests.evidence_fixtures import attach_text_source
from backend.tests.integration.test_data_preservation_operational_acceptance import (
    IsolatedInstance,
    local_headers,
)
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation


def _setup_approved_env(
    instance: IsolatedInstance,
    *,
    facts: list[tuple[str, str, str]] | None = None,  # list of (fact_id, fact_type, state)
    answers: list[tuple[str, str, bool, bool, list[str]]] | None = None,  # (id, text, reuse_consent, is_revoked, fact_ids)
) -> tuple[str, str, str]:
    """Helper to create an eligible, verified posting, application, and approved plan with optional facts/answers."""
    client = instance.client

    res_intake = client.post(
        "/api/v1/jobs/intake",
        json={
            "title": f"Staff Reliability Engineer {uuid.uuid4().hex[:6]}",
            "company": "Adversarial Stress Corp",
            "location": "Remote",
            "url": f"https://jobs.example.com/roles/{uuid.uuid4().hex}",
            "description": "High-availability, fault-tolerant infrastructure and adversarial safety engineering.",
        },
        headers=local_headers(),
    )
    assert res_intake.status_code == 201
    posting_id = res_intake.json()["id"]

    with instance.factory.begin() as session:
        seed_trusted_compensation(session, posting_id)

    res_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": posting_id, "notes": "Target reliability role"},
        headers=local_headers(),
    )
    assert res_track.status_code == 201
    app_id = res_track.json()["id"]

    with instance.factory() as session:
        app = session.get(TrackedApplication, app_id)
        assert app is not None
        app.reviewed_resume_markdown = "# Resume\n\nStaff Reliability Engineer with deep systems knowledge."
        app.reviewed_cover_letter_markdown = "# Cover Letter\n\nExcited to ensure zero regressions."
        session.commit()

    # Seed facts if provided
    if facts:
        with instance.factory() as session:
            for fid, ftype, fstate in facts:
                detail = f"verified_{fid}"
                session.add(
                    CandidateFact(
                        id=fid,
                        fact_type=ftype,
                        value_json={"detail": detail},
                        value_hash=f"hash_{fid}",
                        verification_state=fstate,
                    )
                )
                session.flush()
                attach_text_source(session, instance.app.state.evidence_storage, fid, detail)
            session.commit()

    # Seed answers if provided
    if answers:
        with instance.factory() as session:
            for aid, atext, consent, revoked, fids in answers:
                session.add(
                    AnswerBankItem(
                        id=aid,
                        question="Adversarial Probe Question",
                        answer=atext,
                        category="technical",
                        reuse_consent=consent,
                        is_revoked=revoked,
                        fact_ids=fids,
                    )
                )
            session.commit()

    res_plan = client.post(
        f"/api/v1/applications/{app_id}/submission-plan",
        headers=local_headers(),
    )
    assert res_plan.status_code == 200
    plan_id = res_plan.json()["plan_id"]

    reviewed = review_frozen_test_packet(client, res_plan.json(), headers=local_headers())
    assert reviewed.status_code == 200, reviewed.text
    res_appr = client.post(
        f"/api/v1/applications/{app_id}/plans/{plan_id}/approve",
        headers=local_headers(),
    )
    assert res_appr.status_code == 200, res_appr.text

    return posting_id, app_id, plan_id


# ===========================================================================
# Probe 1: Posting Lifecycle Inactive (CLOSED_CONFIRMED, STALE, REMOVED, UNKNOWN)
# ===========================================================================

@pytest.mark.parametrize(
    "inactive_status",
    ["CLOSED_CONFIRMED", "STALE", "REMOVED", "UNKNOWN"],
)
def test_probe_1_posting_lifecycle_inactive_fails_closed(inactive_status: str) -> None:
    """Probe 1: Verify any inactive lifecycle status fails closed, invalidates approval, and leaks no receipt."""
    instance = IsolatedInstance(f"probe1_lifecycle_{inactive_status.lower()[:10]}")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_env(instance)
        idemp_key = f"key-lifecycle-{inactive_status}"

        # 1. First run succeeds
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        assert d1["outcome"] == "SUCCESS"
        assert d1["receipt_id"] is not None
        initial_receipt = d1["receipt_id"]

        # 2. Mutate lifecycle_status to inactive
        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where((JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id))
            )
            assert posting is not None
            posting.lifecycle_status = inactive_status
            session.commit()

        # 3. Re-execute simulation with same idempotency key
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        # Fail closed assertions
        assert d2["success"] is False
        assert d2["outcome"] == "FAILED"
        assert d2["status"] == "SIMULATED_FAILURE"
        assert d2["error_code"] == "JOB_POSTING_NOT_ACTIVE"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        # State invalidation assertions
        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            assert app.approved_submission_plan_id is None

        # 4. Third attempt with same key must still return failure, never leaking success receipt
        res3 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res3.status_code == 200
        d3 = res3.json()
        assert d3["success"] is False
        assert d3.get("receipt_id") is None or d3["receipt_id"] != initial_receipt

    finally:
        instance.cleanup()


# ===========================================================================
# Probe 2: Posting Content Raw Hash Drift
# ===========================================================================

def test_probe_2_posting_raw_hash_drift_fails_closed() -> None:
    """Probe 2: Verify raw hash drift triggers JOB_POSTING_CONTENT_DRIFT, invalidates approval, and leaks no receipt."""
    instance = IsolatedInstance("probe2_hash_drift")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_env(instance)
        idemp_key = "key-raw-hash-drift"

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        initial_receipt = d1["receipt_id"]

        # Mutate current_raw_hash on posting
        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where((JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id))
            )
            assert posting is not None
            posting.current_raw_hash = "0" * 64
            session.commit()

        # Re-execute with same idempotency key
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        assert d2["success"] is False
        assert d2["outcome"] == "FAILED"
        assert d2["status"] == "SIMULATED_FAILURE"
        assert d2["error_code"] == "JOB_POSTING_CONTENT_DRIFT"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            assert app.approved_submission_plan_id is None

        # Third attempt
        res3 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res3.status_code == 200
        d3 = res3.json()
        assert d3["success"] is False
        assert d3.get("receipt_id") is None or d3["receipt_id"] != initial_receipt

    finally:
        instance.cleanup()


# ===========================================================================
# Probe 3: Answer Consent Revocation (Bank Revocation, Multiple Answers)
# ===========================================================================

def test_probe_3a_answer_consent_revoked_in_answer_bank() -> None:
    """Probe 3a: Answer Bank item marked reuse_consent=False and is_revoked=True triggers ANSWER_CONSENT_REVOKED."""
    instance = IsolatedInstance("probe3a_consent_revoked")
    try:
        client = instance.client
        ans_id = str(uuid.uuid4())
        posting_id, app_id, plan_id = _setup_approved_env(
            instance,
            answers=[(ans_id, "Answer with consent", True, False, [])],
        )
        idemp_key = "key-consent-bank"

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        initial_receipt = d1["receipt_id"]

        # Revoke consent in AnswerBankItem
        with instance.factory() as session:
            item = session.get(AnswerBankItem, ans_id)
            assert item is not None
            item.reuse_consent = False
            item.is_revoked = True
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        assert d2["success"] is False
        assert d2["error_code"] == "ANSWER_CONSENT_REVOKED"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            assert app.approved_submission_plan_id is None

    finally:
        instance.cleanup()


def test_probe_3b_multiple_answers_with_one_revoked_fails_closed() -> None:
    """Probe 3b: If a plan references 2 answers and only 1 is revoked, simulation fails closed."""
    instance = IsolatedInstance("probe3b_multi_answers")
    try:
        client = instance.client
        ans1_id = str(uuid.uuid4())
        ans2_id = str(uuid.uuid4())
        posting_id, app_id, plan_id = _setup_approved_env(
            instance,
            answers=[
                (ans1_id, "Answer 1 remains consented", True, False, []),
                (ans2_id, "Answer 2 will be revoked", True, False, []),
            ],
        )
        idemp_key = "key-multi-answers"

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        initial_receipt = d1["receipt_id"]

        # Revoke only answer 2
        with instance.factory() as session:
            item2 = session.get(AnswerBankItem, ans2_id)
            assert item2 is not None
            item2.is_revoked = True
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        assert d2["success"] is False
        assert d2["error_code"] == "ANSWER_CONSENT_REVOKED"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


# ===========================================================================
# Probe 4: Candidate Fact Integrity (REJECTED, CONFLICTED, DELETED)
# ===========================================================================

@pytest.mark.parametrize("invalid_state", ["REJECTED", "CONFLICTED"])
def test_probe_4a_fact_invalid_state_fails_closed(invalid_state: str) -> None:
    """Probe 4a: Candidate fact transitioning to REJECTED or CONFLICTED fails closed with FACT_VERIFICATION_INVALID."""
    instance = IsolatedInstance(f"probe4a_fact_{invalid_state.lower()}")
    try:
        client = instance.client
        fid = str(uuid.uuid4())
        aid = str(uuid.uuid4())
        posting_id, app_id, plan_id = _setup_approved_env(
            instance,
            facts=[(fid, "CERTIFICATION", "USER_VERIFIED")],
            answers=[(aid, "Answer referencing certified skill", True, False, [fid])],
        )
        idemp_key = f"key-fact-{invalid_state}"

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        initial_receipt = d1["receipt_id"]

        # Mutate fact verification_state
        with instance.factory() as session:
            fact = session.get(CandidateFact, fid)
            assert fact is not None
            fact.verification_state = invalid_state
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        assert d2["success"] is False
        assert d2["error_code"] == "FACT_VERIFICATION_INVALID"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            assert app.approved_submission_plan_id is None

    finally:
        instance.cleanup()


def test_probe_4b_fact_deleted_from_database_fails_closed() -> None:
    """Probe 4b: If a referenced CandidateFact is deleted from database, replay fails closed with FACT_VERIFICATION_INVALID."""
    instance = IsolatedInstance("probe4b_fact_deleted")
    try:
        client = instance.client
        fid = str(uuid.uuid4())
        aid = str(uuid.uuid4())
        posting_id, app_id, plan_id = _setup_approved_env(
            instance,
            facts=[(fid, "SKILL", "USER_VERIFIED")],
            answers=[(aid, "Answer referencing skill", True, False, [fid])],
        )
        idemp_key = "key-fact-deleted"

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        initial_receipt = d1["receipt_id"]

        # Delete fact from database
        with instance.factory() as session:
            fact = session.get(CandidateFact, fid)
            assert fact is not None
            session.execute(delete(CandidateFactEvidence).where(CandidateFactEvidence.fact_id == fid))
            session.delete(fact)
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()

        assert d2["success"] is False
        assert d2["error_code"] == "FACT_VERIFICATION_INVALID"
        assert d2.get("receipt_id") is None or d2["receipt_id"] != initial_receipt
        assert d2["is_idempotent_replay"] is False

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


# ===========================================================================
# Probe 5: Unchanged Conditions (Legitimate Replay Preserves Receipt)
# ===========================================================================

def test_probe_5_legitimate_replay_preserves_success_and_receipt() -> None:
    """Probe 5: Unchanged conditions preserve exact receipt and attempt details over multiple replays."""
    instance = IsolatedInstance("probe5_legit_replay")
    try:
        client = instance.client
        _, app_id, plan_id = _setup_approved_env(instance)
        idemp_key = "key-legitimate-replay"

        # Call 1
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res1.status_code == 200
        d1 = res1.json()
        assert d1["success"] is True
        assert d1["is_idempotent_replay"] is False
        initial_receipt = d1["receipt_id"]
        initial_attempt = d1["attempt_id"]

        # Call 2
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res2.status_code == 200
        d2 = res2.json()
        assert d2["success"] is True
        assert d2["is_idempotent_replay"] is True
        assert d2["receipt_id"] == initial_receipt
        assert d2["attempt_id"] == initial_attempt

        # Call 3
        res3 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={"mode": "SUCCESS", "plan_id": plan_id, "idempotency_key": idemp_key},
            headers=local_headers(),
        )
        assert res3.status_code == 200
        d3 = res3.json()
        assert d3["success"] is True
        assert d3["is_idempotent_replay"] is True
        assert d3["receipt_id"] == initial_receipt
        assert d3["attempt_id"] == initial_attempt

    finally:
        instance.cleanup()


# ===========================================================================
# Probe 6: Service-level raise_on_policy_failure=True
# ===========================================================================

def test_probe_6_service_level_raise_on_policy_failure_raises_and_invalidates() -> None:
    """Probe 6: Direct service invocation with raise_on_policy_failure=True raises SimulationPolicyError and invalidates."""
    instance = IsolatedInstance("probe6_service_raise")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_env(instance)
        idemp_key = "key-service-raise"

        # 1. Initial success via service
        with instance.factory() as session:
            res1 = execute_simulation(
                session,
                plan_id=plan_id,
                application_id=app_id,
                posting_id=posting_id,
                mode="SUCCESS",
                idempotency_key=idemp_key,
                raise_on_policy_failure=True,
            )
            assert res1.success is True
            initial_receipt = res1.receipt

        # 2. Invalidate posting lifecycle
        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where((JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id))
            )
            assert posting is not None
            posting.lifecycle_status = "CLOSED_CONFIRMED"
            session.commit()

        # 3. Service call with raise_on_policy_failure=True must raise SimulationPolicyError
        with instance.factory() as session:
            with pytest.raises(SimulationPolicyError) as exc_info:
                execute_simulation(
                    session,
                    plan_id=plan_id,
                    application_id=app_id,
                    posting_id=posting_id,
                    mode="SUCCESS",
                    idempotency_key=idemp_key,
                    raise_on_policy_failure=True,
                )
            assert exc_info.value.code == "JOB_POSTING_NOT_ACTIVE"

            # Check that application review approval state was still invalidated
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            assert app.approved_submission_plan_id is None

    finally:
        instance.cleanup()
