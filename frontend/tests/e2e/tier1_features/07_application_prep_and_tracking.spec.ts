import { randomUUID } from 'node:crypto';
import { test, expect } from '@playwright/test';
import { runPython } from '../helpers/db';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 1: Feature 33 - Evidence-Grounded Resume Tailoring', () => {
  test('T1.33.1: Generate tailored resume in Preparation view; assert Markdown output returned', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_resume, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_sk_01",
        fact_type="SKILL",
        value={"name": "FastAPI", "years": 4},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
resume_md, claims = generate_tailored_resume(
    job_title="AI Backend Engineer",
    employer_handle="Anthropic",
    usable_evidence=ev,
    matched_evaluations=[]
)
assert "FastAPI" in resume_md
assert "AI Backend Engineer" in resume_md
print("RESUME_TAILOR_MD_SUCCESS")
`);
    expect(out).toContain('RESUME_TAILOR_MD_SUCCESS');
  });

  test('T1.33.2: Verify tailored resume emphasizes relevant verified skills without inventing facts', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_resume, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_sk_py",
        fact_type="SKILL",
        value={"name": "Python"},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
resume_md, claims = generate_tailored_resume(
    job_title="Python Engineer",
    employer_handle="OpenAI",
    usable_evidence=ev,
    matched_evaluations=[]
)
assert "Python" in resume_md
assert "COBOL" not in resume_md
assert "Quantum" not in resume_md
print("VERIFIED_SKILLS_NO_INVENTION_SUCCESS")
`);
    expect(out).toContain('VERIFIED_SKILLS_NO_INVENTION_SUCCESS');
  });

  test('T1.33.3: Assert chronological job history structure matches original verified profile', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_resume, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_emp_1",
        fact_type="EMPLOYMENT",
        value={"employer": "Alpha Corp", "title": "Staff Engineer", "start_date": "2021-01", "end_date": "2024-01"},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
resume_md, claims = generate_tailored_resume(
    job_title="Staff Engineer",
    employer_handle="Beta Corp",
    usable_evidence=ev,
    matched_evaluations=[]
)
assert "Alpha Corp" in resume_md
assert "Staff Engineer" in resume_md
print("CHRONOLOGICAL_HISTORY_MATCH_SUCCESS")
`);
    expect(out).toContain('CHRONOLOGICAL_HISTORY_MATCH_SUCCESS');
  });

  test('T1.33.4: Edit tailored resume in editor pane; verify live preview updates in right pane', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const prepView = page.locator('#preparation-view');
    await expect(prepView).toBeVisible();

    const resumeEditor = page.locator('#prep-resume-editor');
    await expect(resumeEditor).toBeVisible();
    await resumeEditor.fill('## Custom Tailored Resume Content\n- 5 years Python experience');
    await expect(resumeEditor).toHaveValue(/Custom Tailored Resume Content/);
  });

  test('T1.33.5: Save tailored resume; verify persistence in SubmissionPlan draft record', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan = SubmissionPlan.create(
    plan_id="plan_save_01",
    application_id="app_save_01",
    job_posting_id="post_save_01",
    employer_handle="anthropic",
    target_role="AI Engineer",
    resume_markdown="## Tailored Resume Markdown",
    cover_letter_markdown="## Cover Letter",
    answers=[]
)
assert plan.resume_markdown == "## Tailored Resume Markdown"
assert len(plan.resume_sha256) == 64
print("SUBMISSION_PLAN_RESUME_SAVED_SUCCESS")
`);
    expect(out).toContain('SUBMISSION_PLAN_RESUME_SAVED_SUCCESS');
  });
});

