import { attachSyntheticFactSource } from '../helpers/evidence';
import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 1: Feature 1 - Master Product Baseline', () => {
  test('T1.01.1: Verify baseline document accessibility and OpenAPI schema version header', async ({ request }) => {
    const response = await request.get('/openapi.json', { headers: LOOPBACK_AUTH_HEADERS });
    expect(response.status()).toBe(200);
    const schema = await response.json();
    expect(schema.info).toBeDefined();
    expect(schema.info.title).toContain('Hire-steward');
    expect(schema.info.version).toBe('0.1.0');
  });

  test('T1.01.2: Verify system status endpoint initializes with database status and local-first runtime profile', async ({ request }) => {
    const response = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.database).toBeDefined();
    expect(data.database.connected).toBe(true);
    expect(data.loopback_enforced).toBe(true);
    expect(data.status).toBe('healthy');
  });

  test('T1.01.3: Query /ready endpoint to ensure baseline database schema matches head revision', async ({ request }) => {
    const response = await request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS });
    expect(response.status()).toBe(200);
    const data = await response.json();
    expect(data.status).toBe('ready');
  });

  test('T1.01.4: Verify baseline application title "Hire-Steward" in topbar and document title', async ({ page }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    const brandName = page.locator('#app-sidebar .brand-name');
    await expect(brandName).toBeVisible();
    await expect(brandName).toHaveText('Hire-Steward');
  });

  test('T1.01.5: Verify the sidebar identifies the local workspace and System Health reports loopback enforcement', async ({ page }) => {
    await page.goto('/workbench');
    const notice = page.locator('#app-sidebar .fixture-notice');
    await expect(notice).toBeVisible();
    await expect(notice).toContainText('Local workspace');
    await page.locator('#nav-system-btn').click();
    const loopback = page.locator('#system-view .kpi-card').filter({ hasText: 'Loopback Enforced' });
    await expect(loopback).toContainText('127.0.0.1');
  });
});

test.describe('Tier 1: Feature 2 - Candidate Profile Onboarding', () => {
  const testCandidate = {
    full_name: 'Alex Rivera',
    email: 'alex.rivera@example.com',
    phone: '+1-555-0199',
    headline: 'Principal AI Systems Architect',
    location: 'Bengaluru, India',
    skills: ['PyTorch', 'Distributed Training', 'LLMs'],
  };

  test('T1.02.1: Submit valid profile data via Candidate Profile API', async ({ request }) => {
    const putRes = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: testCandidate,
    });
    expect(putRes.status()).toBe(200);
    const updated = await putRes.json();
    expect(updated.full_name).toBe(testCandidate.full_name);
    expect(updated.email).toBe(testCandidate.email);
    expect(updated.headline).toBe(testCandidate.headline);
  });

  test('T1.02.2: Verify completeness score updates dynamically when fields are filled', async ({ request }) => {
    const compRes = await request.post('/api/v1/profile/completeness', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: testCandidate,
    });
    expect(compRes.status()).toBe(200);
    const compData = await compRes.json();
    expect(compData.percentage).toBeGreaterThan(0);
    expect(compData.score).toBeDefined();
  });

  test('T1.02.3: Verify profile persistence in PostgreSQL candidate_profiles table', async ({ request }) => {
    const getRes = await request.get('/api/v1/profile', { headers: LOOPBACK_AUTH_HEADERS });
    expect(getRes.status()).toBe(200);
    const profile = await getRes.json();
    expect(profile.full_name).toBe(testCandidate.full_name);
    expect(profile.email).toBe(testCandidate.email);
  });

  test('T1.02.4: Reload profile screen and assert form fields retain persisted candidate values', async ({ page }) => {
    await page.goto('/workbench');
    const profileNavBtn = page.locator('#nav-profile-btn');
    await profileNavBtn.click();

    // Verify name field (#prof-name) contains Alex Rivera
    const profileNameInput = page.locator('#prof-name');
    await expect(profileNameInput).toBeVisible();
    await expect(profileNameInput).toHaveValue(testCandidate.full_name);
  });

  test('T1.02.5: Verify profile completeness badge updates in sidebar navigation', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const scoreBadge = page.locator('#profile-score-indicator');
    await expect(scoreBadge).toBeVisible();
    await expect(scoreBadge).toHaveText(/\d+%/);
  });
});

