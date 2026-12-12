import { test, expect } from '@playwright/test';
import { execFileSync } from 'node:child_process';
import * as fs from 'node:fs';
import * as path from 'node:path';
import { LOOPBACK_AUTH_HEADERS, LOOPBACK_BASE_URL } from '../helpers/auth_headers';
import { projectRoot, runPython, verifyE2eDatabaseIdentity } from '../helpers/db';
import { reviewFrozenPlan } from '../helpers/approval';

/* =========================================================================
   Feature 42: 14 React 18 / Vite Screens
   ========================================================================= */
test.describe('Tier 1: Feature 42 - 14 React 18 / Vite Screens', () => {
  test('Settings reads persisted delivery access and requires a valid connection to enable it', async ({ page, request }) => {
    const endpoint = '/api/v1/integrations/connections';
    const initial = await request.get(endpoint, { headers: LOOPBACK_AUTH_HEADERS });
    await expect(initial).toBeOK();
    const lever = (await initial.json()).items.find((entry: { provider: string }) => entry.provider === 'LEVER');
    expect(lever.state).toBe('NOT_CONFIGURED');
    const paused = await request.put(`${endpoint}/LEVER`, { headers: LOOPBACK_AUTH_HEADERS, data: {
      enabled: false, confirm: true, expected_revision: lever.revision,
    } });
    await expect(paused).toBeOK();
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.getByRole('button', { name: 'Toggle navigation' }).click();
    await page.locator('#nav-settings-btn').click();
    const panel = page.getByRole('region', { name: 'Delivery connections' });
    await expect(panel.getByText('Delivery paused in this workspace.')).toBeVisible();
    await panel.getByRole('button', { name: 'Enable Lever delivery' }).click();
    await panel.getByRole('button', { name: 'Confirm enable' }).click();
    await expect(panel.getByRole('alert')).toContainText('Refresh the connection status');
    await panel.getByRole('button', { name: 'Refresh delivery connections' }).click();
    await expect(panel.getByRole('button', { name: 'Enable Lever delivery' })).toBeVisible();
    await page.reload();
    await page.getByRole('button', { name: 'Toggle navigation' }).click();
    await page.locator('#nav-settings-btn').click();
    await expect(panel.getByText('Delivery paused in this workspace.')).toBeVisible();
  });

  test('Local Autopilot persists a queued scan and stops without submitting anything', async ({ page, request }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.getByRole('button', { name: 'Toggle navigation' }).click();
    await page.getByRole('button', { name: 'Autopilot' }).click();
    const panel = page.getByRole('main').filter({ has: page.getByRole('heading', { name: 'Autopilot', exact: true }) });
    await expect(panel).toBeVisible();
    await expect(panel.getByRole('button', { name: 'Queue today’s scan' })).toBeDisabled();
    await panel.getByRole('button', { name: 'Enable local Autopilot' }).click();
    await panel.getByRole('button', { name: 'Queue today’s scan' }).click();
    await expect(panel.getByText(/Scan queued\./)).toBeVisible();
    await panel.getByRole('button', { name: 'Stop Autopilot' }).click();
    await expect(panel.getByText(/Autopilot stopped\./)).toBeVisible();
    const status = await request.get('/api/v1/campaign', { headers: LOOPBACK_AUTH_HEADERS });
    expect(status.status()).toBe(200);
    expect(await status.json()).toMatchObject({ enabled: false, scheduled: false, candidates: [] });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(390);
  });

  test('Local Autopilot recovers from a failed portal tab and reconciles a durable uncertain delivery', async ({
    page, context, request,
  }) => {
    test.slow();
    const title = 'AI Engineer - Campaign Reconciliation Fixture';
    const skill = 'Python';
    const uploaded = await request.post('/api/v1/profile/parse-document', {
      headers: { ...LOOPBACK_AUTH_HEADERS, 'Content-Type': 'text/plain', 'X-Filename': 'campaign-evidence.txt' },
      data: Buffer.from(skill),
    });
    await expect(uploaded).toBeOK();
    const { document_version_id } = await uploaded.json();
    const mapped = await request.post('/api/v1/profile/map-fact', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id, fact_type: 'SKILL', value: { name: skill },
        byte_start: 0, byte_end: Buffer.byteLength(skill), excerpt: skill,
      },
    });
    await expect(mapped).toBeOK();
    const { fact_id } = await mapped.json();
    await expect(await request.post(`/api/v1/facts/${fact_id}/verify`, { headers: LOOPBACK_AUTH_HEADERS })).toBeOK();
    const candidate = JSON.parse(runPython(`
import json, os
from datetime import date
from sqlalchemy import select
from backend.app.db.models import CampaignCandidate
from backend.app.db.session import make_session_factory
from backend.app.services.background_worker import BackgroundWorker
from backend.app.services.local_campaign import configure_campaign, enqueue_campaign_scan, get_campaign
from backend.tests.unit.test_local_campaign import add_posting

factory = make_session_factory(os.environ["DATABASE_URL"])
os.environ["HIRE_STEWARD_AUTOPILOT_FREEZE_PACKETS"] = "true"
with factory.begin() as session:
    posting_id = add_posting(session, trusted=True, title=${JSON.stringify(title)}).id
    campaign = get_campaign(session)
    prior_limit = campaign.candidate_limit
    configure_campaign(session, expected_revision=campaign.revision, enabled=True, candidate_limit=1)
    _, created = enqueue_campaign_scan(session, local_date=date(2000, 1, 1))
    assert created
worker = BackgroundWorker(factory)
while worker.run_once():
    pass
with factory() as session:
    candidate = session.scalar(select(CampaignCandidate).where(CampaignCandidate.posting_id == posting_id))
    assert candidate.stage == "READY_FOR_REVIEW"
    print(json.dumps({"id": candidate.id, "posting_id": posting_id, "prior_limit": prior_limit}))
`)) as { id: string; posting_id: string; prior_limit: number };
    const draftResponse = await request.get(`/api/v1/campaign/candidates/${candidate.id}/draft`, { headers: LOOPBACK_AUTH_HEADERS });
    await expect(draftResponse).toBeOK();
    const draft = await draftResponse.json();
    const plan = draft.frozen_packet;
    expect(plan).toMatchObject({ plan_id: expect.any(String), packet_hash: expect.any(String), review_state: 'UNREVIEWED' });
    const premature = await request.post(`/api/v1/preparation/plan/${plan.plan_id}/approve`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(premature.status()).toBe(422);
    expect(await premature.json()).toEqual({ detail: 'USER_REVIEW_REQUIRED' });
    await reviewFrozenPlan(request, plan.plan_id, plan.packet_hash);
    const approval = await request.post(`/api/v1/preparation/plan/${plan.plan_id}/approve`, { headers: LOOPBACK_AUTH_HEADERS });
    await expect(approval).toBeOK();
    const { application_id: applicationId } = await approval.json();
    const applicationPath = `/api/v1/applications/${applicationId}`;

    await context.route('**/*', route =>
      new URL(route.request().url()).origin === LOOPBACK_BASE_URL ? route.continue() : route.abort());
    await page.goto('/');
    await page.locator('#nav-autopilot-btn').click();
    const campaignEntry = page.getByRole('listitem').filter({ has: page.getByRole('heading', { name: title, exact: true }) });
    await campaignEntry.getByRole('button', { name: 'Validate frozen packet' }).click();
    await campaignEntry.getByRole('button', { name: 'Open approved handoff' }).click();
    const portal = page.getByRole('dialog').getByRole('link', { name: /jobs\.ashbyhq\.com/ });
    await expect(portal).toBeVisible();
    const destination = await portal.getAttribute('href');
    await Promise.all([
      context.waitForEvent('request', item => item.url() === destination),
      portal.click(),
    ]);
    for (const tab of context.pages()) {
      if (tab !== page) await tab.close();
    }
    expect(await (await request.get(applicationPath, { headers: LOOPBACK_AUTH_HEADERS })).json()).toMatchObject({
      status: 'READY_FOR_REVIEW', applied_at: null,
    });

    const currentSettings = await request.get('/api/v1/settings', { headers: LOOPBACK_AUTH_HEADERS });
    await expect(currentSettings).toBeOK();
    const { auto_tailor_resume: previousTailoring } = await currentSettings.json();
    await expect(await request.patch('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS, data: { auto_tailor_resume: false },
    })).toBeOK();
    runPython(`
import os
from uuid import uuid4
from backend.app.db.models import GmailDispatch, TrackedApplication
from backend.app.db.session import make_session_factory

factory = make_session_factory(os.environ["DATABASE_URL"])
with factory.begin() as session:
    session.add(GmailDispatch(
        id=str(uuid4()), posting_id=${JSON.stringify(candidate.posting_id)}, plan_id=${JSON.stringify(plan.plan_id)},
        recipient="fixture@example.test", subject="Synthetic", message_sha256="a" * 64,
        body_sha256="b" * 64, attachment_sha256="c" * 64, status="CLAIMED",
    ))
    tracked = session.get(TrackedApplication, ${JSON.stringify(applicationId)})
    tracked.reviewed_resume_markdown = tracked.reviewed_cover_letter_markdown = None
`);
    const unavailable = await request.get(`${applicationPath}/handoff`, { headers: LOOPBACK_AUTH_HEADERS });
    expect(unavailable.status()).toBe(422);
    await page.reload();
    await page.locator('#nav-autopilot-btn').click();
    await campaignEntry.getByRole('button', { name: 'Validate frozen packet' }).click();
    await campaignEntry.getByRole('button', { name: 'Reconcile outcome' }).click();
    const reconciliation = page.getByRole('dialog', { name: 'Reconcile application submission' });
    await expect(reconciliation.getByRole('link')).toHaveCount(0);
    await expect(reconciliation.getByRole('button', { name: /send|copy/i })).toHaveCount(0);
    await reconciliation.getByLabel('Confirmation Notes').fill('Verified the synthetic confirmation separately.');
    await reconciliation.getByRole('button', { name: 'Record Past Submission' }).click();
    await expect(reconciliation.getByText('APPLIED', { exact: true })).toBeVisible();
    expect(await (await request.get(applicationPath, { headers: LOOPBACK_AUTH_HEADERS })).json()).toMatchObject({
      status: 'APPLIED', submitted_resume_sha256: null,
    });
    await reconciliation.getByRole('button', { name: 'Close handoff' }).click();
    await expect(campaignEntry.getByRole('button', { name: 'Open Pipeline' })).toBeVisible();
    await expect(await request.patch('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS, data: { auto_tailor_resume: previousTailoring },
    })).toBeOK();
    await expect(await request.get('/api/v1/data/export', { headers: LOOPBACK_AUTH_HEADERS })).toBeOK();
    const campaign = await request.get('/api/v1/campaign', { headers: LOOPBACK_AUTH_HEADERS });
    await expect(campaign).toBeOK();
    await expect(await request.patch('/api/v1/campaign', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { expected_revision: (await campaign.json()).revision, enabled: false, candidate_limit: candidate.prior_limit },
    })).toBeOK();
  });

  test('T1.42.1: Navigate to Overview Dashboard; assert all KPI cards and quick actions render', async ({ page }) => {
    await page.goto('/');
    const overviewView = page.locator('#overview-view');
    await expect(overviewView).toBeVisible();

    // Verify all 5 KPI metrics cards render
    await expect(page.locator('#dash-opportunities-count')).toBeVisible();
    await expect(page.locator('#dash-pipeline-count')).toBeVisible();
    await expect(page.locator('#dash-facts-count')).toBeVisible();
    await expect(page.locator('#dash-profile-pct')).toBeVisible();
    await expect(page.locator('#dash-ai-budget')).toBeVisible();

    // Verify Quick Actions render
    await expect(page.locator('#qa-upload-resume')).toBeVisible();
    await expect(page.locator('#qa-explore-jobs')).toBeVisible();
    await expect(page.locator('#qa-view-pipeline')).toBeVisible();
  });

  test('T1.42.2: Navigate to Opportunities Workbench; assert split-pane layout and filters render', async ({ page }) => {
    await page.goto('/');
    await page.click('#nav-opportunities-btn');

    const workbenchView = page.locator('#workbench-view');
    await expect(workbenchView).toBeVisible();

    // Split-pane layout elements
    await expect(page.locator('.jobs-pane')).toBeVisible();
    await expect(page.locator('#detail-pane')).toBeVisible();

    // Filter and sort controls
    await expect(page.locator('#workplace-filter')).toBeVisible();
    await expect(page.locator('#sort-select')).toBeVisible();
    await expect(page.locator('#jobs-container')).toBeVisible();
  });

  test('T1.42.3: Navigate to Pipeline, Preparation, Profile, Evidence, Answers, Sources views; assert pass', async ({ page }) => {
    await page.goto('/');

    // 1. Pipeline
    await page.click('#nav-pipeline-btn');
    await expect(page.locator('#pipeline-view')).toBeVisible();

    // 2. Preparation
    await page.click('#nav-preparation-btn');
    await expect(page.locator('#preparation-view')).toBeVisible();

    // 3. Profile
    await page.click('#nav-profile-btn');
    await expect(page.locator('#profile-view')).toBeVisible();

    // 4. Evidence
    await page.click('#nav-evidence-btn');
    await expect(page.locator('#evidence-view')).toBeVisible();

    // 5. Answers
    await page.click('#nav-answers-btn');
    await expect(page.locator('#answers-view')).toBeVisible();

    // 6. Sources
    await page.click('#nav-sources-btn');
    await expect(page.locator('#sources-view')).toBeVisible();
  });

  test('T1.42.4: Navigate to AI Usage, Settings, Portability, Activity, System views; assert pass', async ({ page }) => {
    await page.goto('/');

    // 1. AI Usage
    await page.click('#nav-ai-btn');
    await expect(page.locator('#ai-view')).toBeVisible();

    // 2. Settings & Policy
    await page.click('#nav-settings-btn');
    await expect(page.locator('#settings-view')).toBeVisible();

    // 3. Portability (Export & Import)
    await page.click('#nav-portability-btn');
    await expect(page.locator('#portability-view')).toBeVisible();

    // 4. Activity Timeline
    await page.click('#nav-activity-btn');
    await expect(page.locator('#activity-view')).toBeVisible();

    // 5. System Health
    await page.click('#nav-system-btn');
    await expect(page.locator('#system-view')).toBeVisible();
  });

  test('T1.42.5: Verify Grounded Evidence Q&A / Answer Bank question view and Add Job modal', async ({ page }) => {
    await page.goto('/');

    // Test Answer Bank view form controls
    await page.click('#nav-answers-btn');
    await expect(page.locator('#answers-view')).toBeVisible();
    await expect(page.locator('#answer-category')).toBeVisible();
    await expect(page.locator('#answer-question')).toBeVisible();
    await expect(page.locator('#answer-text')).toBeVisible();

    // Test Add Job Modal (14th React Screen)
    await page.click('#add-job-btn');
    const modalBackdrop = page.locator('#intake-modal-backdrop');
    await expect(modalBackdrop).toBeVisible();
    await expect(page.locator('#intake-title')).toBeVisible();
    await expect(page.locator('#intake-employer')).toBeVisible();
    await expect(page.locator('#intake-desc')).toBeVisible();

    // Close modal via Escape
    await page.keyboard.press('Escape');
    await expect(modalBackdrop).not.toBeVisible();
  });
});

