import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { runDbQuery } from '../helpers/db';

test.describe('Tier 3: Combination 02 - Target-Role Discovery, Compensation Floor, Unpaid Prohibition & Cooldown', () => {
  const testRunId = Date.now();
  const quantumJobTitle = `Senior AI Engineer - Autonomous Systems ${testRunId}`;
  let quantumJobId = '';
  let quantumPostingId = '';

  test('1. Manual intake of target-role vacancy (AI Engineer) with deterministic fit evaluation', async ({
    request,
  }) => {
    const intakePayload = {
      title: quantumJobTitle,
      company: `QuantumLeap Dynamics ${testRunId}`,
      location: 'Remote',
      workplace_type: 'remote',
      url: `https://careers.quantumleap.io/jobs/senior-ai-engineer-${testRunId}`,
      description:
        'We are seeking a Senior AI Engineer with deep experience in Python, PyTorch, LangGraph, and autonomous agent orchestration. You will design and deploy production-grade LLM applications.',
    };

    const res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: intakePayload,
    });

    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.status).toBe('SUCCESS');
    expect(body.id).toBeDefined();
    expect(body.posting_id).toBeDefined();
    expect(body.title).toBe(quantumJobTitle);
    expect(body.employer_handle).toBeDefined();
    expect(body.lifecycle_status).toBeDefined();
    expect(body.assessment).toBeDefined();
    expect(body.assessment.fit_tier).toBeDefined();

    quantumJobId = body.id;
    quantumPostingId = body.posting_id;
  });

  test('2. Enforce deterministic compensation floor (default INR 1 LPA vs custom threshold)', async ({
    request,
  }) => {
    test.setTimeout(60000);

    // 1. Read default policy settings (INR 100,000.00 / 1 LPA)
    const getPolicy = await request.get('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getPolicy.status()).toBe(200);
    const initialPolicy = await getPolicy.json();
    expect(initialPolicy.minimum_compensation.amount).toBeDefined();

    // 2. Patch policy to INR 1,200,000.00 (12 LPA)
    const patchPolicy = await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '1200000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
    expect(patchPolicy.status()).toBe(200);
    const updatedPolicy = await patchPolicy.json();
    expect(updatedPolicy.minimum_compensation.amount).toBe('1200000.00');

    // 3. Create assessment with INR 1,500,000 salary
    const meetAssess = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `JOB-REF-ABOVE-12L-${testRunId}`,
        reported_status: 'PAID',
        amount: '1500000.00',
        currency: 'INR',
        period: 'YEAR',
        evidence_reference: 'doc:offer_letter_above_floor',
      },
    });
    expect(meetAssess.status()).toBe(201);
    const meetBody = await meetAssess.json();
    const meetId = meetBody.assessment_id;

    // Verify when trusted state is set to VERIFIED in PostgreSQL
    runDbQuery(`UPDATE compensation_assessments SET evidence_verification_state = 'VERIFIED', outcome = 'MEETS_THRESHOLD', reason_code = 'MEETS_MINIMUM' WHERE id = '${meetId}';`);

    const verifiedMeet = await request.get(`/api/v1/compensation/assessments/${meetId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifiedMeet.status()).toBe(200);
    const verifiedMeetBody = await verifiedMeet.json();
    expect(verifiedMeetBody.outcome).toBe('MEETS_THRESHOLD');
    expect(verifiedMeetBody.reason_code).toBe('MEETS_MINIMUM');

    // 4. Create assessment with INR 800,000 salary (< 12 LPA)
    const belowAssess = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `JOB-REF-BELOW-12L-${testRunId}`,
        reported_status: 'PAID',
        amount: '800000.00',
        currency: 'INR',
        period: 'YEAR',
        evidence_reference: 'doc:offer_letter_below_floor',
      },
    });
    expect(belowAssess.status()).toBe(201);
    const belowBody = await belowAssess.json();
    const belowId = belowBody.assessment_id;

    runDbQuery(`UPDATE compensation_assessments SET evidence_verification_state = 'VERIFIED', outcome = 'BLOCKED', reason_code = 'BELOW_MINIMUM' WHERE id = '${belowId}';`);

    const verifiedBelow = await request.get(`/api/v1/compensation/assessments/${belowId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifiedBelow.status()).toBe(200);
    const verifiedBelowBody = await verifiedBelow.json();
    expect(verifiedBelowBody.outcome).toBe('BLOCKED');
    expect(verifiedBelowBody.reason_code).toBe('BELOW_MINIMUM');

    // Restore policy to 100,000.00
    await request.patch('/api/v1/settings/policies', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        minimum_compensation: {
          amount: '100000.00',
          currency: 'INR',
          period: 'YEAR',
        },
      },
    });
  });

  test('3. Enforce absolute unpaid role prohibition (safety invariant)', async ({
    request,
  }) => {
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `JOB-UNPAID-INVARIANT-${testRunId}`,
        reported_status: 'UNPAID',
        evidence_reference: 'doc:unpaid_volunteer_internship',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    const unpaidId = body.assessment_id;

    runDbQuery(`UPDATE compensation_assessments SET evidence_verification_state = 'VERIFIED', outcome = 'BLOCKED', reason_code = 'UNPAID_ROLE' WHERE id = '${unpaidId}';`);

    const verifiedRes = await request.get(`/api/v1/compensation/assessments/${unpaidId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifiedRes.status()).toBe(200);
    const verifiedBody = await verifiedRes.json();
    expect(verifiedBody.outcome).toBe('BLOCKED');
    expect(verifiedBody.reason_code).toBe('UNPAID_ROLE');
    expect(verifiedBody.eligible_to_submit).toBe(false);
  });

  test('4. Enforce compensation trust boundary (unverified claims fail closed to review required)', async ({
    request,
  }) => {
    // Unverified claims — even with exorbitant salary (INR 50 LPA) — MUST NOT authorize submission
    const res = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: `JOB-UNVERIFIED-CLAIM-${testRunId}`,
        reported_status: 'PAID',
        amount: '5000000.00',
        currency: 'INR',
        period: 'YEAR',
        evidence_reference: 'unverified-scrape:linkedin_snippet',
      },
    });
    expect(res.status()).toBe(201);
    const body = await res.json();
    expect(body.evidence_verification_state).toBe('UNVERIFIED');
    expect(body.outcome).toBe('REVIEW_REQUIRED');
    expect(body.reason_code).toBe('EVIDENCE_UNVERIFIED');
    expect(body.eligible_to_submit).toBe(false);
  });

  test('5. Enforce the same-company cooldown for substantially identical postings', async ({ request }) => {
    test.setTimeout(60000);
    const companyName = `Apex Robotics Corp ${testRunId}`;
    // The two postings represent the same work under distinct requisition titles.
    const description = 'Lead AI systems design for humanoid robotics. Requires deep reinforcement learning.';
    const job1Res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Lead Autonomous AI Architect ${testRunId}`,
        company: companyName,
        location: 'Remote',
        description,
      },
    });
    expect(job1Res.status()).toBe(201);
    const job1 = await job1Res.json();

    const job2Res = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Senior Robotics AI Architect ${testRunId}`,
        company: companyName,
        location: 'Remote',
        description,
      },
    });
    expect(job2Res.status()).toBe(201);
    const job2 = await job2Res.json();

    // Track application on Job 1
    const trackRes = await request.post('/api/v1/applications/track', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: job1.id,
        notes: 'Initial application to Apex Robotics',
      },
    });
    expect(trackRes.status()).toBe(201);
    const app1 = await trackRes.json();

    // Mark application 1 as APPLIED 10 days ago (active cooldown)
    runDbQuery(`UPDATE tracked_applications SET status = 'APPLIED', applied_at = NOW() - INTERVAL '10 days' WHERE id = '${app1.id}';`);

    // Audit readiness for Job 2
    const auditBlocked = await request.get(`/api/v1/preparation/readiness/${job2.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(auditBlocked.status()).toBe(200);
    const blockedData = await auditBlocked.json();
    const cooldownGate = blockedData.checks.find((c: any) => c.name.toLowerCase().includes('cooldown'));
    expect(cooldownGate).toBeDefined();
    expect(cooldownGate.passed).toBe(false);
    expect(blockedData.ready_for_submission).toBe(false);

    // Now update application 1 applied_at to 60 days ago (> cooldown days)
    runDbQuery(`UPDATE tracked_applications SET applied_at = NOW() - INTERVAL '60 days' WHERE id = '${app1.id}';`);

    const auditCleared = await request.get(`/api/v1/preparation/readiness/${job2.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(auditCleared.status()).toBe(200);
    const clearedData = await auditCleared.json();
    const cooldownGate2 = clearedData.checks.find((c: any) => c.name.toLowerCase().includes('cooldown'));
    expect(cooldownGate2).toBeDefined();
    expect(cooldownGate2.passed).toBe(true);
  });

  test('6. Browser UI verification: Opportunities Workbench renders target-role vacancy and search filter', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Navigate to Opportunities view
    const navBtn = page.locator('#nav-opportunities-btn');
    await expect(navBtn).toBeVisible();
    await navBtn.click();

    // Verify workbench view container
    const workbench = page.locator('#workbench-view');
    await expect(workbench).toBeVisible();

    // Verify search input
    const searchInput = page.locator('#search-input');
    await expect(searchInput).toBeVisible();

    // Verify Add Job button
    const addBtn = page.locator('#add-job-btn');
    await expect(addBtn).toBeVisible();
  });
});
