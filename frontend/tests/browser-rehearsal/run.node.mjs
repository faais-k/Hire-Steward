import assert from 'node:assert/strict';
import { createHash } from 'node:crypto';
import { after, before, test } from 'node:test';
import { chromium } from '@playwright/test';
import { rehearseBrowserSubmission, syntheticPacket } from './browser-submission.mjs';

const confirmedPacketDigest = createHash('sha256').update(JSON.stringify(syntheticPacket)).digest('hex');
let browser;

before(async () => {
  browser = await chromium.launch({ channel: 'chrome' });
});

after(async () => {
  await browser?.close();
});

test('submits the exact synthetic packet once and checks its specific receipt', async () => {
  const result = await rehearseBrowserSubmission(browser, { confirmedPacketDigest });
  assert.deepEqual(result, {
    status: 'SYNTHETIC_ACCEPTED',
    posts: 1,
    receipt: `hire-steward-browser-rehearsal-${confirmedPacketDigest.slice(0, 12)}`,
  });
});

test('missing or stale packet confirmation opens no browser context', async () => {
  const forbidden = { newContext: () => assert.fail('confirmation must precede browser use') };
  for (const digest of [undefined, '0'.repeat(64)]) {
    assert.deepEqual(await rehearseBrowserSubmission(forbidden, { confirmedPacketDigest: digest }), {
      status: 'SYNTHETIC_CONFIRMATION_REQUIRED', posts: 0,
    });
  }
});

for (const scenario of ['extra-required-question', 'extra-optional-field', 'changed-consent', 'changed-action', 'changed-submit-override', 'changed-consent-before-click']) {
  test(`stops before POST when the form has ${scenario}`, async () => {
    assert.deepEqual(await rehearseBrowserSubmission(browser, { confirmedPacketDigest, scenario }), {
      status: 'SYNTHETIC_FORM_DRIFT', posts: 0,
    });
  });
}

for (const scenario of ['missing-receipt', 'mismatched-receipt', 'duplicate-receipt', 'rejected-receipt', 'dropped-response', 'closed-after-acceptance']) {
  test(`leaves a ${scenario} uncertain without retrying`, async () => {
    assert.deepEqual(await rehearseBrowserSubmission(browser, { confirmedPacketDigest, scenario }), {
      status: 'SYNTHETIC_UNKNOWN', posts: 1,
    });
  });
}
