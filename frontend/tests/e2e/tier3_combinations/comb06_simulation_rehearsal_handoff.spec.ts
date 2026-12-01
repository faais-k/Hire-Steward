import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { reviewFrozenPlan, seedTrustedPostingCompensation } from '../helpers/approval';

test.describe('Tier 3: Combination 06 - 4-Gate Simulation Replay Invalidation, Simulated ATS Rehearsal & Manual Handoff Packet', () => {
  test.describe.configure({ mode: 'serial' });
  let samplePostingId = '';
  let sampleAppId = '';
  let frozenPlanId = '';
  let frozenPlanHash = '';

  test.beforeAll(async ({ request }, workerInfo) => {
    // 1. Ingest target job posting
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Lead Systems Reliability Architect ${Date.now()}`,
        company: `HyperScale Distributed Systems ${workerInfo.workerIndex}`,
        location: 'Remote',
        description: 'Verify 4-gate safety boundaries, ATS simulation rehearsals, and zero-egress manual handoff packets.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const body = await intakeRes.json();
    samplePostingId = body.id;

    // 2. Track application in pipeline
    const trackRes = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        notes: 'Target lead SRE role for 4-gate simulation testing',
      },
    });
    expect(trackRes.status()).toBe(201);
    const trackBody = await trackRes.json();
    sampleAppId = trackBody.id;

    seedTrustedPostingCompensation(samplePostingId, 3_000_000);

    // 4. Freeze submission plan
    const resume = `# Lead SRE Resume\n\nExperience: 10 years distributed reliability and failover.\nSkills: Linux, Docker, PostgreSQL, Raft.`;
    const coverLetter = `# Cover Letter\n\nDear Team,\n\nI am thrilled to submit my qualifications for the Lead Systems Reliability Architect role.`;

    const planRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        resume_text: resume,
        cover_letter_text: coverLetter,
      },
    });
    expect(planRes.status()).toBe(200);
    const planBody = await planRes.json();
    frozenPlanId = planBody.plan_id;
    frozenPlanHash = planBody.plan_hash;
  });

  test('1. 4-gate verification blocks simulation when explicit candidate approval is missing', async ({
    request,
  }) => {
    expect(samplePostingId).toBeDefined();
    expect(frozenPlanId).toBeDefined();

    // Simulation without candidate approval fails
    const simRes = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        plan_id: frozenPlanId,
      },
    });
    expect(simRes.status()).toBe(422);
    const simErr = await simRes.json();
    expect(simErr.detail).toContain('USER_REVIEW_REQUIRED');
  });

  test('2. Explicit candidate approval unlocks simulated ATS dispatch rehearsal (SUCCESS mode)', async ({
    request,
  }) => {
    await reviewFrozenPlan(request, frozenPlanId, frozenPlanHash);
    const approveRes = await request.post(`/api/v1/preparation/plan/${frozenPlanId}/approve`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    expect(approveRes.status()).toBe(200);
    const approval = await approveRes.json();
    expect(approval.approval_state).toBe('APPROVED');
    expect(approval.review_state).toBe('USER_REVIEWED');

    // 2. Dispatch simulated ATS rehearsal in SUCCESS mode
    const simRes = await request.post(`/api/v1/applications/${sampleAppId}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        plan_id: frozenPlanId,
        mode: 'SUCCESS',
      },
    });
    expect(simRes.status()).toBe(200);
    const simBody = await simRes.json();

    expect(simBody.is_simulation).toBe(true);
    expect(simBody.success).toBe(true);
    expect(simBody.outcome).toBe('SUCCESS');
    expect(simBody.receipt_id).toBeDefined();
    expect(simBody.attempt_id).toBeDefined();
    expect(simBody.plan_sha256).toBeDefined();
  });

  test('3. Idempotent simulation replay returns cached receipt without duplicate execution', async ({
    request,
  }) => {
    const fixedIdempotencyKey = `idem_key_${Date.now()}`;

    // First attempt with idempotency key
    const firstRes = await request.post(`/api/v1/applications/${sampleAppId}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        plan_id: frozenPlanId,
        mode: 'SUCCESS',
        idempotency_key: fixedIdempotencyKey,
      },
    });
    expect(firstRes.status()).toBe(200);
    const firstBody = await firstRes.json();
    expect(firstBody.is_idempotent_replay).toBe(false);

    // Replay attempt with same idempotency key
    const replayRes = await request.post(`/api/v1/applications/${sampleAppId}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        plan_id: frozenPlanId,
        mode: 'SUCCESS',
        idempotency_key: fixedIdempotencyKey,
      },
    });
    expect(replayRes.status()).toBe(200);
    const replayBody = await replayRes.json();
    expect(replayBody.is_idempotent_replay).toBe(true);
    expect(replayBody.attempt_id).toBe(firstBody.attempt_id);
    expect(replayBody.receipt_id).toBe(firstBody.receipt_id);
  });

  test('4. Rehearsal simulates upstream failure modes (PORTAL_RATE_LIMIT)', async ({
    request,
  }) => {
    // Ingest a separate posting & plan to test error simulation mode (clean slate without prior SUCCESS)
    const errIntake = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Error Simulation Test Job ${Date.now()}`,
        company: `ErrorSim Systems ${test.info().workerIndex}`,
        location: 'Remote',
        description: 'Testing error simulation modes without previous successful dispatch records.',
      },
    });
    expect(errIntake.status()).toBe(201);
    const errPosting = await errIntake.json();

    const errAppRes = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { job_posting_id: errPosting.id },
    });
    expect(errAppRes.status()).toBe(201);
    const errApp = await errAppRes.json();

    seedTrustedPostingCompensation(errPosting.id, 2_000_000);

    const errPlanRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: errPosting.id,
        resume_text: '# Error Test Resume\n\nSkills: Test.',
        cover_letter_text: '# Error Test Cover Letter\n\nContent.',
      },
    });
    expect(errPlanRes.status()).toBe(200);
    const errPlan = await errPlanRes.json();
    await reviewFrozenPlan(request, errPlan.plan_id, errPlan.plan_hash);
    const appApproveRes = await request.post(`/api/v1/preparation/plan/${errPlan.plan_id}/approve`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    expect(appApproveRes.status()).toBe(200);

    const failRes = await request.post(`/api/v1/applications/${errApp.id}/simulate-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        plan_id: errPlan.plan_id,
        mode: 'PORTAL_RATE_LIMIT',
      },
    });
    expect(failRes.status()).toBe(200);
    const failBody = await failRes.json();
    expect(failBody.success).toBe(false);
    expect(failBody.error_code).toBe('RATE_LIMIT_EXCEEDED');

    // Verify attempt history persists the failure record
    const attemptsRes = await request.get(`/api/v1/applications/${errApp.id}/attempts`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(attemptsRes.status()).toBe(200);
    const attempts = await attemptsRes.json();
    expect(Array.isArray(attempts)).toBe(true);
    const rateLimitAttempt = attempts.find((a: any) => a.simulation_mode === 'PORTAL_RATE_LIMIT');
    expect(rateLimitAttempt).toBeDefined();
    expect(rateLimitAttempt.error_code).toBe('RATE_LIMIT_EXCEEDED');
  });

  test('5. Assemble full manual handoff packet with verified materials and instructions', async ({
    page,
    request,
  }) => {
    const handoffRes = await request.get(`/api/v1/applications/${sampleAppId}/handoff`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(handoffRes.status()).toBe(200);
    const handoff = await handoffRes.json();

    expect(handoff.application_id).toBe(sampleAppId);
    expect(handoff.job_title).toBeDefined();
    expect(handoff.employer_handle).toBeDefined();
    expect(handoff.resume_markdown).toBeDefined();
    expect(handoff.cover_letter_markdown).toBeDefined();
    expect(handoff.material_status).toBe('VERIFIED_APPROVED');
    expect(handoff.review_required).toBe(false);
    expect(handoff.instructions).toContain('Materials reviewed');

    await page.goto('/workbench');
    await page.locator('#nav-pipeline-btn').click();
    await page.locator(`#pipeline-handoff-btn-${sampleAppId}`).click();
    const modal = page.locator('#manual-handoff-modal');
    await expect(modal.getByText('Current eligibility and candidate approval verified.', { exact: false })).toBeVisible();
    await expect(modal.getByText(handoff.instructions, { exact: true })).toBeVisible();
    await expect(modal.locator('pre')).toContainText('Lead SRE Resume');

    const downloadPromise = page.waitForEvent('download');
    await modal.getByRole('button', { name: /Download JSON/ }).click();
    const download = await downloadPromise;
    const stream = await download.createReadStream();
    if (!stream) throw new Error('The handoff download could not be read.');
    const chunks: Buffer[] = [];
    for await (const chunk of stream) chunks.push(Buffer.from(chunk));
    expect(JSON.parse(Buffer.concat(chunks).toString('utf8'))).toEqual(handoff);
  });

  test('6. Browser UI verification: Application Pipeline view displays stages and controls', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Open Pipeline view
    const pipelineNavBtn = page.locator('#nav-pipeline-btn');
    await expect(pipelineNavBtn).toBeVisible();
    await pipelineNavBtn.click();

    // Verify Pipeline view container and filter controls
    const pipelineView = page.locator('#pipeline-view');
    await expect(pipelineView).toBeVisible();
    await expect(page.locator('text=Application Pipeline')).toBeVisible();
  });
});