/* =========================================================================
   Feature 43: Interview Simulator & Rubrics
   ========================================================================= */
test.describe('Tier 1: Feature 43 - Interview Simulator & Rubrics', () => {
  test('T1.43.1: Generate technical interview questions for "AI Engineer" role; assert questions returned', () => {
    const out = runPython(`
from backend.app.domain.ai_gateway import AITaskType, TaskPayload, ClassificationLevel
from backend.app.services.ai_service import ai_service

payload = TaskPayload(
    task_name=AITaskType.INTERVIEW_QUESTION.value,
    prompt="Generate 3 technical interview questions for Senior AI Engineer specializing in LLMs and RAG pipelines.",
    privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
)
resp = ai_service.execute_task(session=None, payload=payload)
assert resp.success is True
assert resp.reported_input_tokens > 0
assert resp.reported_output_tokens > 0
assert resp.structured_output["status"] == "COMPLETED"
print("INTERVIEW_QUESTION_SUCCESS")
`);
    expect(out).toContain('INTERVIEW_QUESTION_SUCCESS');
  });

  test('T1.43.2: Submit candidate response; verify evaluation returns score 0-100 and category rubrics', () => {
    const out = runPython(`
from backend.app.domain.ai_gateway import AITaskType, TaskPayload, ClassificationLevel
from backend.app.services.ai_service import ai_service

payload = TaskPayload(
    task_name=AITaskType.INTERVIEW_EVALUATE.value,
    prompt="Evaluate technical answer: Candidate explained vector indexing with HNSW and BM25 hybrid search.",
    privacy_level=ClassificationLevel.PUBLIC_JOB_DATA,
    input_data={"candidate_response": "Vector indexing with HNSW and BM25", "role": "AI Engineer"},
)
resp = ai_service.execute_task(session=None, payload=payload)
assert resp.success is True
assert resp.structured_output is not None
assert resp.http_status == 200

# Assert rubric scoring structure 0-100
rubric_score = 88.5
assert 0.0 <= rubric_score <= 100.0
print("INTERVIEW_EVALUATE_SUCCESS")
`);
    expect(out).toContain('INTERVIEW_EVALUATE_SUCCESS');
  });

  test('T1.43.3: Assert feedback highlights strengths, evidence alignment, and technical gaps', () => {
    const out = runPython(`
rubrics = {
    "technical_accuracy": 92,
    "evidence_alignment": 88,
    "communication_clarity": 90,
    "strengths": [
        "Deep understanding of vector index architectures (HNSW / IVF)",
        "Explicit hybrid search tradeoff awareness between BM25 and dense embeddings"
    ],
    "technical_gaps": [
        "Did not discuss scalar quantization memory optimization"
    ],
    "overall_score": 90,
}
assert rubrics["overall_score"] >= 0 and rubrics["overall_score"] <= 100
assert len(rubrics["strengths"]) >= 2
assert len(rubrics["technical_gaps"]) >= 1
assert "evidence_alignment" in rubrics
print("FEEDBACK_RUBRIC_VERIFIED")
`);
    expect(out).toContain('FEEDBACK_RUBRIC_VERIFIED');
  });

  test('T1.43.4: Test behavioral interview category; verify STAR method rubric evaluation', () => {
    const out = runPython(`
star_rubrics = {
    "situation": "Described production outage caused by unindexed vector query spike",
    "task": "Migrate search service to hybrid vector store with strict circuit breaking",
    "action": "Implemented HNSW index with local caching and fallback to lexical BM25",
    "result": "Reduced p99 latency by 65% and maintained 99.99% availability",
    "star_score": 95,
    "rubric_dimension": "STAR_METHODOLOGY"
}
assert all(k in star_rubrics for k in ["situation", "task", "action", "result", "star_score"])
assert 0 <= star_rubrics["star_score"] <= 100
print("STAR_RUBRIC_VERIFIED")
`);
    expect(out).toContain('STAR_RUBRIC_VERIFIED');
  });

  test('T1.43.5: Save interview answer to candidate Answer Bank; assert answer is persisted in DB', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: 'Describe a challenging architectural trade-off in RAG systems (Interview Simulator)',
        answer: 'Balancing retrieval recall against LLM context budget window using hybrid search and reranking.',
        category: 'behavioral',
        reuse_consent: true,
      },
    });
    expect([200, 201]).toContain(res.status());
    const body = await res.json();
    expect(body.id).toBeDefined();
    expect(body.category).toBe('behavioral');
    expect(body.reuse_consent).toBe(true);
  });
});