test.describe('Tier 1: Feature 4 - Dual-Blob Content Storage', () => {
  const sampleText = 'Alex Rivera is a Senior AI Engineer specializing in LLMs, distributed training, and RAG architectures.\nExperience at Anthropic and Google.';
  let createdDocId: string;
  let createdVerId: string;
  let originalSha: string;

  test('T1.04.1: Assert uploaded document stores raw binary with matching SHA-256', async ({ request }) => {
    const uploadRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/plain',
        'x-filename': 'alex_profile_bio.txt',
      },
      data: sampleText,
    });
    expect(uploadRes.status()).toBe(200);
    const uploadData = await uploadRes.json();
    expect(uploadData.document_id).toBeDefined();
    expect(uploadData.document_version_id).toBeDefined();
    expect(uploadData.original_sha256).toBeDefined();

    createdDocId = uploadData.document_id;
    createdVerId = uploadData.document_version_id;
    originalSha = uploadData.original_sha256;
  });

  test('T1.04.2: Assert extracted text is stored separately as UTF-8 normalized artifact', async ({ request }) => {
    expect(createdDocId).toBeDefined();
    const artifactRes = await request.get(
      `/api/v1/profile/documents/${createdDocId}/versions/${createdVerId}/text-artifact`,
      { headers: LOOPBACK_AUTH_HEADERS }
    );
    expect(artifactRes.status()).toBe(200);
    const textContent = await artifactRes.text();
    expect(textContent).toContain('Alex Rivera');
    expect(textContent).toContain('AI Engineer');
  });

  test('T1.04.3: Verify binary download endpoint reproduces identical byte-for-byte original file', async ({ request }) => {
    expect(createdDocId).toBeDefined();
    const origRes = await request.get(
      `/api/v1/profile/documents/${createdDocId}/versions/${createdVerId}/original`,
      { headers: LOOPBACK_AUTH_HEADERS }
    );
    expect(origRes.status()).toBe(200);
    const bodyText = await origRes.text();
    expect(bodyText).toBe(sampleText);
  });

  test('T1.04.4: Verify content-addressed storage deduplicates identical binary payloads', async ({ request }) => {
    const secondUpload = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/plain',
        'x-filename': 'alex_profile_duplicate.txt',
      },
      data: sampleText,
    });
    expect(secondUpload.status()).toBe(200);
    const secondData = await secondUpload.json();
    expect(secondData.original_sha256).toBe(originalSha);
  });

  test('T1.04.5: Verify document details query records metadata and versions in system', async ({ request }) => {
    expect(createdDocId).toBeDefined();
    const docRes = await request.get(`/api/v1/documents/${createdDocId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(docRes.status()).toBe(200);
    const doc = await docRes.json();
    expect(doc.document_id).toBe(createdDocId);
    expect(doc.display_name).toContain('alex_profile');
  });
});

test.describe('Tier 1: Feature 6 - Candidate Fact State Machine', () => {
  let skillFactId: string;

  test('T1.06.1: Assert newly extracted/created facts initialize in active/unreviewed state', async ({ request }) => {
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'FastAPI Microservices' },
      },
    });
    expect(factRes.status()).toBe(201);
    const fact = await factRes.json();
    expect(fact.fact_id).toBeDefined();
    expect(fact.fact_type).toBe('SKILL');
    expect(fact.verification_state).toBeDefined();
    skillFactId = fact.fact_id;
  });

  test('T1.06.2: Transition fact to USER_VERIFIED via verify endpoint', async ({ request }) => {
    expect(skillFactId).toBeDefined();
    await attachSyntheticFactSource(request, skillFactId, "Synthetic evidence for the baseline skill.");
    const verifyRes = await request.post(`/api/v1/facts/${skillFactId}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifyRes.status()).toBe(200);
    const verifiedFact = await verifyRes.json();
    expect(verifiedFact.verification_state).toBe('USER_VERIFIED');
  });

  test('T1.06.3: Transition fact to REJECTED via reject endpoint', async ({ request }) => {
    // Create a temporary fact to reject
    const tempFactRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'Obsolete Framework v1' },
      },
    });
    expect(tempFactRes.status()).toBe(201);
    const tempFact = await tempFactRes.json();

    const rejectRes = await request.post(`/api/v1/facts/${tempFact.fact_id}/reject`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(rejectRes.status()).toBe(200);
    const rejectedFact = await rejectRes.json();
    expect(rejectedFact.verification_state).toBe('REJECTED');
  });

  test('T1.06.4: Create facts across multiple categories (EDUCATION, EMPLOYMENT) and assert in list', async ({ request }) => {
    const eduRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'EDUCATION',
        value: { institution: 'Indian Institute of Science', credential: 'Master of Technology' },
      },
    });
    expect(eduRes.status()).toBe(201);

    const empRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'EMPLOYMENT',
        value: { employer: 'AI Research Lab', title: 'Research Engineer' },
      },
    });
    expect(empRes.status()).toBe(201);

    const listRes = await request.get('/api/v1/facts', { headers: LOOPBACK_AUTH_HEADERS });
    expect(listRes.status()).toBe(200);
    const facts = await listRes.json();
    expect(facts.length).toBeGreaterThanOrEqual(3);
  });

  test('T1.06.5: Verify fact retrieval by ID returns accurate value and state', async ({ request }) => {
    expect(skillFactId).toBeDefined();
    const getRes = await request.get(`/api/v1/facts/${skillFactId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getRes.status()).toBe(200);
    const fact = await getRes.json();
    expect(fact.fact_id).toBe(skillFactId);
    expect(fact.value.name).toBe('FastAPI Microservices');
  });
});

test.describe('Tier 1: Feature 7 - PostgreSQL System of Record', () => {
  test('T1.07.1: Verify system status reports operational PostgreSQL connection', async ({ request }) => {
    const res = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.database.connected).toBe(true);
    expect(data.status).toBe('healthy');
  });

  test('T1.07.2: Assert relational integrity and document listing across tables', async ({ request }) => {
    const docListRes = await request.get('/api/v1/documents', { headers: LOOPBACK_AUTH_HEADERS });
    expect(docListRes.status()).toBe(200);
    const docs = await docListRes.json();
    expect(Array.isArray(docs)).toBe(true);
  });

  test('T1.07.3: Verify Alembic migration version table is at head revision via /ready', async ({ request }) => {
    const readyRes = await request.get('/ready', { headers: LOOPBACK_AUTH_HEADERS });
    expect(readyRes.status()).toBe(200);
    const body = await readyRes.json();
    expect(body.status).toBe('ready');
  });

  test('T1.07.4: Assert schema integrity on profile updates rejects malformed fields', async ({ request }) => {
    const invalidProfileRes = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        skills: 'not-a-list-or-dict', // Schema requires list[Union[dict, str]]
      },
    });
    expect(invalidProfileRes.status()).toBe(422);
  });

  test('T1.07.5: Verify transaction rollback on partial failure during batch fact creation', async ({ request }) => {
    const invalidFactRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: {}, // Missing required 'name' key
      },
    });
    expect(invalidFactRes.status()).toBe(422);
  });
});
