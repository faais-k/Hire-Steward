import { test, expect, type APIRequestContext } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { reviewFrozenPlan, seedTrustedPostingCompensation } from '../helpers/approval';

async function createFreshTrackedApp(request: APIRequestContext) {
  const runId = `${Date.now()}-${Math.random().toString(36).substring(2, 7)}`;
  const intakeRes = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      title: `AI Engineer ${runId}`,
      description: `Build machine learning systems and Python services. Run: ${runId}`,
      company: `Corp ${runId}`,
    },
  });
  await expect(intakeRes).toBeOK();
  const job = await intakeRes.json();
  const trackRes = await request.post('/api/v1/applications', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      job_posting_id: job.id,
    },
  });
  await expect(trackRes).toBeOK();
  const app = await trackRes.json();
  return { job, app };
}

test.describe('Feature 37: Decoupled Approval Workflow Boundaries', () => {
  test('T2.37.1: Attempt to approve with non-existent plan ID returns 404', async ({ request }) => {
    const res = await request.post(
      '/api/v1/applications/00000000-0000-0000-0000-000000000000/plans/00000000-0000-0000-0000-000000000000/approve',
      {
        headers: LOOPBACK_AUTH_HEADERS,
      }
    );
    expect(res.status()).toBe(404);
  });

  test('T2.37.2: Mark application reviewed sets reviewed timestamp without granting submission approval', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const reviewRes = await request.post(`/api/v1/applications/${app.id}/mark-reviewed`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    await expect(reviewRes).toBeOK();
    const reviewedApp = await reviewRes.json();
    expect(reviewedApp.reviewed_at).toBeDefined();
    expect(reviewedApp.review_approval_state).not.toBe('APPROVED');
  });

  test('T2.37.3: Decoupled approval: Plan creation requires explicit user review before approval', async ({ request }) => {
    const { job, app } = await createFreshTrackedApp(request);
    const planRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { job_posting_id: job.id, resume_text: '# Candidate resume', cover_letter_text: '# Candidate cover letter' },
    });
    await expect(planRes).toBeOK();
    const plan = await planRes.json();
    const approvePath = `/api/v1/applications/${app.id}/plans/${plan.plan_id}/approve`;
    const unreviewed = await request.post(approvePath, { headers: LOOPBACK_AUTH_HEADERS });
    expect(unreviewed.status()).toBe(422);
    expect((await unreviewed.json()).detail).toBe('USER_REVIEW_REQUIRED');

    await reviewFrozenPlan(request, plan.plan_id, plan.plan_hash);
    const unsupported = await request.post(approvePath, { headers: LOOPBACK_AUTH_HEADERS });
    expect(unsupported.status()).toBe(409);
    expect((await unsupported.json()).detail).toMatch(/^COMPENSATION_/);
  });

  test('T2.37.4: Application detail reflects decoupled review and approval state', async ({ request }) => {
    const { app } = await createFreshTrackedApp(request);
    const detailRes = await request.get(`/api/v1/applications/${app.id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(detailRes.status()).toBe(200);
    const detail = await detailRes.json();
    expect(detail.review_approval_state).toBeDefined();
  });

  test('T2.37.5: Workbench review precedes approval and re-approval is idempotent', async ({ page, request }) => {
    const { job, app } = await createFreshTrackedApp(request);
    seedTrustedPostingCompensation(job.id, 3_200_000);

    await page.goto('/workbench');
    await page.locator('#nav-preparation-btn').click();
    await page.locator('#prep-job-select').selectOption(job.id);
    await page.locator('#prep-resume-editor').fill('# Browser reviewed resume');
    await page.locator('#prep-cover-editor').fill('# Browser reviewed cover letter');

    const frozenResponse = page.waitForResponse((response) => response.url().endsWith('/preparation/plan') && response.request().method() === 'POST');
    await page.locator('#prep-create-plan-btn').click();
    const frozen = await (await frozenResponse).json();
    const review = page.locator('#prep-review-btn');
    const approve = page.locator('#prep-approve-btn');
    const simulate = page.locator('#prep-simulate-btn');
    await expect(review).toBeEnabled();
    await expect(approve).toBeDisabled();
    await expect(simulate).toBeDisabled();

    const reviewedResponse = page.waitForResponse((response) => response.url().endsWith(`/plan/${frozen.plan_id}/review`));
    await review.click();
    const reviewed = await reviewedResponse;
    expect(reviewed.request().postDataJSON()).toEqual({ packet_sha256: frozen.plan_hash });
    expect((await reviewed.json()).approval_state).toBe('REVIEW_REQUIRED');
    await expect(page.locator('#prep-stage-badge')).toHaveText('REVIEWED');
    await expect(approve).toBeEnabled();
    await expect(simulate).toBeDisabled();

    await approve.click();
    await expect(page.locator('#prep-stage-badge')).toHaveText('APPROVED');
    await expect(simulate).toBeEnabled();

    const appPath = `/api/v1/applications/${app.id}`;
    const approved = await (await request.get(appPath)).json();
    const repeated = await request.post(`${appPath}/plans/${frozen.plan_id}/approve`, { headers: LOOPBACK_AUTH_HEADERS });
    await expect(repeated).toBeOK();
    expect((await repeated.json()).approval_state).toBe('APPROVED');
    expect((await (await request.get(appPath)).json()).version).toBe(approved.version);
  });
});