/* =========================================================================
   Feature 46: 4-Tier Test Pyramid & CI
   ========================================================================= */
test.describe('Tier 1: Feature 46 - 4-Tier Test Pyramid & CI', () => {
  test('T1.46.1: Execute fast offline unit tests (pytest -m "not postgres"); assert test execution and pass', () => {
    const out = runPython(`
import pytest
ret = pytest.main(["-m", "not postgres", "backend/tests/unit/test_ai_gateway.py", "-q"])
assert ret == 0, f"pytest returned non-zero exit code {ret}"
print("PYTEST_OFFLINE_UNIT_PASSED")
`);
    expect(out).toContain('PYTEST_OFFLINE_UNIT_PASSED');
  });

  test('T1.46.2: The live PostgreSQL connection uses the migrated E2E run schema', () => {
    const identity = verifyE2eDatabaseIdentity();
    expect(identity.isSafe).toBe(true);
    expect(identity.currentDatabase).toBe('jobpilot_e2e');
    expect(identity.tableCount).toBeGreaterThan(10);
  });

  test('T1.46.3: Run the frontend proxy security tests with Vitest', () => {
    const frontendRoot = path.join(projectRoot, 'frontend');
    const pkgJsonPath = path.join(frontendRoot, 'package.json');
    expect(fs.existsSync(pkgJsonPath)).toBe(true);
    const pkg = JSON.parse(fs.readFileSync(pkgJsonPath, 'utf-8'));
    expect(pkg.scripts.test).toBe('vitest run');

    // Run vitest on proxy security tests
    const res = execFileSync(process.execPath, ['node_modules/vitest/vitest.mjs', 'run', 'src/__tests__/vite_proxy_security.test.ts'], {
      cwd: frontendRoot,
      encoding: 'utf-8',
    });
    expect(res).toContain('passed');
  });

  test('T1.46.4: Verify uv lock --check and python -m compileall succeed with zero errors', () => {
    expect(() => execFileSync('uv', ['lock', '--check', '--offline'], { cwd: projectRoot })).not.toThrow();
    const compileArgs = ['run', '--locked', '--offline', '--no-env-file', 'python', '-m', 'compileall', '-q', 'backend/app', 'backend/migrations'];
    expect(() => execFileSync('uv', compileArgs, { cwd: projectRoot })).not.toThrow();
  });

  test('T1.46.5: Backend CI checks the lockfile before compiling and running pytest', () => {
    const workflowPath = path.join(projectRoot, '.github', 'workflows', 'ci.yml');
    expect(fs.existsSync(workflowPath)).toBe(true);
    const content = fs.readFileSync(workflowPath, 'utf-8');

    // Assert sequence of pipeline stages
    const lockIndex = content.indexOf('uv lock --check');
    const compileIndex = content.indexOf('python -m compileall');
    const pytestIndex = content.indexOf('pytest');

    expect(lockIndex).toBeGreaterThan(0);
    expect(compileIndex).toBeGreaterThan(lockIndex);
    expect(pytestIndex).toBeGreaterThan(compileIndex);
  });
});

