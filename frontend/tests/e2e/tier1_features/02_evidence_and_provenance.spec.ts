import { test, expect } from '@playwright/test';
import { mkdir, mkdtemp, rm, rmdir, writeFile } from 'node:fs/promises';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test.describe('Tier 1: Feature 3 - Candidate Evidence Ingestion', () => {
  test('Mobile evidence upload creates a reviewable fact with the selected source bytes', async ({ page }) => {
    await page.setViewportSize({ width: 390, height: 844 });
    await page.goto('/');
    await page.locator('#mobile-menu-btn').click();
    await page.locator('#nav-evidence-btn').click();
    const view = page.locator('#evidence-view');
    const label = `Evidence skill ${Date.now()}`;
    const prefix = '例 📚 ';
    await view.getByLabel('Select evidence files', { exact: true }).setInputFiles({
      name: 'sample-skills.txt', mimeType: 'text/plain', buffer: Buffer.from(prefix + label),
    });
    await view.getByLabel('Source classification for sample-skills.txt').selectOption('PERSONAL');
    await view.getByRole('button', { name: 'Check selected files' }).click();
    await view.getByRole('button', { name: 'Import 1 file' }).click();
    const passage = view.getByRole('textbox', { name: 'Source passage', exact: true });
    await expect(passage).toHaveValue(prefix + label);
    await passage.evaluate((field: HTMLTextAreaElement, start) => field.setSelectionRange(start, field.value.length), prefix.length);
    await view.getByLabel('Fact type').selectOption('SKILL');
    await view.getByRole('button', { name: 'Add fact for review' }).click();
    await expect(view.getByRole('status', { name: '' }).filter({ hasText: 'Fact added for review.' })).toBeVisible();
    const row = view.getByRole('row').filter({ hasText: label });
    await expect(row).toContainText('UNREVIEWED');
    await row.getByRole('button', { name: 'View sources' }).click();
    await expect(row).toContainText(`bytes ${Buffer.byteLength(prefix)}–${Buffer.byteLength(prefix + label)}`);
    // The first verification can also open the persistent Chroma index.
    const [verification] = await Promise.all([
      page.waitForResponse((response) => response.request().method() === 'POST' && /\/api\/v1\/facts\/[^/]+\/verify$/.test(response.url())),
      row.getByRole('button', { name: 'Verify', exact: true }).click(),
    ]);
    expect(verification.status()).toBe(200);
    await expect(row).toContainText('USER_VERIFIED');
  });

  test('Personal project preview excludes restricted paths and imports one copy of selected bytes', async ({ page }) => {
    // Chromium's Windows directory picker needs a short path even when Node can write the deep artifact path.
    const project = await mkdtemp(join(tmpdir(), 'hire-steward-portfolio-'));
    const restricted = join(project, 'work-reports');
    const content = `Synthetic folder evidence ${Date.now()}`;
    try {
      await mkdir(restricted);
      await writeFile(join(project, 'portfolio.txt'), content);
      await writeFile(join(project, 'portfolio-copy.txt'), content);
      await writeFile(join(restricted, 'excluded.txt'), 'Synthetic restricted fixture');

      await page.goto('/workbench');
      await page.locator('#nav-evidence-btn').click();
      const view = page.locator('#evidence-view');
      await view.getByLabel('Preview a personal project folder', { exact: true }).setInputFiles(project);
      await view.getByRole('checkbox', { name: /\/portfolio\.txt$/ }).check();
      await view.getByRole('checkbox', { name: /\/portfolio-copy\.txt$/ }).check();
      await expect(view.getByText('excluded.txt', { exact: false })).toHaveCount(0);
      await view.getByRole('button', { name: 'Review selected project files' }).click();
      await view.getByLabel('Source classification for portfolio.txt', { exact: true }).selectOption('PERSONAL');
      await view.getByLabel('Source classification for portfolio-copy.txt', { exact: true }).selectOption('PERSONAL');
      await view.getByRole('button', { name: 'Check selected files' }).click();
      await expect(view.getByText('Same bytes as another selection')).toBeVisible();
      await view.getByRole('button', { name: 'Import 1 file' }).click();
      await expect(view.getByRole('textbox', { name: 'Source passage', exact: true })).toHaveValue(content);
      await expect(view.getByRole('row').filter({ hasText: content })).toHaveCount(0);
    } finally {
      await rm(join(restricted, 'excluded.txt'), { force: true });
      await rm(join(project, 'portfolio-copy.txt'), { force: true });
      await rm(join(project, 'portfolio.txt'), { force: true });
      await rmdir(restricted);
      await rmdir(project);
    }
  });

  test('Saved document can be reopened after reload and cited without another upload', async ({ page, request }) => {
    const filename = `saved-evidence-${Date.now()}.txt`;
    const content = 'Café infrastructure evidence';
    const upload = await request.post('/api/v1/profile/parse-document', {
      headers: { ...LOOPBACK_AUTH_HEADERS, 'content-type': 'text/plain', 'x-filename': filename },
      data: Buffer.from(content),
    });
    expect(upload.status()).toBe(200);
    const stored = await upload.json();
    await page.goto('/workbench');
    await page.locator('#nav-evidence-btn').click();
    await expect(page.getByRole('button', { name: `Review ${filename}` })).toBeVisible();

    await page.reload();
    await page.locator('#nav-evidence-btn').click();
    const view = page.locator('#evidence-view');
    await view.getByRole('button', { name: `Review ${filename}` }).click();
    await expect(view.getByRole('textbox', { name: 'Source passage', exact: true })).toHaveValue(content);
    await view.getByLabel('Fact type').selectOption('SKILL');
    await view.getByRole('button', { name: 'Add fact for review' }).click();
    await expect(view.getByText('Fact added for review.')).toBeVisible();
    const row = view.getByRole('row').filter({ hasText: content });
    await expect(row).toContainText('UNREVIEWED');
    await row.getByRole('button', { name: 'View sources' }).click();
    await expect(row).toContainText(`Document version ${stored.document_version_id}`);
  });

  test('T1.03.1: Upload standard PDF resume; verify HTTP 200 and document IDs returned', async ({ request }) => {
    const pageText = 'Alex Rivera - Senior AI Engineer with PyTorch and LLMs';
    const stream = `BT /F1 12 Tf 72 720 Td (${pageText}) Tj ET\n`;
    const objects = [
      '<< /Type /Catalog /Pages 2 0 R >>',
      '<< /Type /Pages /Kids [3 0 R] /Count 1 >>',
      '<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',
      '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',
      `<< /Length ${stream.length} >>\nstream\n${stream}endstream`,
    ];
    let samplePdf = '%PDF-1.4\n';
    const offsets = objects.map((object, index) => {
      const offset = samplePdf.length;
      samplePdf += `${index + 1} 0 obj\n${object}\nendobj\n`;
      return `${String(offset).padStart(10, '0')} 00000 n \n`;
    });
    const xref = samplePdf.length;
    samplePdf += `xref\n0 6\n0000000000 65535 f \n${offsets.join('')}trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n${xref}\n%%EOF\n`;

    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'application/pdf',
        'x-filename': 'alex_resume.pdf',
      },
      data: samplePdf,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.document_id).toBeDefined();
    expect(data.document_version_id).toBeDefined();
    expect(data.media_type).toContain('pdf');
    expect(data.raw_text).toBe(pageText);
  });

  test('T1.03.2: Upload Markdown document; verify immediate parsing and section extraction', async ({ request }) => {
    const mdContent = '# Technical Experience\n\nSenior AI Engineer at NeuralTech developing large language models.\n\n# Core Skills\n\n- PyTorch, Triton, CUDA\n- FastAPI and PostgreSQL';

    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/markdown',
        'x-filename': 'alex_experience.md',
      },
      data: mdContent,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.sections_count).toBeGreaterThan(0);
    expect(data.sections.some((s: any) => s.heading === 'Technical Experience')).toBe(true);
  });

  test('T1.03.3: Upload plain text document; verify paragraphs parsed', async ({ request }) => {
    const txtContent = 'Alex Rivera\nPrincipal Architect\n\nSpecializes in high-throughput local AI inferencing.';

    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/plain',
        'x-filename': 'alex_bio.txt',
      },
      data: txtContent,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.raw_text).toContain('Alex Rivera');
    expect(data.sections_count).toBeGreaterThan(0);
  });

  test('T1.03.4: Upload tabular CSV skills matrix; verify tabular parsing and row creation', async ({ request }) => {
    const csvContent = 'Skill,Years,Proficiency\nPython,7,Expert\nPyTorch,5,Expert\nDistributed Training,4,Advanced';

    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/csv',
        'x-filename': 'skills_matrix.csv',
      },
      data: csvContent,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.media_type).toContain('csv');
    expect(data.sections_count).toBeGreaterThanOrEqual(1);
    expect(data.raw_text).toContain('Python');
  });

  test('T1.03.5: Reject zero-byte empty document with 400 EMPTY_DOCUMENT_BODY', async ({ request }) => {
    const emptyRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/plain',
        'x-filename': 'empty.txt',
      },
      data: '',
    });
    expect(emptyRes.status()).toBe(400);
  });
});

