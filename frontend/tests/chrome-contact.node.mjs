import test from 'node:test';
import assert from 'node:assert/strict';
import { readFile } from 'node:fs/promises';
import { runInNewContext } from 'node:vm';
import { webcrypto } from 'node:crypto';
import { chromium } from '@playwright/test';
import { readLeverContactForm } from '../../extension/lever-contact.js';

const formUrl = 'https://jobs.lever.co/fixture/88715232-2405-4df3-8009-dd063437e39e/apply';

test('extension pairing checks origin and consumes the hosted preview exactly once', async () => {
  const nonce = 'a'.repeat(32);
  const digest = 'b'.repeat(64);
  const origin = 'http://127.0.0.1:18797';
  const storage = { pairing: { nonce, origin, expires: Date.now() + 120_000 } };
  const handlers = {};
  const popupUrl = 'chrome-extension://fixture/popup.html';
  const worker = await readFile(new URL('../../extension/worker.js', import.meta.url), 'utf8');
  runInNewContext(worker, { chrome: {
    storage: { session: {
      get: async (key) => ({ [key]: storage[key] }),
      set: async (next) => Object.assign(storage, next),
      remove: async (keys) => { for (const key of Array.isArray(keys) ? keys : [keys]) delete storage[key]; },
    } },
    runtime: {
      id: 'fixture', getURL: () => popupUrl,
      onMessage: { addListener: (browserHandler) => { handlers.popup = browserHandler; } },
      onMessageExternal: { addListener: (browserHandler) => { handlers.external = browserHandler; } },
    },
  }, URL });
  const message = {
    type: 'hire-steward-lever-contact-v1', nonce,
    packet: { destination: formUrl, employer: 'fixture', posting_id: formUrl.split('/')[4],
      name: 'Candidate', email: 'candidate@example.test', expires_at_ms: Date.now() + 60_000,
      packet_fingerprint: digest, resume_sha256: digest, cover_letter_sha256: digest, approved_answers: [] },
  };
  const send = (channel, data, sender) => new Promise((resolve) => handlers[channel](data, sender, resolve));
  assert.equal((await send('external', message, { origin, url: origin + '/', frameId: 7 })).ok, false);
  assert.equal((await send('external', message, { origin: 'https://jobs.lever.co', url: formUrl, frameId: 0 })).ok, false);
  assert.equal((await send('external', message, { origin: 'http://127.0.0.1:8797', url: 'http://127.0.0.1:8797/', frameId: 0 })).ok, false);
  const sensitive = { ...message, packet: { ...message.packet, approved_answers: [
      { question: 'Are you authorized to work?', answer: 'Yes', category: 'general' },
  ] } };
  assert.equal((await send('external', sensitive, { origin, url: origin + '/', frameId: 0 })).ok, false);
  assert.equal((await send('external', message, { origin, url: origin + '/', frameId: 0 })).ok, true);
  assert.equal((await send('external', message, { origin, url: origin + '/', frameId: 0 })).ok, false);
  const sender = { id: 'fixture', url: popupUrl };
  const claim = { type: 'take-hosted-preview', fingerprint: digest };
  const checkpoint = { question: 'Which work schedule do you prefer?', form_sha256: 'd'.repeat(64) };
  const progress = { type: 'save-form-progress', fingerprint: digest, action: 'CHROME_REQUIRED_FIELDS', checkpoint };
  const getProgress = { type: 'hire-steward-form-progress-v1', fingerprint: digest };
  assert.equal((await send('popup', { ...progress, action: 'APPLIED' }, sender)).ok, false);
  assert.equal((await send('popup', progress, sender)).ok, true);
  assert.equal((await send('popup', claim, sender)).preview.destination, formUrl);
  assert.equal((await send('popup', claim, sender)).ok, false);
  const report = await send('external', getProgress, { origin, url: origin + '/', frameId: 0 });
  assert.equal(report.action, 'CHROME_REQUIRED_FIELDS');
  assert.equal(report.checkpoint.question, checkpoint.question);
  assert.equal(report.checkpoint.form_sha256, checkpoint.form_sha256);
  assert.equal((await send('external', { ...getProgress, fingerprint: 'c'.repeat(64) }, { origin, url: origin + '/', frameId: 0 })).ok, false);
  assert.equal((await send('external', getProgress, { origin: 'http://127.0.0.1:8797', url: 'http://127.0.0.1:8797/', frameId: 0 })).ok, false);
  assert.equal((await send('popup', { type: 'disconnect' }, sender)).ok, true);
  assert.equal((await send('external', getProgress, { origin, url: origin + '/', frameId: 0 })).ok, false);
});

async function runPairPopup(tabUrl) {
  const elements = Object.fromEntries(['pair', 'pairing', 'code', 'open', 'inspect', 'proposal', 'fill', 'disconnect', 'status']
    .map(id => [id, { hidden: false, value: '', textContent: '', handlers: {}, addEventListener(type, callback) { this.handlers[type] = callback; }, focus() {}, select() {}, replaceChildren() {} }]));
  const storage = {};
  const popupModule = await readFile(new URL('../../extension/popup.js', import.meta.url), 'utf8');
  const popup = popupModule.replace("import { readLeverContactForm } from './lever-contact.js';", '');
  assert.notEqual(popup, popupModule, 'the popup import was not the expected module boundary');
  runInNewContext(popup, {
    document: { getElementById: id => elements[id] },
    URL,
    crypto: webcrypto,
    chrome: {
      tabs: { query: async () => [{ url: tabUrl }] },
      storage: {
        session: {
          get: async key => ({ [key]: storage[key] }),
          set: async value => Object.assign(storage, value),
          remove: async keys => { for (const key of Array.isArray(keys) ? keys : [keys]) delete storage[key]; },
        },
        onChanged: { addListener() {} },
      },
      runtime: { id: 'fixture', sendMessage: async () => ({ ok: true }) },
    },
  });
  await elements.pair.handlers.click();
  return { elements, storage };
}