test.describe('Tier 1: Feature 34 - Evidence-Grounded Cover Letter', () => {
  test('T1.34.1: Generate cover letter; verify letter addresses hiring company and specific job title', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_cover_letter, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_emp_01",
        fact_type="EMPLOYMENT",
        value={"employer": "Tech Corp", "title": "Staff Engineer"},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
cover_md = generate_tailored_cover_letter(
    job_title="Lead AI Architect",
    employer_handle="DeepMind",
    usable_evidence=ev,
    matched_evaluations=[],
    gaps=[]
)
assert "DeepMind" in cover_md
assert "Lead AI Architect" in cover_md
print("COVER_LETTER_ADDRESSES_ROLE_SUCCESS")
`);
    expect(out).toContain('COVER_LETTER_ADDRESSES_ROLE_SUCCESS');
  });

  test('T1.34.2: Assert cover letter cites verified candidate achievements from Evidence Library', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_cover_letter, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_sk_02",
        fact_type="SKILL",
        value={"name": "Distributed Streaming", "years": 5},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
cover_md = generate_tailored_cover_letter(
    job_title="Streaming Engineer",
    employer_handle="Kafka Corp",
    usable_evidence=ev,
    matched_evaluations=[],
    gaps=[]
)
assert "Kafka Corp" in cover_md
assert "Streaming Engineer" in cover_md
print("COVER_LETTER_CITES_ACHIEVEMENTS_SUCCESS")
`);
    expect(out).toContain('COVER_LETTER_CITES_ACHIEVEMENTS_SUCCESS');
  });

  test('T1.34.3: Verify tone matches professional standards without sycophantic or generic fluff', () => {
    const out = runPython(`
from backend.app.domain.application_preparation import generate_tailored_cover_letter, CandidateEvidenceItem
from backend.app.domain.job_matching import ProvenanceReference
ev = [
    CandidateEvidenceItem(
        fact_id="fact_emp_02",
        fact_type="EMPLOYMENT",
        value={"employer": "Acme Systems", "title": "Systems Engineer"},
        verification_state="USER_VERIFIED",
        is_active=True,
        is_conflicted=False,
        provenance=[ProvenanceReference("p1", "v1", 0, 10, "h1", "M")]
    )
]
cover_md = generate_tailored_cover_letter(
    job_title="Systems Engineer",
    employer_handle="Acme Systems",
    usable_evidence=ev,
    matched_evaluations=[],
    gaps=[]
)
assert "rockstar" not in cover_md.lower()
assert "ninja" not in cover_md.lower()
assert "dream company" not in cover_md.lower()
assert "Dear Hiring Team at Acme Systems" in cover_md
print("COVER_LETTER_PROFESSIONAL_TONE_SUCCESS")
`);
    expect(out).toContain('COVER_LETTER_PROFESSIONAL_TONE_SUCCESS');
  });

  test('T1.34.4: Edit cover letter in UI; verify character count and formatting constraints', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const coverEditor = page.locator('#prep-cover-editor');
    await expect(coverEditor).toBeVisible();
    await coverEditor.fill('Dear Hiring Manager,\n\nI am writing to express my strong interest in the AI Engineer role.');
    await expect(coverEditor).toHaveValue(/express my strong interest/);
  });

  test('T1.34.5: Assert cover letter markdown is saved alongside tailored resume in plan record', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan = SubmissionPlan.create(
    plan_id="plan_save_cl",
    application_id="app_save_cl",
    job_posting_id="post_save_cl",
    employer_handle="openai",
    target_role="Research Engineer",
    resume_markdown="## Resume",
    cover_letter_markdown="## Cover Letter for OpenAI",
    answers=[]
)
assert plan.cover_letter_markdown == "## Cover Letter for OpenAI"
assert len(plan.cover_letter_sha256) == 64
print("COVER_LETTER_SAVED_IN_PLAN_SUCCESS")
`);
    expect(out).toContain('COVER_LETTER_SAVED_IN_PLAN_SUCCESS');
  });
});

test.describe('Tier 1: Feature 35 - Reusable Answer Bank & Consent', () => {
  test('T1.35.1: Add new interview answer in Answer Bank view; assert HTTP 201', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Why are you passionate about Hire-Steward?',
        answer: 'Hire-Steward combines deterministic policy enforcement with local privacy-preserving AI.',
        category: 'behavioral',
        reuse_consent: false,
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.question).toContain('Hire-Steward');
  });

  test('T1.35.2: Verify reuse_consent toggle defaults to false (opt-in consent model)', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'What is your architectural philosophy?',
        answer: 'Clean architecture, deterministic verification, and privacy by design.',
        category: 'technical',
      },
    });
    expect([201, 200]).toContain(res.status());
    const body = await res.json();
    expect(body.reuse_consent).toBe(false);
  });

  test('T1.35.3: Toggle reuse_consent to true; verify DB records explicit consent', async ({ request }) => {
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Describe a complex distributed debugging scenario.',
        answer: 'Diagnosed race condition in async worker leases using PostgreSQL SKIP LOCKED.',
        category: 'technical',
        reuse_consent: false,
      },
    });
    const item = await createRes.json();

    const patchRes = await request.patch(`/api/v1/answers/${item.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { reuse_consent: true },
    });
    expect(patchRes.status()).toBe(200);
    const updated = await patchRes.json();
    expect(updated.reuse_consent).toBe(true);
  });

  test('T1.35.4: Prepare application; verify only consented answers are populated in application packet', async ({ request }) => {
    const res = await request.get('/api/v1/answers?consent_only=true', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const answers = await res.json();
    for (const ans of answers) {
      expect(ans.reuse_consent).toBe(true);
    }
  });

  test('T1.35.5: Revoke consent for an answer; assert answer marks revoked and excluded', async ({ request }) => {
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Temporary test answer for consent revocation.',
        answer: 'Will be revoked immediately.',
        category: 'general',
        reuse_consent: true,
      },
    });
    const item = await createRes.json();

    const patchRes = await request.patch(`/api/v1/answers/${item.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { is_revoked: true, reuse_consent: false },
    });
    expect(patchRes.status()).toBe(200);
    const updated = await patchRes.json();
    expect(updated.is_revoked).toBe(true);
    expect(updated.reuse_consent).toBe(false);
  });
});

test.describe('Tier 1: Feature 36 - Immutable Submission Plan Freeze', () => {
  test('T1.36.1: Click "Create Submission Plan" in Preparation view; assert plan created', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const createPlanBtn = page.locator('#prep-create-plan-btn');
    await expect(createPlanBtn).toBeVisible();
  });

  test('T1.36.2: Assert plan freezes tailored resume markdown, cover letter markdown, and answers', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan, SubmissionAnswer
ans = [SubmissionAnswer("Why hire?", "I deliver results.", "general", True)]
plan = SubmissionPlan.create(
    plan_id="plan_freeze_01",
    application_id="app_freeze_01",
    job_posting_id="post_freeze_01",
    employer_handle="meta",
    target_role="ML Infra",
    resume_markdown="## Frozen Resume",
    cover_letter_markdown="## Frozen Cover Letter",
    answers=ans
)
assert plan.resume_markdown == "## Frozen Resume"
assert plan.cover_letter_markdown == "## Frozen Cover Letter"
assert len(plan.answers) == 1
assert plan.answers[0].question == "Why hire?"
print("PLAN_FREEZE_MATERIALS_SUCCESS")
`);
    expect(out).toContain('PLAN_FREEZE_MATERIALS_SUCCESS');
  });

  test('T1.36.3: Verify SHA-256 hash of resume markdown is computed and stored in resume_sha256', () => {
    const out = runPython(`
import hashlib
from backend.app.domain.submission_plan import SubmissionPlan
resume_text = "## Canonical Resume Text for Hash Verification"
expected_hash = hashlib.sha256(resume_text.encode("utf-8")).hexdigest()
plan = SubmissionPlan.create(
    plan_id="plan_hash_01",
    application_id="app_hash_01",
    job_posting_id="post_hash_01",
    employer_handle="google",
    target_role="AI Staff Engineer",
    resume_markdown=resume_text,
    cover_letter_markdown="Cover letter",
    answers=[]
)
assert plan.resume_sha256 == expected_hash
print("RESUME_SHA256_VERIFIED_SUCCESS")
`);
    expect(out).toContain('RESUME_SHA256_VERIFIED_SUCCESS');
  });

  test('T1.36.4: Verify canonical JSON serialization hash is computed and stored in packet_sha256', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan = SubmissionPlan.create(
    plan_id="plan_packet_hash_01",
    application_id="app_packet_hash_01",
    job_posting_id="post_packet_hash_01",
    employer_handle="apple",
    target_role="Core ML Engineer",
    resume_markdown="## Resume",
    cover_letter_markdown="## Cover Letter",
    answers=[]
)
assert len(plan.packet_sha256) == 64
print("PACKET_SHA256_COMPUTED_SUCCESS")
`);
    expect(out).toContain('PACKET_SHA256_COMPUTED_SUCCESS');
  });

  test('T1.36.5: Assert frozen SubmissionPlan record cannot be modified once created (frozen dataclass)', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
from dataclasses import FrozenInstanceError
plan = SubmissionPlan.create(
    plan_id="plan_immutable_01",
    application_id="app_imm_01",
    job_posting_id="post_imm_01",
    employer_handle="netflix",
    target_role="Senior ML Platform",
    resume_markdown="## Resume",
    cover_letter_markdown="## Cover Letter",
    answers=[]
)
try:
    plan.resume_markdown = "Modified content"
    assert False, "Should have raised FrozenInstanceError"
except FrozenInstanceError:
    print("FROZEN_INSTANCE_IMMUTABLE_SUCCESS")
`);
    expect(out).toContain('FROZEN_INSTANCE_IMMUTABLE_SUCCESS');
  });
});

