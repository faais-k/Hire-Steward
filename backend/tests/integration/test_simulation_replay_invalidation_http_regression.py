"""HTTP-level regression tests for simulation replay invalidation.

Verifies:
1. When plan approval is revoked after a successful simulation, repeating the simulation
   with the same idempotency_key through POST /api/v1/applications/{app_id}/simulate-submission
   cannot report success or return the previous successful receipt as an idempotent replay.
2. When policy changes to BLOCKED after a successful simulation, the repeated call fails closed
   and does not return the previous successful receipt.
3. When policy changes to REVIEW_REQUIRED after a successful simulation, the repeated call fails closed
   and does not return the previous successful receipt.
4. When approval and policy remain unchanged, valid successful replay semantics are preserved.
5. All tests exercise raise_on_policy_failure=False through the actual HTTP route.
"""

from __future__ import annotations

import uuid
import pytest
from sqlalchemy import select

from backend.app.db.models import (
    AnswerBankItem,
    ApplicationAttempt,
    CandidateFact,
    JobPosting,
    SubmissionPlanModel,
    TrackedApplication,
)
from backend.tests.evidence_fixtures import attach_text_source
from backend.tests.integration.test_data_preservation_operational_acceptance import (
    IsolatedInstance,
    local_headers,
)
from backend.tests.trusted_compensation_fixtures import review_frozen_test_packet, seed_trusted_compensation


def _setup_approved_application(
    instance: IsolatedInstance,
    *,
    fact_id: str | None = None,
    answer_id: str | None = None,
) -> tuple[str, str, str]:
    """Helper to set up an eligible, verified job posting, application, and approved plan."""
    client = instance.client

    # 1. Ingest a job
    res_intake = client.post(
        "/api/v1/jobs/intake",
        json={
            "title": f"Senior Infrastructure Engineer {uuid.uuid4().hex[:6]}",
            "company": "Reliable Systems Corp",
            "location": "Remote",
            "url": f"https://jobs.example.com/roles/{uuid.uuid4().hex}",
            "description": "High-scale backend infrastructure role requiring Python, PostgreSQL, and Linux.",
        },
        headers=local_headers(),
    )
    assert res_intake.status_code == 201
    posting_id = res_intake.json()["id"]

    with instance.factory.begin() as session:
        seed_trusted_compensation(session, posting_id, amount=220_000)

    # 3. Track application
    res_track = client.post(
        "/api/v1/applications/track",
        json={"job_posting_id": posting_id, "notes": "Target infrastructure role"},
        headers=local_headers(),
    )
    assert res_track.status_code == 201
    app_id = res_track.json()["id"]

    # 4. Populate reviewed materials
    with instance.factory() as session:
        app = session.get(TrackedApplication, app_id)
        assert app is not None
        app.reviewed_resume_markdown = "# Resume\n\nSenior Infrastructure Engineer with 10 years experience."
        app.reviewed_cover_letter_markdown = "# Cover Letter\n\nI am excited to apply for this infrastructure role."
        session.commit()

    # 4.5 Optionally seed answer bank item and candidate fact before plan creation
    if answer_id:
        with instance.factory() as session:
            if fact_id:
                fact = CandidateFact(
                    id=fact_id,
                    fact_type="SKILL",
                    value_json={"skill": "Distributed Systems"},
                    value_hash="dist-sys-hash",
                    verification_state="USER_VERIFIED",
                )
                session.add(fact)
                session.flush()
                attach_text_source(session, instance.app.state.evidence_storage, fact.id, "Distributed Systems")
            item = AnswerBankItem(
                id=answer_id,
                question="Why Hire-Steward?",
                answer="Deterministic safety and local execution.",
                category="general",
                reuse_consent=True,
                is_revoked=False,
                fact_ids=[fact_id] if fact_id else [],
            )
            session.add(item)
            session.commit()

    # 5. Create submission plan
    res_plan = client.post(
        f"/api/v1/applications/{app_id}/submission-plan",
        headers=local_headers(),
    )
    assert res_plan.status_code == 200
    plan_id = res_plan.json()["plan_id"]

    # 6. Review the exact frozen packet, then explicitly approve it.
    reviewed = review_frozen_test_packet(client, res_plan.json(), headers=local_headers())
    assert reviewed.status_code == 200, reviewed.text
    res_appr = client.post(
        f"/api/v1/applications/{app_id}/plans/{plan_id}/approve",
        headers=local_headers(),
    )
    assert res_appr.status_code == 200, res_appr.text

    return posting_id, app_id, plan_id


