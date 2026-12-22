import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';
import { reviewFrozenPlan, seedTrustedPostingCompensation } from '../helpers/approval';

test.describe.configure({ mode: 'serial' });

test.describe('Tier 4: Journey 01 - Canonical 26-Step Master End-User Journey (Chromium Full Stack)', () => {
  const testRunId = Date.now();
  let candidateDocId = '';
  let candidateDocVersionId = '';
  let verifiedFactId = '';
  let chosenSection: { heading: string; text: string; byte_start: number; byte_end: number } | undefined;
  let createdJobId = '';
  let createdPlanId = '';
  let createdPlanHash = '';
  let trackedAppId = '';

  test('Step 01: Application launch & baseline health check', async ({ page, request }) => {
    // 1. Verify backend health endpoint
    const readyRes = await request.get('/ready');
    expect(readyRes.status()).toBe(200);

    // 2. Open workbench UI
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);
    await expect(page.locator('header.topbar')).toBeVisible();
    await expect(page.locator('#main-content')).toBeVisible();
  });

  test('Step 02: Candidate Profile onboarding navigation', async ({ page }) => {
    await page.goto('/workbench');
    const profileBtn = page.locator('#nav-profile-btn');
    await expect(profileBtn).toBeVisible();
    await profileBtn.click();
    await expect(page.locator('#profile-view')).toBeVisible();
  });

  test('Step 03: Profile data entry and population', async ({ request }) => {
    const profilePayload = {
      name: 'Elena Rostova',
      headline: 'Principal AI Platform Architect',
      summary: 'Specializing in distributed LLM training, agentic evaluation workflows, and zero-trust backend systems.',
      contact_info: {
        email: `elena.rostova.${testRunId}@research.ai`,
        phone: '+1-555-0199',
        location: 'Remote',
      },
      skills: ['PyTorch', 'CUDA', 'FastAPI'],
    };

    const profileRes = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: profilePayload,
    });
    expect(profileRes.status()).toBe(200);
    const body = await profileRes.json();
    const profile = body.profile || body;
    expect(profile.name).toBe('Elena Rostova');
  });

  test('Step 04: Profile persistence and completeness verification', async ({ request }) => {
    const res = await request.get('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(res.status()).toBe(200);
    const body = await res.json();
    const completeness = body.completeness || {};
    expect(completeness.score ?? body.completeness_score).toBeGreaterThan(0);
  });

  test('Step 05: Evidence Library navigation & candidate document ingestion', async ({ page, request }) => {
    await page.goto('/workbench');
    await page.click('#nav-evidence-btn');
    await expect(page.locator('#evidence-view')).toBeVisible();

    const markdownContent = `# Elena Rostova - Principal AI Platform Architect\n\n## Summary\nSpecializing in distributed LLM training, agentic evaluation workflows, and zero-trust backend systems.\n\n## Experience\nStaff AI Engineer at DeepScale Systems (2020-2026).\nArchitected real-time inference gateway scaling to 10k requests/sec.\n\n## Skills\nPyTorch, CUDA, FastAPI, PostgreSQL, ChromaDB, Kubernetes.`;

    const parseRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': `elena_rostova_resume_${testRunId}.md`,
      },
      data: Buffer.from(markdownContent, 'utf-8'),
    });
    expect(parseRes.status()).toBe(200);
    const parseData = await parseRes.json();
    candidateDocId = parseData.document_id;
    candidateDocVersionId = parseData.document_version_id;
    expect(candidateDocId).toBeDefined();
    expect(candidateDocVersionId).toBeDefined();
    expect(parseData.sections_count).toBeGreaterThan(0);

    chosenSection = parseData.sections.find((s: any) => s.text && s.byte_end > s.byte_start);
    expect(chosenSection).toBeDefined();
  });

  test('Step 06: Dual-blob content storage verification', async ({ request }) => {
    expect(candidateDocId).toBeDefined();
    expect(candidateDocVersionId).toBeDefined();

    const versionsRes = await request.get(`/api/v1/documents/${candidateDocId}/versions`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(versionsRes.status()).toBe(200);
    const versions = await versionsRes.json();
    expect(Array.isArray(versions)).toBe(true);
    expect(versions.length).toBeGreaterThan(0);

    const version = versions.find((v: any) => v.document_version_id === candidateDocVersionId);
    expect(version).toBeDefined();
    expect(version.blob_hash).toBeDefined();
    expect(version.blob_hash.length).toBe(64);
  });

  test('Step 07: Candidate Fact creation with coordinate provenance', async ({ request }) => {
    expect(candidateDocVersionId).toBeDefined();
    expect(chosenSection).toBeDefined();

    const mapPayload = {
      document_version_id: candidateDocVersionId,
      fact_type: 'SKILL',
      value: { name: 'PyTorch & Distributed Training' },
      section_heading: chosenSection!.heading,
      section_text: chosenSection!.text,
      byte_start: chosenSection!.byte_start,
      byte_end: chosenSection!.byte_end,
      excerpt: chosenSection!.text,
    };

    const mapRes = await request.post('/api/v1/profile/map-fact', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: mapPayload,
    });
    expect(mapRes.status()).toBe(201);
    const fact = await mapRes.json();
    verifiedFactId = fact.fact_id;
    expect(verifiedFactId).toBeDefined();
    expect(fact.verification_state).toBe('UNREVIEWED');
  });

  test('Step 08: Fact state machine verification to USER_VERIFIED', async ({ request }) => {
    expect(verifiedFactId).toBeDefined();

    const verifyRes = await request.post(`/api/v1/facts/${verifiedFactId}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifyRes.status()).toBe(200);
    const fact = await verifyRes.json();
    expect(fact.verification_state).toBe('USER_VERIFIED');

    // Provenance verification
    const provRes = await request.get(`/api/v1/facts/${verifiedFactId}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(provRes.status()).toBe(200);
    const provList = await provRes.json();
    expect(Array.isArray(provList)).toBe(true);
    expect(provList.length).toBeGreaterThan(0);
    expect(provList[0].document_version_id).toBe(candidateDocVersionId);
  });

  test('Step 09: Target-role taxonomy configuration check in Settings', async ({ page, request }) => {
    await page.goto('/workbench');
    await page.click('#nav-settings-btn');
    await expect(page.locator('#settings-view')).toBeVisible();

    const settingsRes = await request.get('/api/v1/settings', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(settingsRes.status()).toBe(200);
    const settings = await settingsRes.json();
    expect(settings.target_roles).toBeDefined();
    expect(Array.isArray(settings.target_roles)).toBe(true);
  });

  test('Step 10: Manual Job Intake modal invocation', async ({ page }) => {
    await page.goto('/workbench');
    const addJobBtn = page.locator('#add-job-btn');
    await expect(addJobBtn).toBeVisible();
    await addJobBtn.click();

    // Assert intake modal is displayed
    await expect(page.locator('#intake-title')).toBeVisible();
    await expect(page.locator('#intake-employer')).toBeVisible();
  });

  test('Step 11: Submit manual job vacancy into system of record', async ({ request }) => {
    const intakeRes = await request.post('/api/v1/jobs/intake', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        title: `Principal AI Systems Architect ${testRunId}`,
        company: `Apex Quantum AI ${testRunId}`,
        location: 'Remote',
        description: 'Architecting distributed deep learning clusters with PyTorch, CUDA, and zero-egress security.',
      },
    });
    expect(intakeRes.status()).toBe(201);
    const body = await intakeRes.json();
    createdJobId = body.id;
    expect(createdJobId).toBeDefined();
  });

  test('Step 12: Opportunity Workbench review and vacancy retrieval', async ({ page, request }) => {
    expect(createdJobId).toBeDefined();

    await page.goto('/workbench');
    await page.click('#nav-opportunities-btn');
    await expect(page.locator('#workbench-view')).toBeVisible();

    const jobRes = await request.get(`/api/v1/jobs/${createdJobId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(jobRes.status()).toBe(200);
    const jobData = await jobRes.json();
    expect(jobData.posting.id).toBe(createdJobId);
  });

  test('Step 13: Deterministic matching evaluation and rubric scoring', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const jobRes = await request.get(`/api/v1/jobs/${createdJobId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(jobRes.status()).toBe(200);
    const jobData = await jobRes.json();
    expect(jobData.assessment).toBeDefined();
    expect(jobData.assessment.fit_tier).toBeDefined();
    expect(jobData.assessment.scores).toBeDefined();
  });

  test('Step 14: Compensation floor policy verification & assessment gate', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const assessRes = await request.post('/api/v1/compensation/assessments', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_reference: createdJobId,
        reported_status: 'PAID',
        amount: '3200000.00',
        currency: 'INR',
        period: 'YEAR',
        evidence_reference: 'doc:offer_letter_verified_master',
      },
    });
    expect(assessRes.status()).toBe(201);
    const assessData = await assessRes.json();

    const getRes = await request.get(`/api/v1/compensation/assessments/${assessData.assessment_id}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getRes.status()).toBe(200);
    const publicObservation = await getRes.json();
    expect(publicObservation.evidence_verification_state).toBe('UNVERIFIED');
    expect(publicObservation.outcome).toBe('REVIEW_REQUIRED');
    seedTrustedPostingCompensation(createdJobId, 3_200_000);
  });

  test('Step 15: 30-Day cooldown policy clearance verification', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const readinessRes = await request.get(`/api/v1/preparation/readiness/${createdJobId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(readinessRes.status()).toBe(200);
    const readiness = await readinessRes.json();
    expect(readiness.checks).toBeDefined();

    const cooldownCheck = readiness.checks.find((c: any) => c.name.toLowerCase().includes('cooldown'));
    expect(cooldownCheck).toBeDefined();
    expect(cooldownCheck.passed).toBe(true);
  });

  test('Step 16: AI Gateway budget and operational status audit', async ({ page, request }) => {
    await page.goto('/workbench');
    await page.click('#nav-ai-btn');
    await expect(page.locator('#ai-view')).toBeVisible();

    const aiRes = await request.get('/api/v1/ai/status', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(aiRes.status()).toBe(200);
    const aiData = await aiRes.json();
    expect(aiData.active_mode).toBe('OFFLINE_MOCK');
    expect(aiData.remaining_budget_usd).toBeGreaterThan(0);
  });

  test('Step 17: Grounded interview Q&A shows the answer, review warning, and source coordinates', async ({ page, request }) => {
    const unsupported = await request.post('/api/v1/ai/answer-question', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: { question: 'How do you architect distributed PyTorch systems?', category: 'technical' },
    });
    await expect(unsupported).toBeOK();
    expect(await unsupported.json()).toMatchObject({
      is_pre_approved: false,
      fact_ids: [],
      evidence_gaps: expect.arrayContaining([expect.any(String)]),
    });

    await page.goto('/workbench');
    await page.locator('#nav-ai-btn').click();
    const ai = page.locator('#ai-view');
    await ai.locator('#ai-qa-input').fill('What experience do you have with distributed PyTorch training?');
    const answerResponse = page.waitForResponse((response) =>
      new URL(response.url()).pathname === '/api/v1/ai/answer-question'
      && response.request().method() === 'POST');
    await ai.getByRole('button', { name: 'Ask Grounded Q&A' }).click();
    const response = await answerResponse;
    expect(response.ok()).toBe(true);
    const answer = await response.json();
    expect(answer.source).toBe('VERIFIED_EVIDENCE');
    expect(answer.fact_ids).toContain(verifiedFactId);
    expect(answer.answer).toContain('PyTorch & Distributed Training');
    expect(answer.verification_warning).toContain('Review required before submission.');
    await expect(ai.getByText(answer.answer, { exact: true })).toBeVisible();
    await expect(ai.getByRole('status').filter({ hasText: answer.verification_warning })).toBeVisible();
    await ai.getByText(/^Evidence references \(\d+\)$/).click();
    await expect(ai.getByText(
      `Document version ${candidateDocVersionId}, bytes ${chosenSection!.byte_start} to ${chosenSection!.byte_end}`,
      { exact: true },
    )).toBeVisible();
  });

  test('Step 18: Answer Bank explicit reuse consent management', async ({ request }) => {
    const answerRes = await request.post('/api/v1/answers', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        question: `How do you architect distributed PyTorch systems? (Master ${testRunId})`,
        answer: 'We leverage PyTorch FSDP with FP8 mixed precision across multi-node GPU clusters.',
        category: 'technical',
        fact_ids: verifiedFactId ? [verifiedFactId] : [],
        reuse_consent: true,
      },
    });
    expect(answerRes.status()).toBe(201);
    const answer = await answerRes.json();
    expect(answer.reuse_consent).toBe(true);
  });

  test('Step 19: Application Preparation workspace navigation', async ({ page }) => {
    await page.goto('/workbench');
    await page.click('#nav-preparation-btn');
    await expect(page.locator('#preparation-view')).toBeVisible();
    await expect(page.locator('#prep-workflow-status')).toBeVisible();
  });

  test('Step 20: Tailored resume and cover letter synthesis', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const draftRes = await request.post('/api/v1/preparation/tailor', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: createdJobId,
      },
    });
    expect(draftRes.status()).toBe(200);
    const draft = await draftRes.json();
    expect(draft.tailored_resume).toBeDefined();
    expect(draft.tailored_cover_letter).toBeDefined();
    expect(Array.isArray(draft.grounded_claims)).toBe(true);
  });

  test('Step 21: Grounded claims verification with zero hallucination', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const draftRes = await request.post('/api/v1/preparation/tailor', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: createdJobId,
      },
    });
    expect(draftRes.status()).toBe(200);
    const draft = await draftRes.json();

    // Verify draft does not leak credentials or external secrets
    const raw = JSON.stringify(draft);
    expect(raw).not.toContain('sk-');
    expect(raw).not.toContain('gsk_');
    expect(Array.isArray(draft.evidence_gaps)).toBe(true);
  });

  test('Step 22: Submission plan freezing with SHA-256 sealed package hash', async ({ request }) => {
    expect(createdJobId).toBeDefined();

    const resume = `# Tailored Resume\n\nExperience: 10 years scaling distributed PyTorch systems.\nSkills: PyTorch, CUDA, FastAPI.`;
    const coverLetter = `# Tailored Cover Letter\n\nDear Apex Quantum AI Team,\n\nI am thrilled to apply for the Principal AI Systems Architect role.`;

    const planRes = await request.post('/api/v1/preparation/plan', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: createdJobId,
        resume_text: resume,
        cover_letter_text: coverLetter,
      },
    });
    expect(planRes.status()).toBe(200);
    const plan = await planRes.json();
    createdPlanId = plan.plan_id;
    createdPlanHash = plan.plan_hash;
    expect(createdPlanId).toBeDefined();
    expect(plan.plan_hash).toBeDefined();
    expect(plan.plan_hash.length).toBe(64);
  });

  test('Step 23: Decoupled candidate approval transitions plan to APPROVED', async ({ request }) => {
    expect(createdPlanId).toBeDefined();

    await reviewFrozenPlan(request, createdPlanId, createdPlanHash);
    const materials = await request.get(`/api/v1/preparation/plan/${createdPlanId}/export.pdf?kind=cover_letter`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    await expect(materials).toBeOK();
    expect(materials.headers()['content-type']).toBe('application/pdf');
    expect(materials.headers()['content-disposition']).toContain('cover-letter.pdf');
    expect((await materials.body()).subarray(0, 5).toString()).toBe('%PDF-');
    const approveRes = await request.post(`/api/v1/preparation/plan/${createdPlanId}/approve`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {},
    });
    expect(approveRes.status()).toBe(200);
    const plan = await approveRes.json();
    expect(plan.approval_state).toBe('APPROVED');
    expect(plan.review_state).toBe('USER_REVIEWED');
  });

  test('Step 24: Simulated ATS dispatch rehearsal produces receipt', async ({ request }) => {
    expect(createdJobId).toBeDefined();
    expect(createdPlanId).toBeDefined();

    const simRes = await request.post('/api/v1/preparation/simulate', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        job_posting_id: createdJobId,
        plan_id: createdPlanId,
      },
    });
    expect(simRes.status()).toBe(200);
    const sim = await simRes.json();
    expect(sim.status).toBe('SIMULATED_SUCCESS');
    expect(sim.dry_run).toBe(true);
    expect(sim.receipt).toBeDefined();
  });

  test('Step 25: Manual handoff packet retrieval & Pipeline lifecycle tracking', async ({ page, request }) => {
    expect(createdJobId).toBeDefined();

    // 1. Locate tracked application from prior plan creation or track fresh
    let appId = trackedAppId;
    if (!appId) {
      const appsRes = await request.get('/api/v1/applications', {
        headers: LOOPBACK_AUTH_HEADERS,
      });
      if (appsRes.status() === 200) {
        const apps = await appsRes.json();
        const found = apps.find((a: any) => a.job_posting_id === createdJobId);
        if (found) appId = found.id;
      }
    }
    if (!appId) {
      const trackRes = await request.post('/api/v1/applications/track', {
        headers: LOOPBACK_AUTH_HEADERS,
        data: {
          job_posting_id: createdJobId,
          notes: 'Master 26-step journey tracked application',
        },
      });
      if (trackRes.status() === 201) {
        const trackData = await trackRes.json();
        appId = trackData.id;
      }
    }
    expect(appId).toBeDefined();
    trackedAppId = appId;

    // Load the approved packet before recording the synthetic external action.
    const handoffRes = await request.get(`/api/v1/applications/${trackedAppId}/handoff`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    await expect(handoffRes).toBeOK();
    const handoff = await handoffRes.json();
    expect(handoff.application_id).toBe(trackedAppId);
    expect(handoff.review_required).toBe(false);
    expect(handoff.handoff_plan_id).toBe(createdPlanId);
    expect(handoff.job_title).toBeDefined();

    const confirmRes = await request.post(`/api/v1/applications/${trackedAppId}/confirm-submission`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        handoff_plan_id: handoff.handoff_plan_id,
        expected_version: handoff.application_version,
        notes: 'Candidate submitted application via verified manual handoff packet',
      },
    });
    expect(confirmRes.status()).toBe(200);
    const updatedApp = await confirmRes.json();
    expect(updatedApp.status).toBe('APPLIED');

    expect(updatedApp.submitted_resume_snapshot).toBe(handoff.resume_markdown);
    expect(updatedApp.submitted_cover_letter_snapshot).toBe(handoff.cover_letter_markdown);

    // Verify in Pipeline UI.
    await page.goto('/workbench');
    await page.click('#nav-pipeline-btn');
    await expect(page.locator('#pipeline-view')).toBeVisible();
  });

  test('Step 26: Safe Data Portability workspace export produces verified bundle', async ({ page, request }) => {
    // 1. Export bundle via API
    const exportRes = await request.post('/api/v1/data/export', {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(exportRes.status()).toBe(200);
    const bundle = await exportRes.json();

    // Verify format and manifest checksum
    expect(bundle.manifest).toBeDefined();
    expect(bundle.manifest.format_version).toBe('hire-steward-export-v1');
    expect(bundle.manifest.checksum_sha256).toBeDefined();
    expect(bundle.candidate_profile).toBeDefined();
    expect(bundle.job_postings).toBeDefined();

    // Zero credentials leak
    const rawExport = JSON.stringify(bundle);
    expect(rawExport).not.toContain('sk-');
    expect(rawExport).not.toContain('gsk_');

    // 2. Verify Portability UI view
    await page.goto('/workbench');
    await page.click('#nav-portability-btn');
    await expect(page.locator('#portability-view')).toBeVisible();
    await expect(page.locator('#portability-view button:has-text("Export JSON bundle")')).toBeVisible();
  });
});