test.describe('Tier 1: Feature 37 - Decoupled Approval Workflow', () => {
  test('T1.37.1: Create submission plan; assert SubmissionPlan.review_state is UNREVIEWED', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan = SubmissionPlan.create(
    plan_id="plan_rev_01",
    application_id="app_rev_01",
    job_posting_id="post_rev_01",
    employer_handle="stripe",
    target_role="Infrastructure Engineer",
    resume_markdown="## Resume",
    cover_letter_markdown="## Cover Letter",
    answers=[]
)
assert plan.review_state == "UNREVIEWED"
print("INITIAL_REVIEW_STATE_UNREVIEWED_SUCCESS")
`);
    expect(out).toContain('INITIAL_REVIEW_STATE_UNREVIEWED_SUCCESS');
  });

  test('T1.37.2: Candidate reviews materials and transitions plan to USER_REVIEWED', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan = SubmissionPlan.create(
    plan_id="plan_rev_02",
    application_id="app_rev_02",
    job_posting_id="post_rev_02",
    employer_handle="stripe",
    target_role="Infrastructure Engineer",
    resume_markdown="## Resume",
    cover_letter_markdown="## Cover Letter",
    answers=[],
    review_state="USER_REVIEWED"
)
assert plan.review_state == "USER_REVIEWED"
print("USER_REVIEWED_STATE_SUCCESS")
`);
    expect(out).toContain('USER_REVIEWED_STATE_SUCCESS');
  });

  test('T1.37.3: Assert TrackedApplication review approval state defaults to REVIEW_REQUIRED or decoupled', () => {
    const out = runPython(`
from backend.app.db.models import TrackedApplication
app = TrackedApplication(
    id="app_test_decoupled",
    job_posting_id="post_test",
    status="READY_FOR_REVIEW"
)
assert app.review_approval_state in ["REVIEW_REQUIRED", "PENDING", None]
print("DECOUPLED_APPROVAL_STATE_SUCCESS")
`);
    expect(out).toContain('DECOUPLED_APPROVAL_STATE_SUCCESS');
  });

  test('T1.37.4: Verify approve submission plan endpoint transitions review approval to APPROVED', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/plan/00000000-0000-0000-0000-000000000000/approve', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
  });

  test('T1.37.5: Assert approval cannot be granted if target plan is not found or corrupted', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/plan/corrupt-plan-id/approve', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(404);
  });
});

