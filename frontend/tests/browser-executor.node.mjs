import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { createServer } from 'node:http';
import { test } from 'node:test';
import { chromium } from '@playwright/test';
import { executeForm } from '../server/browser-executor.mjs';

test('inspects and submits the exact reviewed payload once to a real loopback employer', async (t) => {
  const records = [];
  const pdf = Buffer.from('%PDF-1.4 synthetic attachment');
  let form = `<html><body><main data-hire-steward-form="1" data-employer="Example" data-posting="123">
    <p>Example uses only the information in this application.</p>
    <form method="post" action="/apply" enctype="multipart/form-data">
    <label>Full name <input name="name" required></label>
    <label>Email <input name="email" type="email" required></label>
    <label>Résumé <input name="resume" type="file" accept="application/pdf" required></label>
    <label>Cover letter <input name="cover_letter" type="file" accept="application/pdf" required></label>
    <button type="submit">Submit application</button></form></main></body></html>`;
  let dropReceipt = false;
  let reject = false;
  let formRedirect = false;
  const employer = createServer(async (request, response) => {
    if (request.method === 'GET') {
      if (formRedirect) return response.writeHead(302, { Location: 'https://blocked.invalid/apply' }).end();
      response.writeHead(200, { 'Content-Type': 'text/html' }).end(form);
      return;
    }
    const chunks = [];
    for await (const chunk of request) chunks.push(chunk);
    const body = await new Response(Buffer.concat(chunks), { headers: request.headers }).formData();
    records.push({ name: body.get('name'), email: body.get('email'),
      resume: Buffer.from(await body.get('resume').arrayBuffer()),
      coverLetter: Buffer.from(await body.get('cover_letter').arrayBuffer()) });
    if (dropReceipt) return response.destroy();
    if (reject) return response.writeHead(422, { 'Content-Type': 'text/html' }).end('Validation error');
    response.writeHead(201, { 'Content-Type': 'text/html' }).end(
      '<output data-browser-receipt="test-receipt-1" data-posting="123">Application received</output>',
    );
  });
  await new Promise((resolve) => employer.listen(0, '127.0.0.1', resolve));
  t.after(() => employer.close());
  const url = `http://127.0.0.1:${employer.address().port}/apply`;
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  t.after(() => browser.close());
  const input = { url, employer: 'Example', posting: '123', name: 'Test Candidate', email: 'applicant@example.test',
    resume: pdf.toString('base64'), cover_letter: pdf.toString('base64') };
  const preview = await executeForm(browser, input);
  assert.equal(preview.status, 'PREVIEW');
  assert.equal(records.length, 0);
  const dispatch = { ...input, form_sha256: preview.form_sha256 };
  const submitted = await executeForm(browser, dispatch);
  assert.equal(submitted.status, 'CONFIRMED');
  assert.equal(submitted.receipt, 'test-receipt-1');
  assert.deepEqual(records, [{ name: input.name, email: input.email, resume: pdf, coverLetter: pdf }]);
  assert.equal(submitted.receipt_sha256.length, createHash('sha256').digest('hex').length);

  dropReceipt = true;
  assert.equal((await executeForm(browser, dispatch)).status, 'CONFIRMATION_UNKNOWN');
  assert.equal(records.length, 2);
  dropReceipt = false;
  reject = true;
  assert.equal((await executeForm(browser, dispatch)).status, 'CONFIRMATION_UNKNOWN');
  assert.equal(records.length, 3);
  formRedirect = true;
  assert.equal((await executeForm(browser, input)).status, 'ACTION_NEEDED');
  assert.equal(records.length, 3);
  formRedirect = false;
  const original = form;
  for (const unsupported of [
    original.replace('type="submit"', 'type="submit" disabled'),
    original.replace('</main>', '<iframe src="https://blocked.invalid"></iframe></main>'),
    original.replace('</main>', '<dialog open>Enter an OTP</dialog></main>'),
    original.replace('</main>', '<div><template shadowrootmode="closed">Terms</template></div></main>'),
    original.replace('</form>', '<textarea name="legal" required></textarea></form>'),
  ]) {
    form = unsupported;
    assert.equal((await executeForm(browser, input)).status, 'ACTION_NEEDED');
  }
  form = original;
  form = form.replace('Example uses only the information in this application.', 'Changed privacy policy.');
  assert.equal((await executeForm(browser, dispatch)).status, 'ACTION_NEEDED');
  assert.equal(records.length, 3);
  form = form.replace('<button', '<input type="hidden" name="legal" value="yes" required><button');
  assert.equal((await executeForm(browser, input)).status, 'ACTION_NEEDED');
  assert.equal(records.length, 3);
  await assert.rejects(() => executeForm(browser, { ...input, url: 'https://blocked.invalid/apply' }), /NOT_PERMITTED/);
});