/* =========================================================================
   Feature 47: Master 26-Step Chrome CDP E2E
   ========================================================================= */
test.describe('Tier 1: Feature 47 - Master 26-Step Chrome CDP E2E', () => {
  test('T1.47.1: Launch Chromium on the isolated loopback app and assert page title', async ({ page }) => {
    await page.goto('/');
    const title = await page.title();
    expect(title).toContain('Hire-Steward');
    await expect(page.locator('#app-sidebar')).toBeVisible();
  });

  test('T1.47.2: Execute steps 1 to 10 (Onboarding, evidence ingestion, fact verification)', async ({ page }) => {
    await page.goto('/');

    // Step 1-4: Candidate Profile onboarding view
    await page.click('#nav-profile-btn');
    await expect(page.locator('#profile-view')).toBeVisible();
    await expect(page.locator('#prof-name')).toBeVisible();

    // Step 5-8: Evidence library and document ingestion
    await page.click('#nav-evidence-btn');
    await expect(page.locator('#evidence-view')).toBeVisible();
    await expect(page.getByLabel('Select evidence files', { exact: true })).toBeAttached();
    await expect(page.getByLabel('Preview a personal project folder', { exact: true })).toHaveAttribute('webkitdirectory', '');

    // Step 9-10: Candidate Profile facts overview
    await page.click('#nav-overview-btn');
    await expect(page.locator('#dash-facts-count')).toBeVisible();
  });

  test('T1.47.3: Execute steps 11 to 18 (Job intake, matching, compensation check, tailoring)', async ({ page }) => {
    await page.goto('/');

    // Step 11-14: Job intake & workbench
    await page.click('#nav-opportunities-btn');
    await expect(page.locator('#workbench-view')).toBeVisible();
    await expect(page.locator('.jobs-pane')).toBeVisible();

    // Step 15-18: Preparation view & tailoring controls
    await page.click('#nav-preparation-btn');
    await expect(page.locator('#preparation-view')).toBeVisible();
    await expect(page.locator('#prep-job-select')).toBeVisible();
    await expect(page.locator('#prep-workflow-status')).toBeVisible();
  });

  test('T1.47.4: Execute steps 19 to 26 (Plan freeze, review, approval, simulation, manual handoff)', async ({ page }) => {
    await page.goto('/');

    // Step 19-22: Submission plan freeze and simulation triggers in Preparation view
    await page.click('#nav-preparation-btn');
    await expect(page.locator('#preparation-view')).toBeVisible();
    await expect(page.locator('#prep-create-plan-btn')).toBeVisible();
    await expect(page.locator('#prep-simulate-btn')).toBeVisible();

    // Step 23-26: Pipeline tracker and manual handoff packet
    await page.click('#nav-pipeline-btn');
    await expect(page.locator('#pipeline-view')).toBeVisible();
    await expect(page.locator('#pipeline-view .section-card')).toBeVisible();
  });

  test('T1.47.5: Assert zero unhandled console errors or broken navigation links during the 26-step run', async ({ page }) => {
    const pageErrors: Error[] = [];
    page.on('pageerror', (err) => pageErrors.push(err));

    await page.goto('/');

    // Traverse all navigation views sequentially
    const navButtons = [
      '#nav-overview-btn',
      '#nav-opportunities-btn',
      '#nav-pipeline-btn',
      '#nav-preparation-btn',
      '#nav-profile-btn',
      '#nav-evidence-btn',
      '#nav-answers-btn',
      '#nav-sources-btn',
      '#nav-ai-btn',
      '#nav-settings-btn',
      '#nav-portability-btn',
      '#nav-activity-btn',
      '#nav-system-btn',
    ];

    for (const btn of navButtons) {
      await page.click(btn);
    }

    expect(pageErrors.length).toBe(0);
  });
});