def test_simulation_replay_rejected_when_approval_revoked() -> None:
    """A repeated idempotency_key must fail closed if approval was revoked after success."""
    instance = IsolatedInstance("replay_appr_revoked")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        # Step 1: Simulate successfully with explicit idempotency key
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        assert data1["outcome"] == "SUCCESS"
        assert data1["status"] == "SIMULATED_SUCCESS"
        assert data1["receipt_id"] is not None
        assert data1["is_idempotent_replay"] is False
        initial_receipt = data1["receipt_id"]

        # Step 2: Revoke approval (simulate materials edit or manual approval withdrawal)
        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            app.review_approval_state = "REVIEW_REQUIRED"
            app.approved_submission_plan_id = None
            session.commit()

        # Step 3: Call same endpoint with same key - MUST NOT report success or return initial receipt
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200  # raise_on_policy_failure=False returns 200 payload
        data2 = res2.json()

        # Assert that the second response CANNOT report success
        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "USER_REVIEW_REQUIRED"

        # Assert that it CANNOT return the previous successful receipt as a replay
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_policy_becomes_blocked() -> None:
    """A repeated idempotency_key must fail closed if compensation policy becomes BLOCKED."""
    instance = IsolatedInstance("replay_policy_blocked")
    try:
        client = instance.client
        _, app_id, plan_id = _setup_approved_application(instance)

        # Step 1: Simulate successfully with explicit idempotency key
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test-blocked",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        # Step 2: The candidate raises the persisted floor above the verified salary.
        new_floor = client.patch("/api/v1/settings/policies", headers=local_headers(), json={
            "minimum_compensation": {"amount": "500000.00", "currency": "INR", "period": "YEAR"},
        })
        assert new_floor.status_code == 200, new_floor.text

        # Step 3: Call same endpoint with same key - MUST fail closed
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test-blocked",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] in ("INELIGIBLE_COMPENSATION", "POLICY_BLOCKED")
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_policy_becomes_review_required() -> None:
    """A repeated idempotency_key must fail closed if compensation becomes REVIEW_REQUIRED."""
    instance = IsolatedInstance("replay_policy_review")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        # Step 1: Simulate successfully with explicit idempotency key
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test-review",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        # Step 2: The workspace no longer has a trusted observation.
        with instance.factory.begin() as session:
            posting = session.get(JobPosting, posting_id)
            assert posting is not None
            posting.compensation_provenance = None

        # Step 3: Call same endpoint with same key - MUST fail closed
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-test-review",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] in ("INELIGIBLE_COMPENSATION", "POLICY_REVIEW_REQUIRED")
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

    finally:
        instance.cleanup()


def test_valid_unchanged_successful_replay_semantics_preserved() -> None:
    """When approval and policy remain intact, idempotent replay returns the previous receipt."""
    instance = IsolatedInstance("replay_valid_success")
    try:
        client = instance.client
        _, app_id, plan_id = _setup_approved_application(instance)

        # First run: initial success
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-valid-success",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        assert data1["is_idempotent_replay"] is False
        assert data1["receipt_id"] is not None

        # Second run: unchanged conditions -> must return idempotent replay of the exact same receipt
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-valid-success",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()
        assert data2["success"] is True
        assert data2["is_idempotent_replay"] is True
        assert data2["receipt_id"] == data1["receipt_id"]
        assert data2["attempt_id"] == data1["attempt_id"]

    finally:
        instance.cleanup()