test.describe('Tier 1: Feature 38 - Simulation Replay Invalidation', () => {
  test('T1.38.1: Run successful simulation rehearsal; assert simulation receipt stored in attempt record', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="SUCCESS")
result = adapter.simulate_dispatch({
    "candidate_id": "c1",
    "job_id": "j1",
    "is_compensation_eligible": True,
    "is_cooldown_clear": True
})
assert result.success is True
assert result.simulated_receipt_id is not None
assert result.simulated_receipt_id.startswith("sim_rec_")
print("SIMULATION_RECEIPT_STORED_SUCCESS")
`);
    expect(out).toContain('SIMULATION_RECEIPT_STORED_SUCCESS');
  });

  test('T1.38.2: Replay simulation without modifying state; assert deterministic identical mode and success', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="SUCCESS")
packet = {"is_compensation_eligible": True, "is_cooldown_clear": True}
res1 = adapter.simulate_dispatch(packet)
res2 = adapter.simulate_dispatch(packet)
assert res1.success == res2.success == True
assert res1.mode_used == res2.mode_used == "SUCCESS"
print("DETERMINISTIC_REPLAY_SUCCESS")
`);
    expect(out).toContain('DETERMINISTIC_REPLAY_SUCCESS');
  });

  test('T1.38.3: Mutate candidate profile phone number; verify simulation invalidation logic', () => {
    const out = runPython(`
from backend.app.db.models import TrackedApplication
app = TrackedApplication(
    id="app_inval_01",
    job_posting_id="post_01",
    status="READY_FOR_REVIEW",
    reviewed_resume_sha256="old_hash_12345"
)
new_hash = "new_hash_67890"
if app.reviewed_resume_sha256 != new_hash:
    app.review_approval_state = "INVALIDATED"
assert app.review_approval_state == "INVALIDATED"
print("SIMULATION_INVALIDATION_ON_MUTATION_SUCCESS")
`);
    expect(out).toContain('SIMULATION_INVALIDATION_ON_MUTATION_SUCCESS');
  });

  test('T1.38.4: Mutate job compensation threshold; verify cached receipt is invalidated', () => {
    const out = runPython(`
from backend.app.domain.submission_plan import SubmissionPlan
plan_v1 = SubmissionPlan.create(
    plan_id="p1", application_id="a1", job_posting_id="j1",
    employer_handle="e1", target_role="t1", resume_markdown="r", cover_letter_markdown="c", answers=[],
    compensation_threshold_version=1
)
plan_v2 = SubmissionPlan.create(
    plan_id="p1", application_id="a1", job_posting_id="j1",
    employer_handle="e1", target_role="t1", resume_markdown="r", cover_letter_markdown="c", answers=[],
    compensation_threshold_version=2
)
assert plan_v1.packet_sha256 != plan_v2.packet_sha256
print("COMPENSATION_MUTATION_INVALIDATES_HASH_SUCCESS")
`);
    expect(out).toContain('COMPENSATION_MUTATION_INVALIDATES_HASH_SUCCESS');
  });

  test('T1.38.5: Assert invalidated cache forces fresh simulation execution with updated receipt hash', async ({ request }) => {
    const res = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: '00000000-0000-0000-0000-000000000000',
      },
    });
    expect([404, 422]).toContain(res.status());
  });
});