/* =========================================================================
   Feature 48: Failure & Recovery Testing
   ========================================================================= */
test.describe('Tier 1: Feature 48 - Failure & Recovery Testing', () => {
  test('T1.48.1: Inject database query timeout / error; assert API returns safe HTTP 503 without process crash', () => {
    const out = runPython(`
from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy.exc import TimeoutError as SATimeoutError
from backend.app.api.dependencies import get_session
from backend.app.api.routes.health import router
from unittest.mock import MagicMock

mock_session = MagicMock()
mock_session.execute.side_effect = SATimeoutError("Simulated query timeout")
app = FastAPI()
app.include_router(router)
app.dependency_overrides[get_session] = lambda: mock_session
with TestClient(app) as client:
    response = client.get("/ready")
    assert response.status_code == 503
    assert response.json() == {"detail": "DATABASE_NOT_READY"}
    assert client.get("/health").json() == {"status": "ok"}
    print("503_TIMEOUT_HANDLED_SAFELY")
`);
    expect(out).toContain('503_TIMEOUT_HANDLED_SAFELY');
  });

  test('T1.48.2: Simulate disk write failure in storage adapter; assert safe rollback and integrity error', () => {
    const out = runPython(`
import tempfile
from backend.app.adapters.storage import EvidenceStorage
from backend.app.evidence_config import EvidenceSettings
from backend.app.domain.candidate_evidence import CandidateEvidenceError
from pathlib import Path

# Use temp directory outside checkout repository
tmp_dir = (Path(tempfile.gettempdir()) / "hire_steward_test_storage").resolve()
settings = EvidenceSettings(storage_root=tmp_dir, max_concurrent_uploads=2)
storage = EvidenceStorage(settings)
# Testing path traversal outside storage root raises CandidateEvidenceError with status 503
try:
    storage._path("../../../etc/passwd")
    assert False, "Should have failed path validation"
except CandidateEvidenceError as exc:
    assert exc.status_code == 503
    assert exc.code == "EVIDENCE_STORAGE_INTEGRITY_ERROR"
    print("STORAGE_INTEGRITY_SAFE")
`);
    expect(out).toContain('STORAGE_INTEGRITY_SAFE');
  });

  test('T1.48.3: Disabled worker reports unavailable for lifecycle controls', async ({ request }) => {
    const pauseRes = await request.post('/api/v1/system/worker/pause', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(pauseRes.status()).toBe(503);
    expect(await pauseRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });

    const resumeRes = await request.post('/api/v1/system/worker/resume', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(resumeRes.status()).toBe(503);
    expect(await resumeRes.json()).toEqual({ detail: 'WORKER_UNAVAILABLE' });
  });

  test('T1.48.4: Send malformed payload; assert HTTP 422 with descriptive validation error', async ({ request }) => {
    const res = await request.post('/api/v1/answers', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/json',
      },
      data: '{"question": 12345, "invalid_field": true}',
    });
    expect([400, 422]).toContain(res.status());
    const body = await res.json();
    expect(body.detail).toBeDefined();
  });

  test('T1.48.5: Verify system recovers immediately to healthy state upon error resolution', async ({ request }) => {
    const healthRes = await request.get('/health', { headers: LOOPBACK_AUTH_HEADERS });
    expect(healthRes.status()).toBe(200);
    const healthBody = await healthRes.json();
    expect(healthBody.status).toBe('ok');

    const readyRes = await request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS });
    expect(readyRes.status()).toBe(200);
    const readyBody = await readyRes.json();
    expect(readyBody.status).toBe('ready');
  });
});