test('reviews both interactive steps, resumes the employer draft, and sends only the approved values', async (t) => {
  const records = [];
  const requests = [];
  const pdf = Buffer.from('%PDF-1.4 synthetic attachment');
  const start = '<main data-hire-steward-form="2" data-employer="Example" data-posting="123">';
  let needsHelp = true;
  let disclosure = 'Store both reviewed PDFs with the application.';
  let extraField = '';
  const employer = createServer(async (request, response) => {
    requests.push([request.method, request.url]);
    response.setHeader('Content-Type', 'text/html');
    if (request.method === 'GET' && request.url === '/draft') {
      return response.end(needsHelp ? `${start}<p data-human-verification="LOGIN">Sign in to resume</p></main>` :
        `${start}<p>Review your employer draft.</p><a rel="next" href="/draft?step=documents">Continue to documents</a></main>`);
    }
    if (request.method === 'GET' && request.url === '/draft?step=assistance') {
      needsHelp = false;
      return response.end('The candidate completed a synthetic portal challenge.');
    }
    if (request.method === 'GET' && request.url === '/draft?step=documents') {
      await new Promise((resolve) => setTimeout(resolve, 30));
      return response.end(`${start}<p>${disclosure}</p>
        <form method="post" action="/draft" enctype="multipart/form-data">
        <label>Full name <input name="name" required></label>
        <label>Email <input name="email" type="email" required></label>
        <label>Search for a delivery channel <input name="contact_channel" list="channels" required></label>
        <datalist id="channels"><option value="email">Email</option></datalist>
        <label>Packet format <select name="attachment_format" required><option value="">Choose format</option><option value="pdf">PDF</option></select></label>
        <label>Attach both reviewed documents <input name="include_cover_letter" type="checkbox" value="yes" required></label>
        <label>Reply by email <input name="reply_channel" type="radio" value="email" required></label>
        <label>Résumé <input name="resume" type="file" accept="application/pdf" required></label>
        <details data-hire-steward-when="include_cover_letter"><summary>Cover letter attachment</summary>
        <label>Cover letter <input name="cover_letter" type="file" accept="application/pdf" required></label></details>
        ${extraField}<button type="submit">Submit application</button></form></main>`);
    }
    if (request.method === 'POST' && request.url === '/draft') {
      const chunks = [];
      for await (const chunk of request) chunks.push(chunk);
      const body = await new Response(Buffer.concat(chunks), { headers: request.headers }).formData();
      const entries = await Promise.all([...body].map(async ([key, value]) => [key,
        typeof value === 'string' ? value : Buffer.from(await value.arrayBuffer())]));
      records.push(Object.fromEntries(entries));
      return response.writeHead(201).end('<output data-browser-receipt="interactive-123" data-posting="123">Received</output>');
    }
    return response.writeHead(404).end();
  });
  await new Promise((resolve) => employer.listen(0, '127.0.0.1', resolve));
  t.after(() => employer.close());
  const browser = await chromium.launch({ channel: 'chrome', headless: true });
  t.after(() => browser.close());
  const url = `http://127.0.0.1:${employer.address().port}/draft`;
  const input = { url, employer: 'Example', posting: '123', name: 'Test Candidate', email: 'candidate@example.test',
    resume: pdf.toString('base64'), cover_letter: pdf.toString('base64') };

  const interrupted = await executeForm(browser, input);
  assert.deepEqual(interrupted, { status: 'ACTION_NEEDED', reason: 'BROWSER_LOGIN_REQUIRED', action_url: `${url}?step=assistance` });
  const candidate = await browser.newContext();
  try {
    const page = await candidate.newPage();
    await page.goto(interrupted.action_url);
  } finally {
    await candidate.close();
  }
  const preview = await executeForm(browser, input);
  assert.equal(preview.status, 'PREVIEW');
  assert.match(preview.disclosure, /Review your employer draft[\s\S]*Store both reviewed PDFs/);
  const dispatch = { ...input, form_sha256: preview.form_sha256 };
  disclosure = 'A different disclosure.';
  assert.equal((await executeForm(browser, dispatch)).status, 'ACTION_NEEDED');
  disclosure = 'Store both reviewed PDFs with the application.';
  extraField = '<label>Legal terms acceptance <input type="checkbox" name="legal" required></label>';
  assert.equal((await executeForm(browser, input)).status, 'ACTION_NEEDED');
  extraField = '';
  assert.equal(records.length, 0);

  extraField = '<label>Preferred technology <select name="question_technology" required>'
    + '<option value="">Choose</option><option value="Python">Python</option></select></label>'
    + '<label>Describe your experience <textarea name="question_experience" required minlength="8"></textarea></label>';
  const screening = { ...input, screening_answers: [] };
  const missing = await executeForm(browser, screening);
  assert.equal(missing.reason, 'BROWSER_SCREENING_ANSWER_REQUIRED');
  assert.match(missing.form_sha256, /^[a-f0-9]{64}$/);
  assert.equal(records.length, 0);
  const answered = { ...screening, screening_answers: [
    { question: 'Preferred technology', answer: 'Python' },
    { question: 'Describe your experience', answer: 'Built internal tools.' },
  ] };
  const screeningReview = await executeForm(browser, answered);
  assert.equal(screeningReview.status, 'PREVIEW');
  assert.deepEqual(screeningReview.fields.filter((field) => field.answer).map((field) => field.answer),
    ['Python', 'Built internal tools.']);
  const screeningDispatch = { ...answered, form_sha256: screeningReview.form_sha256 };
  extraField = extraField.replace('Describe your experience', 'Describe your management experience');
  assert.equal((await executeForm(browser, screeningDispatch)).status, 'ACTION_NEEDED');
  assert.equal(records.length, 0);
  extraField = extraField.replace('Describe your management experience', 'Describe your experience');
  const invalidInput = { ...answered, screening_answers: [
    answered.screening_answers[0], { question: 'Describe your experience', answer: '' },
  ] };
  const invalidReview = await executeForm(browser, invalidInput);
  assert.equal((await executeForm(browser, { ...invalidInput, form_sha256: invalidReview.form_sha256 })).reason,
    'BROWSER_FORM_VALIDATION_FAILED');
  assert.equal(records.length, 0);
  const screened = await executeForm(browser, screeningDispatch);
  assert.equal(screened.status, 'CONFIRMED');
  assert.equal(records[0].question_technology, 'Python');
  assert.equal(records[0].question_experience, 'Built internal tools.');
  assert.deepEqual(records[0].resume, pdf);
  assert.deepEqual(records[0].cover_letter, pdf);
  records.length = 0;
  extraField = '';

  const sent = await executeForm(browser, dispatch);
  assert.equal(sent.status, 'CONFIRMED');
  assert.equal(sent.receipt, 'interactive-123');
  assert.deepEqual(records, [{ name: input.name, email: input.email, contact_channel: 'email', attachment_format: 'pdf',
    include_cover_letter: 'yes', reply_channel: 'email', resume: pdf, cover_letter: pdf }]);
  assert.equal(requests.filter(([method, path]) => method === 'GET' && path === '/draft?step=assistance').length, 1);

  const denied = await executeForm(browser, dispatch, async () => false);
  assert.equal(denied.reason, 'BROWSER_DISPATCH_NOT_AUTHORIZED');
  const interruptedBeforePost = await executeForm(browser, dispatch, async () => {
    await browser.close();
    return false;
  });
  assert.equal(interruptedBeforePost.status, 'ACTION_NEEDED');
  assert.equal(records.length, 1);
});
