import { attachSyntheticFactSource } from '../helpers/evidence';
import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 4: Journey 03 - Full Interview Preparation Flow (RAG Questions, Rubrics & Answer Bank)', () => {
  let seededFactId = '';
  let samplePostingId = '';
  let createdAnswerId = '';
  const testRunId = Date.now();
  const technicalQuestion = `Explain your experience optimizing multi-GPU distributed training and inference? (Run: ${testRunId})`;

  test.beforeAll(async ({ request }) => {
    // 1. Seed candidate profile with AI Systems expertise
    const profile = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        name: 'Alex Vance',
        email: `interview.${testRunId}@example.invalid`,
        headline: 'Distributed Systems & LLM Infrastructure Specialist',
        summary: 'Architecting high-throughput GPU clusters and distributed deep learning workflows with PyTorch and CUDA.',
        skills: [
          { name: 'PyTorch', category: 'Frameworks' },
          { name: 'Distributed Training', category: 'Architecture' },
          { name: 'CUDA', category: 'High-Performance Computing' },
        ],
      },
    });
    expect(profile.status()).toBe(200);
    expect((await profile.json()).headline).toBe('Distributed Systems & LLM Infrastructure Specialist');

    // 2. Seed verified Candidate Fact to support interview evidence retrieval
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: {
          name: 'Distributed Training',
        },
      },
    });
    expect(factRes.status()).toBe(201);
    const factBody = await factRes.json();
    seededFactId = factBody.fact_id;

    await attachSyntheticFactSource(request, seededFactId, JSON.stringify(factBody.value));
    const verification = await request.post(`/api/v1/facts/${seededFactId}/verify`, { headers: LOOPBACK_AUTH_HEADERS });
    expect(verification.status()).toBe(200);
    expect((await verification.json()).verification_state).toBe('USER_VERIFIED');

    // 3. Ingest target AI Engineer job posting
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Staff AI Infrastructure Engineer - Deep Learning ${testRunId}`,
        company: 'NeuralCore Systems',
        location: 'Remote',
        description: 'Seeking Staff AI Infrastructure Engineer with strong background in distributed training, CUDA kernel optimization, and high-performance inference serving.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const intakeBody = await intakeRes.json();
    samplePostingId = intakeBody.id;
  });

  test('1. Generate technical interview response using Candidate Truth RAG', async ({
    request,
  }) => {
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: technicalQuestion,
        category: 'technical',
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();

    // Verify evidence-grounded response
    expect(body.question).toBe(technicalQuestion);
    expect(body.answer).toBeDefined();
    expect(body.answer.length).toBeGreaterThan(10);
    expect(typeof body.confidence).toBe('number');
    expect(body.confidence).toBeGreaterThan(0.0);
    expect(Array.isArray(body.fact_ids)).toBe(true);

    // Security check: Zero secrets in generated output
    expect(body.answer).not.toContain('sk-');
    expect(body.answer).not.toContain('gsk_');
  });

  test('2. Behavioral interview question synthesis flags evidence gaps for unevidenced domains', async ({
    request,
  }) => {
    const unevidencedQuestion = `How do you handle commercial real estate leasing acquisitions and office zoning? (Run: ${testRunId})`;
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: unevidencedQuestion,
        category: 'behavioral',
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();

    // Invariant: Non-grounded query must identify evidence gaps and provide verification warning
    expect(body.evidence_gaps).toBeDefined();
    expect(Array.isArray(body.evidence_gaps)).toBe(true);
    expect(body.evidence_gaps.length).toBeGreaterThan(0);
    expect(body.is_pre_approved).toBe(false);
  });

  test('3. Objective preparation readiness and rubric assessment evaluates qualification fit (0-100 scale)', async ({
    request,
  }) => {
    // 1. Verify deterministic match evaluation scoring on 0-100 scale
    const jobDetailRes = await request.get(`/api/v1/jobs/${samplePostingId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(jobDetailRes.status()).toBe(200);
    const jobData = await jobDetailRes.json();

    expect(jobData.assessment).toBeDefined();
    expect(jobData.assessment.fit_tier).toBeDefined();
    if (jobData.assessment.overall_score !== null) {
      expect(typeof jobData.assessment.overall_score).toBe('number');
      expect(jobData.assessment.overall_score).toBeGreaterThanOrEqual(0);
      expect(jobData.assessment.overall_score).toBeLessThanOrEqual(100);
    }
    expect(jobData.assessment.scores).toBeDefined();
    expect(jobData.assessment.qualification_gaps).toBeDefined();

    // 2. Audit multi-gate application submission readiness report
    const readinessRes = await request.get(`/api/v1/preparation/readiness/${samplePostingId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(readinessRes.status()).toBe(200);
    const readiness = await readinessRes.json();

    expect(readiness.ready_for_submission).toBeDefined();
    expect(Array.isArray(readiness.checks)).toBe(true);
    expect(Array.isArray(readiness.blocking_issues)).toBe(true);
    expect(Array.isArray(readiness.warnings)).toBe(true);
  });

  test('4. Persist vetted interview Q&A into Answer Bank with explicit reuse consent', async ({
    request,
  }) => {
    const createRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: technicalQuestion,
        answer: 'Over 6 years scaling distributed PyTorch training across 64+ GPUs using DeepSpeed ZeRO-3 and Megatron-LM.',
        category: 'technical',
        fact_ids: [seededFactId],
        reuse_consent: true,
      },
    });
    expect(createRes.status()).toBe(201);
    const body = await createRes.json();

    expect(body.id).toBeDefined();
    expect(body.question).toBe(technicalQuestion);
    expect(body.category).toBe('technical');
    expect(body.reuse_consent).toBe(true);
    expect(body.version).toBe(1);
    expect(body.is_revoked).toBe(false);
    createdAnswerId = body.id;

    // Verify item retrieval
    const getRes = await request.get(`/api/v1/answers/${createdAnswerId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getRes.status()).toBe(200);
    const item = await getRes.json();
    expect(item.id).toBe(createdAnswerId);
  });

  test('5. Reusable interview Q&A auto-retrieves from Answer Bank with confidence 1.0', async ({
    request,
  }) => {
    expect(createdAnswerId).toBeDefined();

    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: technicalQuestion,
        category: 'technical',
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();

    // Candidate consent invariant: Pre-approved Answer Bank item matches with confidence 1.0
    expect(body.source).toBe('ANSWER_BANK');
    expect(body.answer_id).toBe(createdAnswerId);
    expect(body.is_pre_approved).toBe(true);
    expect(body.confidence).toBe(1.0);
    expect(body.answer).toContain('DeepSpeed ZeRO-3');
  });

  test('6. Consent revocation prevents unconsented auto-reuse of interview answer', async ({
    request,
  }) => {
    expect(createdAnswerId).toBeDefined();

    // Revoke reuse consent
    const patchRes = await request.patch(`/api/v1/answers/${createdAnswerId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        reuse_consent: false,
        is_revoked: true,
      },
    });
    expect(patchRes.status()).toBe(200);
    const patched = await patchRes.json();
    expect(patched.is_revoked).toBe(true);
    expect(patched.reuse_consent).toBe(false);

    // Query question again: Must NOT return as pre-approved Answer Bank entry
    const res = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: technicalQuestion,
        category: 'technical',
      },
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    expect(body.source).not.toBe('ANSWER_BANK');
    expect(body.is_pre_approved).toBe(false);
  });

  test('7. Browser UI verification: Answers view renders categorized Q&A and question list', async ({
    page,
  }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Open Answers view
    const answersNavBtn = page.locator('#nav-answers-btn');
    await expect(answersNavBtn).toBeVisible();
    await answersNavBtn.click();

    // Verify Answers view is rendered
    const answersView = page.locator('#answers-view');
    await expect(answersView).toBeVisible();

    // Verify screening question input form
    const questionInput = page.locator('#answer-question');
    await expect(questionInput).toBeVisible();

    // Verify category dropdown
    const categorySelect = page.locator('#answer-category');
    await expect(categorySelect).toBeVisible();

    // Verify stored answers header
    await expect(page.locator('#answers-view').getByText(/Stored Answers/i)).toBeVisible();
  });

  test('Interview practice saves a private answer by default and refreshes the Answer Bank', async ({ page, request }) => {
    await page.goto('/workbench');
    await page.locator('#nav-interview-btn').click();
    await expect(page.locator('#interview-question-text')).toBeVisible();
    const response = `I measured baseline latency and tested a smaller batch size. Synthetic rehearsal ${Date.now()}.`;
    await page.getByLabel('Your practice answer').fill(response);
    await page.locator('#interview-evaluate-btn').click();
    await expect(page.getByRole('checkbox', { name: /Allow this answer/ })).not.toBeChecked();
    const saved = page.waitForResponse((res) => res.url().endsWith('/api/v1/answers') && res.request().method() === 'POST');
    await page.locator('#interview-save-answer-btn').click();
    const result = await saved;
    expect(result.status()).toBe(201);
    const { id } = await result.json();
    const stored = await request.get(`/api/v1/answers/${id}`, { headers: LOOPBACK_AUTH_HEADERS });
    expect(await stored.json()).toMatchObject({ answer: response, reuse_consent: false });
    await page.locator('#nav-answers-btn').click();
    await expect(page.locator('#answers-view').getByText(response, { exact: true })).toBeVisible();
  });
});