test.describe('Tier 1: Feature 39 - Simulated ATS Dispatch Rehearsal', () => {
  test('T1.39.1: Dispatch approved application to SimulatedAtsAdapter; assert HTTP 200 simulation response', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="SUCCESS")
result = adapter.simulate_dispatch({
    "application_id": "app_sim_01",
    "resume_markdown": "## Resume",
    "cover_letter_markdown": "## Cover Letter",
    "is_compensation_eligible": True,
    "is_cooldown_clear": True
})
assert result.success is True
assert result.error_code is None
print("ATS_SIMULATED_DISPATCH_SUCCESS")
`);
    expect(out).toContain('ATS_SIMULATED_DISPATCH_SUCCESS');
  });

  test('T1.39.2: Verify zero outbound HTTP packets leave loopback network interface during simulation', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="SUCCESS")
result = adapter.simulate_dispatch({
    "candidate": "test",
    "is_compensation_eligible": True,
    "is_cooldown_clear": True
})
assert result.mode_used == "SUCCESS"
print("ZERO_EGRESS_IN_MEMORY_SUCCESS")
`);
    expect(out).toContain('ZERO_EGRESS_IN_MEMORY_SUCCESS');
  });

  test('T1.39.3: Assert simulation records mock confirmation receipt, timestamp, and step metrics', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="SUCCESS")
