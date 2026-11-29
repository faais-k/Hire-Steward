import { test, expect } from '@playwright/test';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 3: Combination 01 - Profile, Evidence Ingestion, Provenance & Fact State Machine', () => {
  let docId: string;
  let docVersionId: string;
  let factId: string;
  let chosenSection: { heading: string; text: string; byte_start: number; byte_end: number };

  test('1. Ingest candidate evidence document and verify dual-blob storage & byte coordinates', async ({ request }) => {
    const markdownContent = `# Jane Doe - Senior AI Engineer\n\n## Summary\nLead AI Engineer specializing in LLMs, RAG, and high-performance vector search.\n\n## Experience\nStaff AI Engineer at Neuromancer Corp (2021-2026).\nArchitected real-time inference gateway scaling to 10k requests/sec.\n\n## Skills\nPython, PyTorch, Transformers, FastAPI, PostgreSQL, ChromaDB, Kubernetes.`;

    const response = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/octet-stream',
        'x-filename': 'jane_doe_ai_resume.md',
      },
      data: Buffer.from(markdownContent, 'utf-8'),
    });

    expect(response.status()).toBe(200);
    const body = await response.json();
    expect(body.filename).toBe('jane_doe_ai_resume.md');
    expect(body.original_sha256).toBeDefined();
    expect(body.document_id).toBeDefined();
    expect(body.document_version_id).toBeDefined();
    expect(body.sections_count).toBeGreaterThan(0);

    docId = body.document_id;
    docVersionId = body.document_version_id;

    // Grab a section with non-empty text and valid byte span
    const section = body.sections.find((s: { text: string; byte_start: number; byte_end: number }) => s.text && s.byte_end > s.byte_start);
    expect(section).toBeDefined();
    chosenSection = section;
  });

  test('2. Map parsed section to CandidateFact and assert UNREVIEWED initial state', async ({ request }) => {
    expect(chosenSection).toBeDefined();
    expect(docVersionId).toBeDefined();

    const mapPayload = {
      document_version_id: docVersionId,
      fact_type: 'SKILL',
      value: { name: 'PyTorch & LLM Inference' },
      section_heading: chosenSection.heading,
      section_text: chosenSection.text,
      byte_start: chosenSection.byte_start,
      byte_end: chosenSection.byte_end,
      excerpt: chosenSection.text,
    };

    const response = await request.post('/api/v1/profile/map-fact', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: mapPayload,
    });

    expect(response.status()).toBe(201);
    const body = await response.json();
    expect(body.fact_id).toBeDefined();
    expect(body.verification_state).toBe('UNREVIEWED');

    factId = body.fact_id;
  });

  test('3. Verify coordinate provenance linkage to source document version', async ({ request }) => {
    expect(factId).toBeDefined();

    // Query fact details
    const factRes = await request.get(`/api/v1/facts/${factId}`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(factRes.status()).toBe(200);
    const factBody = await factRes.json();
    expect(factBody.fact_id).toBe(factId);
    expect(factBody.verification_state).toBe('UNREVIEWED');

    // Query provenance for fact
    const provRes = await request.get(`/api/v1/facts/${factId}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(provRes.status()).toBe(200);
    const provList = await provRes.json();
    expect(Array.isArray(provList)).toBe(true);
    expect(provList.length).toBeGreaterThan(0);
    expect(provList[0].document_version_id).toBe(docVersionId);
    expect(provList[0].byte_start).toBe(chosenSection.byte_start);
    expect(provList[0].byte_end).toBe(chosenSection.byte_end);
  });

  test('4. Transition CandidateFact state machine to USER_VERIFIED', async ({ request }) => {
    expect(factId).toBeDefined();

    const verifyRes = await request.post(`/api/v1/facts/${factId}/verify`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(verifyRes.status()).toBe(200);
    const body = await verifyRes.json();
    expect(body.verification_state).toBe('USER_VERIFIED');
    expect(body.fact_id).toBe(factId);
  });

  test('5. Update Candidate Profile and verify completeness score incorporates profile data', async ({ request }) => {
    const profilePayload = {
      name: 'Jane Doe',
      headline: 'Staff AI Engineer',
      summary: 'Experienced AI architect building production RAG systems.',
      contact_info: {
        email: 'jane.doe@example.com',
        phone: '+1-555-0199',
        location: 'San Francisco, CA',
      },
      skills: ['Python', 'PyTorch', 'Transformers', 'FastAPI'],
      employment: [
        {
          title: 'Staff AI Engineer',
          company: 'Neuromancer Corp',
          start_date: '2021-01',
          end_date: '2026-01',
          description: 'Built high-throughput LLM gateway.',
        },
      ],
      education: [
        {
          degree: 'B.S. Computer Science',
          institution: 'Stanford University',
          graduation_year: '2020',
        },
      ],
    };

    const putRes = await request.put('/api/v1/profile', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: profilePayload,
    });
    expect(putRes.status()).toBe(200);
    const body = await putRes.json();
    expect(body.completeness).toBeDefined();
    expect(body.completeness.score).toBeGreaterThan(0);
    expect(body.completeness.percentage).toBeGreaterThanOrEqual(50);
  });

  test('6. Test fact state machine transition to REJECTED', async ({ request }) => {
    // Create an unverified fact with compliant schema { name: ... }
    const createRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'COBOL' },
      },
    });
    expect(createRes.status()).toBe(201);
    const newFact = await createRes.json();
    expect(newFact.verification_state).toBe('UNREVIEWED');

    // Reject the fact
    const rejectRes = await request.post(`/api/v1/facts/${newFact.fact_id}/reject`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(rejectRes.status()).toBe(200);
    const rejectedBody = await rejectRes.json();
    expect(rejectedBody.verification_state).toBe('REJECTED');
  });

  test('7. Browser UI verification: Evidence Library renders verified facts and badges', async ({ page }) => {
    await page.goto('/workbench');
    await expect(page).toHaveTitle(/Hire-Steward/i);

    // Navigate to Evidence Library
    await page.click('#nav-evidence-btn');
    await expect(page.locator('#evidence-view')).toBeVisible();

    // Verify Evidence view header and upload button
    await expect(page.locator('text=Evidence Library & Document Ingestion')).toBeVisible();
    await expect(page.locator('text=Upload Evidence Document')).toBeVisible();

    const evidence = page.locator('#evidence-view');
    const verified = evidence.getByRole('row').filter({ hasText: 'PyTorch & LLM Inference' });
    const rejected = evidence.getByRole('row').filter({ hasText: 'COBOL' });
    await expect(verified.getByText('USER_VERIFIED', { exact: true })).toBeVisible();
    await expect(rejected.getByText('REJECTED', { exact: true })).toBeVisible();
  });
});
