import { test, expect } from '@playwright/test';
import { randomUUID } from 'node:crypto';
import { LOOPBACK_AUTH_HEADERS } from '../helpers/auth_headers';

test('Tier 4: Browser portability export, integrity failure and verified restore', async ({ page, request }, testInfo) => {
  test.slow(); // The populated full suite restores all imported entities in one transaction.
  const evidenceText = 'Synthetic backup evidence for the isolated browser run.\n'.repeat(4000);
  const seeded = await request.post('/api/v1/profile/parse-document', {
    headers: { ...LOOPBACK_AUTH_HEADERS, 'Content-Type': 'application/octet-stream', 'x-filename': 'backup-evidence.txt' },
    data: Buffer.from(evidenceText),
  });
  expect(seeded.status()).toBe(200);
  const practiceQuestion = `How do you validate a Hire-Steward recovery rehearsal? ${randomUUID()}`;
  const practiceAnswer = 'I verify the archive, check the recovered rows and rehearse the rollback.';
  const practice = await request.post('/api/v1/interview/evaluate', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: { question_id: 'backup-rehearsal', question_text: practiceQuestion, candidate_answer: practiceAnswer },
  });
  expect(practice.status()).toBe(200);
  const practiceId = (await practice.json()).attempt_id;

  const posting = await request.post('/api/v1/jobs/intake', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: { title: 'AI Engineer', description: `Synthetic recovery posting ${randomUUID()}` },
  });
  expect(posting.status()).toBe(201);
  const tracked = await request.post('/api/v1/applications/track', {
    headers: LOOPBACK_AUTH_HEADERS,
    data: { job_posting_id: (await posting.json()).id },
  });
  expect(tracked.status()).toBe(201);
  const { id: applicationId, version: applicationVersion } = await tracked.json();

  await page.goto('/workbench');
  await page.locator('#nav-portability-btn').click();
  const portability = page.locator('#portability-view');
  await portability.getByRole('button', { name: 'Export JSON bundle' }).click();
  const exportField = portability.getByRole('textbox', { name: 'Export bundle JSON', exact: true });
  await expect(exportField).toHaveValue(/hire-steward-export-v1/);
  const exported = await exportField.inputValue();
  const bundle = JSON.parse(exported);
  expect(bundle.manifest.checksum_sha256).toMatch(/^[a-f0-9]{64}$/);
  expect(bundle.interview_attempts).toEqual(expect.arrayContaining([
    expect.objectContaining({ id: practiceId, candidate_answer: practiceAnswer }),
  ]));

  const downloadPromise = page.waitForEvent('download');
  await portability.getByRole('button', { name: 'Download File' }).click();
  const download = await downloadPromise;
  expect(download.suggestedFilename()).toMatch(/^hire-steward-export-\d{4}-\d{2}-\d{2}\.json$/);
  const stream = await download.createReadStream();
  if (!stream) throw new Error('The exported backup download could not be read.');
  const chunks: Buffer[] = [];
  for await (const chunk of stream) chunks.push(Buffer.from(chunk));
  const downloaded = Buffer.concat(chunks);
  expect(downloaded.toString()).toBe(exported);
  expect(downloaded.length).toBeGreaterThan(200_000);
  const backupPath = await download.path();
  await download.saveAs(testInfo.outputPath('downloaded-backup.json'));

  const recorded = await request.post(`/api/v1/applications/${applicationId}/confirm-submission`, {
    headers: LOOPBACK_AUTH_HEADERS,
    data: {
      expected_version: applicationVersion,
      resume_markdown: 'Synthetic submitted resume kept when an older archive is restored.',
      notes: 'Local recovery fixture',
    },
  });
  expect(recorded.status()).toBe(200);
  const submitted = await recorded.json();

  const importFile = portability.getByLabel('Open workspace JSON file');
  const preview = portability.getByRole('button', { name: 'Dry-Run Import Preview' });
  const commit = portability.getByRole('button', { name: 'Commit Verified Restore' });
  const tampered = { ...bundle, candidate_facts: [...bundle.candidate_facts, { id: 'tampered-fact' }] };

  await importFile.setInputFiles(backupPath);
  await expect(preview).toBeEnabled();
  await preview.click();
  await expect(commit).toBeVisible();
  await expect(portability.getByText(/destination will preserve .*tracked applications/i)).toBeVisible();
  await importFile.setInputFiles({
    name: 'tampered-backup.json',
    mimeType: 'application/json',
    buffer: Buffer.from(JSON.stringify(tampered)),
  });
  await expect(commit).toHaveCount(0);
  const [tamperedPreview] = await Promise.all([
    page.waitForResponse((response) =>
      new URL(response.url()).pathname === '/api/v1/data/import/preview' && response.request().method() === 'POST',
    ),
    preview.click(),
  ]);
  expect(tamperedPreview.status()).toBe(200);
  expect(await tamperedPreview.json()).toMatchObject({ is_valid: false, checksum_verified: false });
  await expect(portability.getByRole('alert')).toContainText(/checksum/i);
  await expect(commit).toHaveCount(0);

  await importFile.setInputFiles(backupPath);
  await preview.click();
  const [restored] = await Promise.all([
    page.waitForResponse((response) =>
      new URL(response.url()).pathname === '/api/v1/data/import/commit' && response.request().method() === 'POST',
    ),
    commit.click(),
  ]);
  expect(restored.status()).toBe(200);
  expect((await restored.json()).restored_counts.interview_attempts).toBeGreaterThan(0);
  await expect(portability.getByRole('status')).toHaveText(/Import committed successfully.*COMPLETED/);
  const current = await request.get(`/api/v1/applications/${applicationId}`, { headers: LOOPBACK_AUTH_HEADERS });
  expect(current.status()).toBe(200);
  expect(await current.json()).toMatchObject({
    status: 'APPLIED',
    version: submitted.version,
    applied_at: submitted.applied_at,
    submitted_resume_snapshot: submitted.submitted_resume_snapshot,
    submitted_resume_sha256: submitted.submitted_resume_sha256,
  });

  await page.locator('#nav-interview-btn').click();
  const savedRow = page.locator('#interview-history-table').getByRole('row').filter({ hasText: practiceQuestion });
  const savedAttempt = savedRow.getByText(practiceQuestion);
  await expect(savedAttempt).toBeVisible();
  await savedAttempt.click();
  await expect(savedRow.getByText(practiceAnswer)).toBeVisible();

  await page.locator('#nav-system-btn').click();
  const system = page.locator('#system-view');
  await expect(system.getByRole('heading', { name: /Operational Health/i })).toBeVisible();
});