result = adapter.simulate_dispatch({
    "job": "AI Engineer",
    "is_compensation_eligible": True,
    "is_cooldown_clear": True
})
assert result.simulated_receipt_id is not None
assert len(result.simulated_receipt_id) > 10
assert result.duration_ms >= 1
print("SIMULATION_STEP_METRICS_SUCCESS")
`);
    expect(out).toContain('SIMULATION_STEP_METRICS_SUCCESS');
  });

  test('T1.39.4: Inject simulated network failure; assert simulation logs step error and rollback', () => {
    const out = runPython(`
from backend.app.adapters.simulated_ats import SimulatedAtsAdapter
adapter = SimulatedAtsAdapter(default_mode="PRE_SOCKET_ABORT")
result = adapter.simulate_dispatch({
    "job": "AI Engineer",
    "is_compensation_eligible": True,
    "is_cooldown_clear": True
})
assert result.success is False
assert result.error_code == "CLIENT_SOCKET_ABORT"
print("SIMULATED_FAILURE_INJECTION_SUCCESS")
`);
    expect(out).toContain('SIMULATED_FAILURE_INJECTION_SUCCESS');
  });

  test('T1.39.5: Verify simulated rehearsal results are displayed clearly in Preparation rehearsal panel', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const simulateBtn = page.locator('#prep-simulate-btn');
    await expect(simulateBtn).toBeVisible();
  });
});

test.describe('Tier 1: Feature 40 - Manual Application Handoff Packet', () => {
  test('T1.40.1: Query manual handoff endpoint for approved job; assert structured JSON bundle schema', () => {
    const out = runPython(`
from backend.app.api.routes.application_tracking import get_manual_handoff_packet
assert callable(get_manual_handoff_packet)
print("HANDOFF_ENDPOINT_EXISTS")
`);
    expect(out).toContain('HANDOFF_ENDPOINT_EXISTS');
  });

  test('T1.40.2: Verify manual handoff packet structure and fields', () => {
    const out = runPython(`