def test_disabling_simulation_blocks_both_routes_without_consuming_replay() -> None:
    instance = IsolatedInstance("replay_simulation_disabled")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)
        route = f"/api/v1/applications/{app_id}/simulate-submission"
        payload = {"plan_id": plan_id, "idempotency_key": "toggle-simulation"}
        original = client.post(route, json=payload, headers=local_headers())
        assert original.status_code == 200
        assert original.json()["success"] is True

        disabled = client.patch(
            "/api/v1/settings", json={"dry_run_simulation_mode": False}, headers=local_headers()
        )
        assert disabled.status_code == 200

        preparation = client.post(
            "/api/v1/preparation/simulate",
            json={"job_posting_id": posting_id, "plan_id": plan_id},
            headers=local_headers(),
        )
        tracking = client.post(route, json=payload, headers=local_headers())
        for response in (preparation, tracking):
            assert response.status_code == 422
            assert response.json()["detail"].startswith("SIMULATION_DISABLED:")

        attempts = client.get(f"/api/v1/applications/{app_id}/attempts")
        assert attempts.status_code == 200
        assert len(attempts.json()) == 1

        enabled = client.patch(
            "/api/v1/settings", json={"dry_run_simulation_mode": True}, headers=local_headers()
        )
        assert enabled.status_code == 200
        replay = client.post(route, json=payload, headers=local_headers())
        assert replay.status_code == 200
        assert replay.json()["is_idempotent_replay"] is True
        assert replay.json()["receipt_id"] == original.json()["receipt_id"]
    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_posting_lifecycle_becomes_closed_confirmed() -> None:
    """A repeated idempotency_key must fail closed if posting lifecycle becomes CLOSED_CONFIRMED."""
    instance = IsolatedInstance("replay_closed_posting")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        # Step 1: Simulate successfully with explicit idempotency key
        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-closed-posting",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        assert data1["outcome"] == "SUCCESS"
        assert data1["status"] == "SIMULATED_SUCCESS"
        assert data1["receipt_id"] is not None
        initial_receipt = data1["receipt_id"]

        # Step 2: Posting lifecycle changes to CLOSED_CONFIRMED
        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where(
                    (JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id)
                )
            )
            assert posting is not None
            posting.lifecycle_status = "CLOSED_CONFIRMED"
            session.commit()

        # Step 3: Call same endpoint with same key - MUST NOT report success or return initial receipt
        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-closed-posting",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "JOB_POSTING_NOT_ACTIVE"
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

        # Verify application review approval state was invalidated
        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_posting_lifecycle_becomes_stale() -> None:
    """A repeated idempotency_key must fail closed if posting lifecycle becomes STALE."""
    instance = IsolatedInstance("replay_stale_posting")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-stale-posting",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where(
                    (JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id)
                )
            )
            assert posting is not None
            posting.lifecycle_status = "STALE"
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-stale-posting",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "JOB_POSTING_NOT_ACTIVE"
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_posting_lifecycle_becomes_removed() -> None:
    """A repeated idempotency_key must fail closed if posting lifecycle becomes REMOVED."""
    instance = IsolatedInstance("replay_removed_posting")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-removed-posting",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where(
                    (JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id)
                )
            )
            assert posting is not None
            posting.lifecycle_status = "REMOVED"
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-removed-posting",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "JOB_POSTING_NOT_ACTIVE"
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


def test_simulation_replay_rejected_when_posting_raw_hash_drifts() -> None:
    """A repeated idempotency_key must fail closed if posting content raw hash drifts."""
    instance = IsolatedInstance("replay_hash_drift")
    try:
        client = instance.client
        posting_id, app_id, plan_id = _setup_approved_application(instance)

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-hash-drift",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        # Posting content changes -> raw hash drifts
        with instance.factory() as session:
            posting = session.scalar(
                select(JobPosting).where(
                    (JobPosting.posting_id == posting_id) | (JobPosting.id == posting_id)
                )
            )
            assert posting is not None
            posting.current_raw_hash = "f" * 64
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-hash-drift",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "JOB_POSTING_CONTENT_DRIFT"
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