test('extension pairing binds to the active custom-port workbench origin', async () => {
  const { elements, storage } = await runPairPopup('http://127.0.0.1:18797/');
  assert.equal(storage.pairing.origin, 'http://127.0.0.1:18797');
  assert.match(elements.status.textContent, /127\.0\.0\.1:18797/);
  assert.match(elements.code.value, /^fixture:[a-f0-9]{32}$/);
});

test('extension refuses to generate a pairing code from a non-workbench destination', async () => {
  const { elements, storage } = await runPairPopup('https://jobs.lever.co/board/posting/apply');
  assert.equal(storage.pairing, undefined);
  assert.equal(elements.code.value, '');
  assert.match(elements.status.textContent, /loopback workbench URL/);
});

test('candidate contact preview binds one document and refuses drift or conflicting values', async () => {
  const browser = await chromium.launch({ channel: 'chrome' });
  try {
    const context = await browser.newContext({ offline: true, serviceWorkers: 'block' });
    const page = await context.newPage();
    let postCount = 0;
    await context.route('**/*', async (route) => {
      if (route.request().method() !== 'GET') {
        postCount += 1;
        return route.abort();
      }
      if (route.request().url() !== formUrl) return route.abort();
      return route.fulfill({ contentType: 'text/html; charset=utf-8', body: `
        <form action="${formUrl}" method="post" enctype="multipart/form-data">
          <label>Full name <input name="name" required></label>
          <label>Email address <input type="email" name="email" required></label>
          <label>Résumé <input type="file" name="resume" required></label>
          <label>Cover letter <input type="file" name="cover_letter" required></label>
          <label>Describe your Python architecture experience? <textarea name="experience" required></textarea></label>
          <label>Years of software engineering experience? <select name="years" required><option></option><option value="3-5">3-5 years</option></select></label>
          <fieldset><legend>Are you willing to relocate?</legend>
            <label><input type="radio" name="relocate" value="yes">Yes</label>
            <label><input type="radio" name="relocate" value="no">No</label>
          </fieldset>
          <label>Do you prefer remote roles? <input type="checkbox" name="remote"></label>
          <label>Work authorization details <textarea name="authorization" required></textarea></label>
          <label>Portfolio URL <input type="url" name="portfolio" required></label>
          <button type="submit">Submit</button>
        </form>` });
    });
    await page.goto(formUrl);
    const candidate = { name: 'Candidate', email: 'candidate@example.test', approved_answers: [
      { question: 'Describe your Python architecture experience?', answer: 'Built a typed API with verified project evidence.', category: 'technical' },
      { question: 'Years of software engineering experience?', answer: '3-5 years', category: 'experience' },
      { question: 'Are you willing to relocate?', answer: 'No', category: 'situational' },
      { question: 'Do you prefer remote roles?', answer: 'yes', category: 'situational' },
    ] };
    const inspect = () => page.evaluate(readLeverContactForm, { destination: formUrl, candidate });
    const preview = await inspect();
    assert.deepEqual(preview.proposals.map(({ label, value }) => [label, value]), [
      ['Full name', 'Candidate'], ['Email address', 'candidate@example.test'],
      ['Describe your Python architecture experience?', 'Built a typed API with verified project evidence.'],
      ['Years of software engineering experience?', '3-5'],
      ['Are you willing to relocate?', 'no'], ['Do you prefer remote roles?', 'true'],
    ]);
    assert.deepEqual(preview.required, ['Résumé', 'Cover letter', 'Work authorization details', 'Portfolio URL']);
    assert.deepEqual(preview.attachments, ['Résumé', 'Cover letter']);
    assert.equal(await page.locator('[name="name"]').inputValue(), '');
    const fill = (approved) => page.evaluate(readLeverContactForm, { destination: formUrl, approved });
    const authorization = { ...candidate, destination: formUrl, schema: preview.schema, expires: Date.now() + 60_000 };
    await page.locator('[name="name"]').fill('Existing name');
    assert.equal(await fill(authorization), null);
    await page.locator('[name="name"]').fill('');
    await page.locator('[name="email"]').evaluate((field) => field.required = false);
    assert.equal(await fill(authorization), null);
    assert.equal(await page.locator('[name="name"]').inputValue(), '');
    const filled = await fill({ ...authorization, schema: (await inspect()).schema });
    assert.equal(filled.filled, true);
    assert.equal(filled.filled_fields.length, 6);
    assert.equal(await page.locator('[name="email"]').inputValue(), 'candidate@example.test');
    assert.equal(await page.locator('[name="experience"]').inputValue(), 'Built a typed API with verified project evidence.');
    assert.equal(await page.locator('[name="years"]').inputValue(), '3-5');
    assert.equal(await page.locator('[name="relocate"][value="no"]').isChecked(), true);
    assert.equal(await page.locator('[name="remote"]').isChecked(), true);
    assert.equal(await page.locator('[name="resume"]').inputValue(), '');
    assert.equal(await page.locator('[name="cover_letter"]').inputValue(), '');
    assert.ok(filled.validation_errors.includes('Résumé'));
    assert.ok(filled.validation_errors.includes('Work authorization details'));
    await page.locator('[name="experience"]').evaluate((field) => field.required = false);
    assert.equal(await fill(authorization), null);
    assert.equal(postCount, 0);
  } finally {
    await browser.close();
  }
});