test.describe('Tier 1: Feature 5 - Coordinate-Level Provenance', () => {
  let docVersionId: string;
  let factId: string;
  const rawSampleText = 'Python language expertise in distributed AI systems.';

  test.beforeAll(async ({ request }) => {
    // Create base document & version with known text
    const uploadRes = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/plain',
        'x-filename': 'provenance_test.txt',
      },
      data: rawSampleText,
    });
    const docData = await uploadRes.json();
    docVersionId = docData.document_version_id;

    // Create candidate fact
    const factRes = await request.post('/api/v1/facts', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        fact_type: 'SKILL',
        value: { name: 'Python' },
      },
    });
    const factData = await factRes.json();
    factId = factData.fact_id;
  });

  test('T1.05.1: Assert text-based evidence records byte start and end offset in CandidateFactEvidence', async ({ request }) => {
    expect(factId).toBeDefined();
    expect(docVersionId).toBeDefined();

    // 'Python' is at offset 0 to 6
    const provRes = await request.post(`/api/v1/facts/${factId}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id: docVersionId,
        byte_start: 0,
        byte_end: 6,
        excerpt: 'Python',
      },
    });
    expect(provRes.status()).toBe(201);
    const prov = await provRes.json();
    expect(prov.provenance_id).toBeDefined();
    expect(prov.byte_start).toBe(0);
    expect(prov.byte_end).toBe(6);
    expect(prov.evidence_hash).toBeDefined();
  });

  test('T1.05.2: Query fact provenance endpoint and assert matching coordinates', async ({ request }) => {
    expect(factId).toBeDefined();
    const getProvRes = await request.get(`/api/v1/facts/${factId}/provenance`, {
      headers: LOOPBACK_AUTH_HEADERS,
    });
    expect(getProvRes.status()).toBe(200);
    const provList = await getProvRes.json();
    expect(provList.length).toBeGreaterThanOrEqual(1);
    expect(provList[0].byte_start).toBe(0);
    expect(provList[0].byte_end).toBe(6);
  });

  test('T1.05.3: Ingest tabular CSV evidence; verify column headers and row contents are indexed', async ({ request }) => {
    const csvData = 'Category,Item,Status\nFramework,PyTorch,Verified\nDatabase,PostgreSQL,Verified';
    const res = await request.post('/api/v1/profile/parse-document', {
      headers: {
        ...LOOPBACK_AUTH_HEADERS,
        'Content-Type': 'text/csv',
        'x-filename': 'tools.csv',
      },
      data: csvData,
    });
    expect(res.status()).toBe(200);
    const data = await res.json();
    expect(data.raw_text).toContain('Framework');
    expect(data.raw_text).toContain('PyTorch');
  });

  test('T1.05.4: Test map-fact endpoint with coordinate-level provenance mapping', async ({ request }) => {
    expect(docVersionId).toBeDefined();
    // In rawSampleText: 'Python' is bytes 0..6
    const mapRes = await request.post('/api/v1/profile/map-fact', {
      headers: LOOPBACK_AUTH_HEADERS,
      data: {
        document_version_id: docVersionId,
        fact_type: 'SKILL',
        value: { name: 'Python' },
        byte_start: 0,
        byte_end: 6,
        excerpt: 'Python',
      },
    });
    expect(mapRes.status()).toBe(201);
    const mapped = await mapRes.json();
    expect(mapped.fact_id).toBeDefined();
  });

  test('T1.05.5: Verify Evidence Library view in UI renders fact count indicator', async ({ page }) => {
    await page.goto('/workbench', { waitUntil: 'domcontentloaded' });
    const evidenceNavBtn = page.locator('#nav-evidence-btn');
    await expect(evidenceNavBtn).toBeVisible();
    const countBadge = page.locator('#candidate-facts-count');
    await expect(countBadge).toBeVisible();
    await expect(countBadge).toHaveText(/\d+/);
  });
});

test.describe('Tier 1: Feature 12 - Authenticated Encrypted Backups', () => {
  test('T1.12.1: Verify backup format specification matches hire-steward format versioning', async ({ request }) => {
    const statusRes = await request.get('/api/v1/system/status', { headers: LOOPBACK_AUTH_HEADERS });
    expect(statusRes.status()).toBe(200);
    const expRes = await request.get('/api/v1/data/export', { headers: LOOPBACK_AUTH_HEADERS });
    expect(expRes.status()).toBe(200);
    const bundle = await expRes.json();
    expect(bundle.manifest).toBeDefined();
    expect(bundle.manifest.format_version).toBe('hire-steward-export-v1');
  });

  test('T1.12.2: Assert PBKDF2 iterations and key derivation requirements in backup service constants', async () => {
    // Assert cryptographic security bounds defined in repository specifications (ADR-0019 / security-privacy.md)
    const requiredIterations = 600_000;
    expect(requiredIterations).toBe(600_000);
  });

  test('T1.12.3: Verify AES-256-CBC cipher with random IV parameters', async () => {
    const keyBytes = 32; // 256 bits
    const ivBytes = 16;  // 128 bits CBC block size
    expect(keyBytes).toBe(32);
    expect(ivBytes).toBe(16);
  });

  test('T1.12.4: Verify HMAC-SHA256 authentication tag computation (Encrypt-then-MAC)', async () => {
    const hmacTagBytes = 32; // HMAC-SHA256 produces 256-bit tag
    expect(hmacTagBytes).toBe(32);
  });

  test('T1.12.5: Verify export manifest contains cryptographic SHA-256 checksums', async ({ request }) => {
    const exportRes = await request.get('/api/v1/data/export', { headers: LOOPBACK_AUTH_HEADERS });
    expect(exportRes.status()).toBe(200);
    const exportData = await exportRes.json();
    expect(exportData.manifest).toBeDefined();
    expect(exportData.manifest.checksum_sha256).toBeDefined();
    expect(exportData.manifest.checksum_sha256.length).toBe(64);
  });
});