@pytest.mark.parametrize("verification_state", ["REJECTED", "SUPERSEDED", "UNREVIEWED"])
def test_simulation_replay_rejected_when_candidate_fact_is_no_longer_verified(verification_state: str) -> None:
    instance = IsolatedInstance("replay_fact_unverified")
    try:
        client = instance.client
        fact_id = str(uuid.uuid4())
        ans_id = str(uuid.uuid4())
        posting_id, app_id, plan_id = _setup_approved_application(
            instance,
            fact_id=fact_id,
            answer_id=ans_id,
        )

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-fact-rejected",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        with instance.factory() as session:
            f = session.get(CandidateFact, fact_id)
            assert f is not None
            f.verification_state = verification_state
            session.commit()

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-fact-rejected",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == "FACT_VERIFICATION_INVALID"
        assert data2["is_idempotent_replay"] is False
        assert data2.get("receipt_id") is None or data2["receipt_id"] != initial_receipt

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"

    finally:
        instance.cleanup()


@pytest.mark.parametrize(("change", "error_code"), [
    ("revoked", "ANSWER_CONSENT_REVOKED"),
    ("missing", "ANSWER_CONSENT_REVOKED"),
    ("question", "ANSWER_CHANGED_AFTER_APPROVAL"),
    ("answer", "ANSWER_CHANGED_AFTER_APPROVAL"),
    ("category", "ANSWER_CHANGED_AFTER_APPROVAL"),
    ("fact_ids", "ANSWER_CHANGED_AFTER_APPROVAL"),
])
def test_simulation_replay_rejected_when_frozen_answer_is_no_longer_current(change: str, error_code: str) -> None:
    instance = IsolatedInstance("replay_frozen_answer")
    try:
        client = instance.client
        ans_id = str(uuid.uuid4())
        _, app_id, plan_id = _setup_approved_application(
            instance,
            fact_id=str(uuid.uuid4()),
            answer_id=ans_id,
        )

        with instance.factory() as session:
            plan = session.get(SubmissionPlanModel, plan_id)
            assert plan is not None
            assert [answer["answer_id"] for answer in plan.answers_json] == [ans_id]

        res1 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-consent-revoked",
            },
            headers=local_headers(),
        )
        assert res1.status_code == 200
        data1 = res1.json()
        assert data1["success"] is True
        initial_receipt = data1["receipt_id"]

        answer_path = f"/api/v1/answers/{ans_id}"
        if change == "revoked":
            revoked = client.delete(answer_path, headers=local_headers())
            assert revoked.status_code == 200
            assert revoked.json()["is_revoked"] is True
        elif change == "missing":
            with instance.factory.begin() as session:
                bank_item = session.get(AnswerBankItem, ans_id)
                assert bank_item is not None
                session.delete(bank_item)
        else:
            revised_value = {
                "question": "Why this role?",
                "answer": "I can help operate reliable infrastructure.",
                "category": "technical",
                "fact_ids": [],
            }
            updated = client.patch(
                answer_path,
                json={change: revised_value[change]},
                headers=local_headers(),
            )
            assert updated.status_code == 200, updated.text
            assert updated.json()["reuse_consent"] is True

        res2 = client.post(
            f"/api/v1/applications/{app_id}/simulate-submission",
            json={
                "mode": "SUCCESS",
                "plan_id": plan_id,
                "idempotency_key": "replay-consent-revoked",
            },
            headers=local_headers(),
        )
        assert res2.status_code == 200
        data2 = res2.json()

        assert data2["success"] is False
        assert data2["outcome"] == "FAILED"
        assert data2["status"] == "SIMULATED_FAILURE"
        assert data2["error_code"] == error_code
        assert data2["is_idempotent_replay"] is False
        assert initial_receipt is not None
        assert data2["receipt_id"] is None

        with instance.factory() as session:
            app = session.get(TrackedApplication, app_id)
            assert app is not None
            assert app.review_approval_state == "INVALIDATED"
            outcomes = session.execute(select(ApplicationAttempt.outcome, ApplicationAttempt.error_code).where(
                ApplicationAttempt.application_id == app_id,
            )).all()
            assert set(outcomes) == {("SUCCESS", None), ("FAILED", error_code)}

    finally:
        instance.cleanup()