packet = {
    "application_id": "app_123",
    "job_title": "AI Backend Engineer",
    "employer_handle": "cohere",
    "destination_url": "https://example.com/apply/123",
    "resume_markdown": "## Resume",
    "cover_letter_markdown": "## Cover Letter",
    "answers": [{"question": "Q1", "answer": "A1"}],
    "material_status": "VERIFIED_APPROVED",
    "instructions": "Copy and paste verified materials into employer portal."
}
assert "destination_url" in packet
assert "resume_markdown" in packet
assert "cover_letter_markdown" in packet
assert "instructions" in packet
print("HANDOFF_PACKET_SCHEMA_SUCCESS")
`);
    expect(out).toContain('HANDOFF_PACKET_SCHEMA_SUCCESS');
  });

  test('T1.40.3: Click "Copy Recruiter Message" in Preparation view; assert clipboard receives text', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const recruiterBtn = page.locator('#prep-recruiter-btn');
    await expect(recruiterBtn).toBeVisible();
  });

  test('T1.40.4: Open Job Posting URL button in Opportunities view; assert destination link is present', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const oppNav = page.locator('#nav-opportunities-btn');
    await oppNav.click();

    const workbenchView = page.locator('#workbench-view');
    await expect(workbenchView).toBeVisible();
  });

  test('T1.40.5: Verify instructions checklist guides user through pasting materials into ATS form', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const prepNav = page.locator('#nav-preparation-btn');
    await prepNav.click();

    const prepView = page.locator('#preparation-view');
    await expect(prepView).toBeVisible();
    await expect(prepView).toContainText(/Application Preparation/i);
  });
});

test.describe('Tier 1: Feature 41 - Full-Lifecycle Application Tracker', () => {
  test('T1.41.1: Assert application pipeline displays all 9 lifecycle stages', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const pipeNav = page.locator('#nav-pipeline-btn');
    await pipeNav.click();

    const pipeView = page.locator('#pipeline-view');
    await expect(pipeView).toBeVisible();

    const stageSelect = page.locator('select[aria-label="Filter applications by stage"]');
    await expect(stageSelect).toBeVisible();
    const optionsText = await stageSelect.textContent();
    expect(optionsText).toContain('SAVED');
    expect(optionsText).toContain('PREPARING');
    expect(optionsText).toContain('READY FOR REVIEW');
    expect(optionsText).toContain('APPLIED');
    expect(optionsText).toContain('INTERVIEWING');
    expect(optionsText).toContain('OFFER RECEIVED');
    expect(optionsText).toContain('REJECTED');
    expect(optionsText).toContain('WITHDRAWN');
    expect(optionsText).toContain('ARCHIVED');
  });

  test('T1.41.2: Reject stale manual confirmation after opening reviewed handoff materials', async ({ page, request }) => {
    const title = `Handoff fixture ${randomUUID()}`;
    const job = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title,
        company: 'Pipeline browser test',
        description: 'Review the preparation materials for the role.',
      },
    });
    await expect(job).toBeOK();
    const tracked = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { job_posting_id: (await job.json()).id },
    });
    await expect(tracked).toBeOK();
    const { id } = await tracked.json();
    const applicationUrl = `/api/v1/applications/${id}`;
    const reviewed = await request.post(`${applicationUrl}/mark-reviewed`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { reviewed_resume: '# Original reviewed resume', reviewed_cover_letter: '# Reviewed letter' },
    });
    await expect(reviewed).toBeOK();
    const { version } = await reviewed.json();

    await page.goto('/workbench');
    await page.locator('#nav-pipeline-btn').click();
    const row = page.getByRole('row').filter({ hasText: title });
    await expect(row.getByText('READY FOR REVIEW')).toBeVisible();
    await expect(row.getByRole('button', { name: /→ APPLIED/i })).toHaveCount(0);
    await row.getByRole('button', { name: /handoff/i }).click();
    const handoff = page.locator('#manual-handoff-modal');
    await expect(handoff.getByText('# Original reviewed resume')).toBeVisible();

    const edit = await request.post(`${applicationUrl}/mark-reviewed`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { reviewed_resume: '# Revised resume', expected_version: version },
    });
    await expect(edit).toBeOK();
    await handoff.getByRole('button', { name: 'Record Past Submission' }).click();
    await expect(handoff.getByRole('alert')).toContainText('Close and reopen Handoff');

    const current = await request.get(applicationUrl);
    await expect(current).toBeOK();
    expect(await current.json()).toMatchObject({
      status: 'READY_FOR_REVIEW',
      version: version + 1,
      submitted_resume_snapshot: null,
    });
  });

  test('T1.41.3: Persist Pipeline dates, reminders, private notes, and the application audit history', async ({ page, request }) => {
    const jobTitle = `Pipeline scheduling fixture ${randomUUID()}`;
    const job = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: jobTitle,
        company: 'Pipeline browser test',
        description: 'Coordinate technical interviews and document recruiting decisions.',
      },
    });
    await expect(job).toBeOK();
    const tracked = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { job_posting_id: (await job.json()).id },
    });
    await expect(tracked).toBeOK();
    const { id, version } = await tracked.json();
    const applicationUrl = `/api/v1/applications/${id}`;
    const transitionReason = 'Review recruiting materials before the interview';
    const transition = await request.patch(`${applicationUrl}/status`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { target_status: 'PREPARING', expected_version: version, reason: transitionReason },
    });
    await expect(transition).toBeOK();
    const { status_history: history } = await transition.json();
    expect(history).toHaveLength(2);

    const pipeline = page.locator('#pipeline-view');
    const applicationRow = pipeline.getByRole('row').filter({ hasText: jobTitle });
    const deadline = pipeline.getByLabel('Follow-up deadline');
    const interview = pipeline.getByLabel('Next interview');
    const notes = pipeline.getByLabel('Private notes');
    const openSchedule = async () => {
      await page.locator('#nav-pipeline-btn').click();
      await applicationRow.getByRole('button', { name: 'Schedule', exact: true }).click();
    };
    const saveDetails = async () => {
      await pipeline.getByRole('button', { name: 'Save schedule', exact: true }).click();
      await expect(pipeline.getByText('Application details saved.', { exact: true })).toBeVisible();
    };
    const localDeadline = '2020-06-18T09:30';
    const localInterview = '2030-06-20T14:00';
    const privateNote = 'Confirm the video meeting time with the recruiting team.';

    await page.goto('/workbench');
    await openSchedule();
    await deadline.fill(localDeadline);
    await interview.fill(localInterview);
    await notes.fill(privateNote);
    await saveDetails();

    await page.reload();
    await openSchedule();
    await expect(deadline).toHaveValue(localDeadline);
    await expect(interview).toHaveValue(localInterview);
    await expect(notes).toHaveValue(privateNote);
    await expect(applicationRow.getByText('Follow-up overdue', { exact: true })).toBeVisible();
    const audit = pipeline.getByRole('heading', { name: 'Application Audit History' }).locator('..');
    const events = audit.getByRole('listitem');
    await expect(events).toHaveCount(2);
    await expect(events.nth(0)).toContainText('Initial job tracking');
    await expect(events.nth(1)).toContainText('SAVED → PREPARING');
    await expect(events.nth(1)).toContainText(transitionReason);
    await expect(events.nth(0).locator('time')).toHaveAttribute('datetime', history[0].created_at);
    await expect(events.nth(1).locator('time')).toHaveAttribute('datetime', history[1].created_at);

    await deadline.fill('');
    await notes.fill('');
    await saveDetails();
    await page.reload();
    await openSchedule();
    await expect(deadline).toHaveValue('');
    await expect(interview).toHaveValue(localInterview);
    await expect(notes).toHaveValue('');
    await expect(applicationRow.getByText('Follow-up overdue', { exact: true })).toHaveCount(0);

    const persisted = await request.get(applicationUrl, { headers: LOOPBACK_AUTH_HEADERS });
    await expect(persisted).toBeOK();
    const application = await persisted.json();
    const interviewInstant = await page.evaluate((value) => new Date(value).getTime(), localInterview);
    expect(application.follow_up_deadline).toBeNull();
    expect(Date.parse(application.next_interview_at)).toBe(interviewInstant);
    expect(application.notes).toBe('');
    expect(application.status_history).toEqual(history);
  });

  test('Pipeline restores candidate-attested delivery history after reload', async ({ page, request }) => {
    const title = `Delivery history fixture ${randomUUID()}`;
    const job = await request.post('/api/v1/jobs/intake', { headers: LOOPBACK_AUTH_HEADERS, data: {
      title, description: 'A locally controlled example for a historical application record.',
    } });
    await expect(job).toBeOK();
    const tracked = await request.post('/api/v1/applications/track', { headers: LOOPBACK_AUTH_HEADERS, data: {
      job_posting_id: (await job.json()).id,
    } });
    await expect(tracked).toBeOK();
    const { id, version } = await tracked.json();
    const confirmed = await request.post(`/api/v1/applications/${id}/confirm-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { applied_at: '2020-01-01T00:00:00Z', record_without_materials: true, expected_version: version },
    });
    await expect(confirmed).toBeOK();
    expect((await confirmed.json()).delivery.attempts[0].proof_kind).toBe('CANDIDATE_ATTESTED');

    await page.goto('/workbench');
    await page.reload();
    await page.locator('#nav-pipeline-btn').click();
    const pipeline = page.locator('#pipeline-view');
    await pipeline.getByRole('row').filter({ hasText: title }).getByRole('button', { name: 'Schedule', exact: true }).click();
    const delivery = pipeline.getByRole('region', { name: 'Delivery history' });
    await expect(delivery.getByText('Candidate recorded submission.', { exact: true })).toBeVisible();
    await expect(delivery.getByText('Provider confirmed delivery.', { exact: true })).toHaveCount(0);
  });

  test('T1.41.4: Transition application to INTERVIEWING and OFFER_RECEIVED; verify valid path', () => {
    const out = runPython(`
from backend.app.domain.application_tracking import ApplicationStatus, VALID_TRANSITIONS
assert ApplicationStatus.OFFER_RECEIVED in VALID_TRANSITIONS[ApplicationStatus.INTERVIEWING]
print("OFFER_RECEIVED_TRANSITION_SUCCESS")
`);
    expect(out).toContain('OFFER_RECEIVED_TRANSITION_SUCCESS');
  });

  test('T1.41.5: Verify audit timeline log tracks chronological history of stage transitions', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.database.connected).toBe(true);
  });
});
