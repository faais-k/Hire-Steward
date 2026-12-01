import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { reviewFrozenPlan, seedTrustedPostingCompensation } from '../helpers/approval';

test.describe('Tier 3: Combination 05 - Answer Bank Consent, Submission Plan Freeze & Decoupled Approval', () => {
  test.describe.configure({ mode: 'serial' });
  let samplePostingId = '';
  let frozenPlanId = '';
  let frozenPlanHash = '';

  test.beforeAll(async ({ request }, workerInfo) => {
    // 1. Ingest target job posting
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Principal SRE - Zero-Trust Systems ${Date.now()}`,
        company: `Apex Resilience Systems ${workerInfo.workerIndex}`,
        location: 'Remote',
        description: 'Leading zero-trust architecture, automated failover drills, and state machine verification.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const body = await intakeRes.json();
    samplePostingId = body.id;

    seedTrustedPostingCompensation(samplePostingId, 2_500_000);
  });

  test('1. Answer Bank items without consent are never auto-reused in application answers', async ({
    request,
  }) => {
    const unconsentedQ = `What is your confidential failover strategy? ${Date.now()}`;
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: unconsentedQ,
        answer: 'Multi-region synchronous active-active replication with raft quorum.',
        category: 'technical',
        reuse_consent: false,
      },
    });
    expect(createRes.status()).toBe(201);
    const answer = await createRes.json();
    expect(answer.reuse_consent).toBe(false);

    // Consent-only list query must exclude it
    const listRes = await request.get('/api/v1/answers?consent_only=true', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(listRes.status()).toBe(200);
    const consentedList = await listRes.json();
    const found = consentedList.find((a: any) => a.id === answer.id);
    expect(found).toBeUndefined();

    // Querying AI answer-question does not grant pre-approval from answer bank
    const askRes = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: unconsentedQ,
        category: 'technical',
      },
    });
    expect(askRes.status()).toBe(200);
    const askBody = await askRes.json();
    expect(askBody.source).not.toBe('ANSWER_BANK');
  });

  test('2. Consented Answer Bank items are reusable and consent can be permanently revoked', async ({
    request,
  }) => {
    const consentedQ = `How do you manage database connections in production? ${Date.now()}`;
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: consentedQ,
        answer: 'We utilize connection pooling with PgBouncer and circuit breaker timeouts.',
        category: 'technical',
        reuse_consent: true,
      },
    });
    expect(createRes.status()).toBe(201);
    const item = await createRes.json();
    expect(item.reuse_consent).toBe(true);

    // Querying AI answer-question matches and returns Answer Bank
    const askRes = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: consentedQ,
        category: 'technical',
      },
    });
    expect(askRes.status()).toBe(200);
    const askBody = await askRes.json();
    expect(askBody.source).toBe('ANSWER_BANK');
    expect(askBody.is_pre_approved).toBe(true);

    // Revoke consent permanently
    const revokeRes = await request.patch(`/api/v1/answers/${item.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        is_revoked: true,
        reuse_consent: false,
      },
    });
    expect(revokeRes.status()).toBe(200);
    const revokedItem = await revokeRes.json();
    expect(revokedItem.is_revoked).toBe(true);

    // After revocation, answer bank matching no longer reuses it
    const askAgainRes = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: consentedQ,
        category: 'technical',
      },
    });
    expect(askAgainRes.status()).toBe(200);
    const askAgainBody = await askAgainRes.json();
    expect(askAgainBody.source).not.toBe('ANSWER_BANK');
  });

  test('3. Freezing a submission plan computes SHA-256 hashes and requires candidate review', async ({
    request,
  }) => {
    expect(samplePostingId).toBeDefined();

    const resumeMarkdown = `# Candidate Resume\n\nExperience: Staff SRE at ScaleCorp.\nSkills: PostgreSQL, Distributed Systems, Linux, Docker.`;
    const coverLetterMarkdown = `# Cover Letter\n\nDear Hiring Team,\n\nI am excited to apply for the Principal SRE position.`;

    const planRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        resume_text: resumeMarkdown,
        cover_letter_text: coverLetterMarkdown,
      },
    });
    expect(planRes.status()).toBe(200);
    const plan = await planRes.json();

    expect(plan.plan_id).toBeDefined();
    expect(plan.plan_hash).toBeDefined();
    expect(typeof plan.plan_hash).toBe('string');
    expect(plan.plan_hash.length).toBe(64); // SHA-256 hex string
    frozenPlanId = plan.plan_id;
    frozenPlanHash = plan.plan_hash;

    // Invariant: Unapproved plan CANNOT proceed to simulation dispatch
    const simRes = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        plan_id: frozenPlanId,
      },
    });
    // Expected: 422 SimulationPolicyError (approval required)
    expect(simRes.status()).toBe(422);
    const simErr = await simRes.json();
    expect(simErr.detail).toContain('USER_REVIEW_REQUIRED');
  });

  test('4. Decoupled explicit approval transitions plan to APPROVED and unlocks simulation dispatch', async ({
    request,
  }) => {
    expect(frozenPlanId).toBeTruthy();

    await reviewFrozenPlan(request, frozenPlanId, frozenPlanHash);
    const reviewedOnly = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { job_posting_id: samplePostingId, plan_id: frozenPlanId },
    });
    expect(reviewedOnly.status()).toBe(422);
    expect((await reviewedOnly.json()).detail).toContain('USER_REVIEW_REQUIRED');

    const approveRes = await request.post(`/api/v1/preparation/plan/${frozenPlanId}/approve`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    if (approveRes.status() !== 200) {
      console.log('Approve failed:', approveRes.status(), await approveRes.text());
    }
    expect(approveRes.status()).toBe(200);
    const approval = await approveRes.json();

    expect(approval.plan_id).toBe(frozenPlanId);
    expect(approval.review_state).toBe('USER_REVIEWED');
    expect(approval.approval_state).toBe('APPROVED');
    expect(approval.packet_hash).toBeDefined();

    // Now simulation dispatch succeeds
    const simRes = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        plan_id: frozenPlanId,
      },
    });
    expect(simRes.status()).toBe(200);
    const simBody = await simRes.json();
    expect(simBody.dry_run).toBe(true);
    expect(simBody.receipt).toBeDefined();
    expect(simBody.status).toBe('SIMULATED_SUCCESS');
  });

  test('5. Modifying materials invalidates prior approval (Tamper/Drift Prevention)', async ({
    request,
  }) => {
    expect(samplePostingId).toBeDefined();

    // Mutate resume content by creating a revised plan
    const mutatedResume = `# Candidate Resume (Altered)\n\nAdded claim without re-verification.`;
    const coverLetter = `# Cover Letter\n\nOriginal letter.`;

    const planRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        resume_text: mutatedResume,
        cover_letter_text: coverLetter,
      },
    });
    expect(planRes.status()).toBe(200);
    const mutatedPlan = await planRes.json();
    expect(mutatedPlan.plan_id).not.toBe(frozenPlanId);

    // Attempting simulation on this altered plan without explicit re-approval must fail
    const simRes = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: samplePostingId,
        plan_id: mutatedPlan.plan_id,
      },
    });
    expect(simRes.status()).toBe(422);
    const err = await simRes.json();
    expect(err.detail).toContain('USER_REVIEW_REQUIRED');
  });

  test('6. Browser UI verification: Answers view renders Q&A inputs and Preparation view reflects workflow stages', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Open Answers view
    const answersNavBtn = page.locator('#nav-answers-btn');
    await expect(answersNavBtn).toBeVisible();
    await answersNavBtn.click();

    // Verify Answers view elements
    const answersView = page.locator('#answers-view');
    await expect(answersView).toBeVisible();
    await expect(page.locator('#answer-question')).toBeVisible();
    await expect(page.locator('#answer-text')).toBeVisible();

    // Open Preparation view
    const prepNavBtn = page.locator('#nav-preparation-btn');
    await expect(prepNavBtn).toBeVisible();
    await prepNavBtn.click();

    // Verify Preparation view workflow status and action buttons
    await expect(page.locator('#prep-workflow-status')).toBeVisible();
    await expect(page.locator('#prep-create-plan-btn')).toBeVisible();
    await expect(page.locator('#prep-approve-btn')).toBeVisible();
    await expect(page.locator('#prep-review-btn')).toBeVisible();
    await expect(page.locator('#prep-simulate-btn')).toBeVisible();
  });
});
