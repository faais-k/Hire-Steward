import { createHash } from 'node:crypto';
import { isDeepStrictEqual } from 'node:util';
import { errors } from '@playwright/test';

const origin = 'https://hire-steward-browser-rehearsal.invalid';
const formUrl = `${origin}/test-postings/00000000-0000-4000-8000-000000000001/application`;
const receiptUrl = `${formUrl}/receipt`;
const actionTimeout = 4_000;
const checksum = (bytes) => createHash('sha256').update(bytes).digest('hex');
const resumeBytes = Buffer.from(`
JVBERi0xLjQKMSAwIG9iago8PCAvVHlwZSAvQ2F0YWxvZyAvUGFnZXMgMiAwIFIgPj4KZW5kb2Jq
CjIgMCBvYmoKPDwgL1R5cGUgL1BhZ2VzIC9LaWRzIFszIDAgUl0gL0NvdW50IDEgPj4KZW5kb2Jq
CjMgMCBvYmoKPDwgL1R5cGUgL1BhZ2UgL1BhcmVudCAyIDAgUiAvTWVkaWFCb3ggWzAgMCAzNjAg
MTIwXSAvUmVzb3VyY2VzIDw8IC9Gb250IDw8IC9GMSA0IDAgUiA+PiA+PiAvQ29udGVudHMgNSAw
IFIgPj4KZW5kb2JqCjQgMCBvYmoKPDwgL1R5cGUgL0ZvbnQgL1N1YnR5cGUgL1R5cGUxIC9CYXNl
Rm9udCAvSGVsdmV0aWNhID4+CmVuZG9iago1IDAgb2JqCjw8IC9MZW5ndGggNjAgPj4Kc3RyZWFt
CkJUIC9GMSAxOCBUZiAyNCA2NiBUZCAoSGlyZS1TdGV3YXJkIFN5bnRoZXRpYyBSZXN1bWUpIFRq
IEVUCmVuZHN0cmVhbQplbmRvYmoKeHJlZgowIDYKMDAwMDAwMDAwMCA2NTUzNSBmIAowMDAwMDAw
MDA5IDAwMDAwIG4gCjAwMDAwMDAwNTggMDAwMDAgbiAKMDAwMDAwMDExNSAwMDAwMCBuIAowMDAw
MDAwMjQxIDAwMDAwIG4gCjAwMDAwMDAzMTEgMDAwMDAgbiAKdHJhaWxlcgo8PCAvU2l6ZSA2IC9S
b290IDEgMCBSID4+CnN0YXJ0eHJlZgo0MjAKJSVFT0YK
`, 'base64');

export const syntheticPacket = Object.freeze({
  destination: formUrl,
  name: 'Hire-Steward Test Candidate',
  email: 'candidate@hire-steward-browser-rehearsal.invalid',
  coverLetter: 'Synthetic cover letter for a Hire-Steward browser rehearsal.',
  resumeName: 'hire-steward-synthetic-resume.pdf',
  resumeSha256: checksum(resumeBytes),
});

const packetDigest = checksum(JSON.stringify(syntheticPacket));
const receiptReference = `hire-steward-browser-rehearsal-${packetDigest.slice(0, 12)}`;
const consent = 'Synthetic rehearsal materials are used only by this offline fixture.';

const approvedForm = {
  attributes: { action: receiptUrl, method: 'post', enctype: 'multipart/form-data' },
  consent,
  controls: [
    { tag: 'INPUT', attributes: { name: 'name', type: 'text', required: '' }, label: 'Candidate name' },
    { tag: 'INPUT', attributes: { name: 'email', type: 'email', required: '' }, label: 'Test email' },
    { tag: 'TEXTAREA', attributes: { name: 'cover_letter', required: '' }, label: 'Cover letter' },
    { tag: 'INPUT', attributes: { name: 'resume', type: 'file', required: '', accept: 'application/pdf' }, label: 'Synthetic resume' },
    { tag: 'BUTTON', attributes: { type: 'submit' }, label: 'Submit synthetic application' },
  ],
};

function fixtureForm(scenario) {
  const action = scenario === 'changed-action' ? 'https://other.invalid/apply' : receiptUrl;
  const buttonOverride = scenario === 'changed-submit-override' ? `formaction="${formUrl}/other"` : '';
  const extraControl = {
    'extra-required-question': '<label>Work authorization <input name="authorization" required></label>',
    'extra-optional-field': '<label>Portfolio <input name="portfolio"></label>',
  }[scenario] ?? '';
  return `<!doctype html><html lang="en"><title>Hire-Steward synthetic application</title>
    <form action="${action}" method="post" enctype="multipart/form-data">
      <p data-consent>${scenario === 'changed-consent' ? 'The employer may retain this information.' : consent}</p>
      <label>Candidate name <input name="name" type="text" required></label>
      <label>Test email <input name="email" type="email" required></label>
      <label>Cover letter <textarea name="cover_letter" required></textarea></label>
      <label>Synthetic resume <input name="resume" type="file" required accept="application/pdf"></label>
      ${extraControl}
      <button type="submit" ${buttonOverride}>Submit synthetic application</button>
    </form>`;
}

function fixtureReceipt(scenario) {
  const digest = scenario === 'mismatched-receipt' ? '0'.repeat(64) : packetDigest;
  const marker = scenario === 'missing-receipt' ? '' : `data-receipt="${receiptReference}" data-packet-sha256="${digest}"`;
  const duplicate = scenario === 'duplicate-receipt' ? '<output data-receipt="different-reference">Duplicate</output>' : '';
  return `<!doctype html><html lang="en"><title>Synthetic submission response</title>
    <output ${marker}>Synthetic submission received</output>${duplicate}`;
}

async function matchesForm(page) {
  const forms = await page.locator('form').evaluateAll((forms) => {
    const attributes = (element) => Object.fromEntries([...element.attributes].map(({ name, value }) => [name, value]));
    return forms.map((form) => ({
      attributes: attributes(form),
      consent: [...form.querySelectorAll('[data-consent]')].map((node) => node.textContent.trim()).join('\n'),
      controls: [...form.elements].map((element) => ({
        tag: element.tagName,
        attributes: attributes(element),
        label: [...(element.labels ?? [])].map((label) => label.textContent.trim()).join('\n')
          || element.textContent.trim(),
      })),
    }));
  });
  return isDeepStrictEqual(forms, [approvedForm]);
}

async function matchesPostedPacket(request) {
  let data;
  try {
    data = await new Response(request.postDataBuffer(), {
      headers: { 'content-type': request.headers()['content-type'] },
    }).formData();
  } catch {
    return false;
  }
  const { name, email, coverLetter, resumeName, resumeSha256 } = syntheticPacket;
  const resume = data.get('resume');
  return isDeepStrictEqual([...data.keys()], ['name', 'email', 'cover_letter', 'resume'])
    && data.get('name') === name && data.get('email') === email && data.get('cover_letter') === coverLetter
    && resume instanceof File && resume.name === resumeName && resume.type === 'application/pdf'
    && checksum(Buffer.from(await resume.arrayBuffer())) === resumeSha256;
}

export async function rehearseBrowserSubmission(browser, { confirmedPacketDigest, scenario = 'approved' } = {}) {
  if (confirmedPacketDigest !== packetDigest) {
    return { status: 'SYNTHETIC_CONFIRMATION_REQUIRED', posts: 0 };
  }

  const context = await browser.newContext({ offline: true, serviceWorkers: 'block' });
  try {
    const page = await context.newPage();
    let armed = false;
    let posts = 0;
    const fixtureHeaders = { 'content-security-policy': `default-src 'none'; base-uri 'none'; form-action ${receiptUrl}` };
    await context.routeWebSocket('**/*', (socket) => socket.close());
    await context.route('**/*', async (route) => {
      const request = route.request();
      if (!request.isNavigationRequest() || request.frame() !== page.mainFrame()) {
        return route.abort('blockedbyclient');
      }
      if (request.method() === 'GET' && request.url() === formUrl) {
        return route.fulfill({ contentType: 'text/html', headers: fixtureHeaders, body: fixtureForm(scenario) });
      }
      if (request.method() === 'POST' && request.url() === receiptUrl) {
        posts += 1;
        if (!armed || posts !== 1) return route.abort('blockedbyclient');
        if (!await matchesPostedPacket(request)) return route.fulfill({ status: 422, body: 'Synthetic packet mismatch' });
        if (scenario === 'dropped-response') return route.abort('blockedbyclient');
        if (scenario === 'closed-after-acceptance') {
          await page.close();
          return;
        }
        return route.fulfill({
          status: scenario === 'rejected-receipt' ? 422 : 200,
          contentType: 'text/html', headers: fixtureHeaders, body: fixtureReceipt(scenario),
        });
      }
      return route.abort('blockedbyclient');
    });

    page.setDefaultTimeout(actionTimeout);
    await page.goto(formUrl, { timeout: actionTimeout });
    if (page.url() !== formUrl || !await matchesForm(page)) {
      return { status: 'SYNTHETIC_FORM_DRIFT', posts };
    }

    const form = page.locator('form');
    await form.getByLabel('Candidate name').fill(syntheticPacket.name);
    await form.getByLabel('Test email').fill(syntheticPacket.email);
    await form.getByLabel('Cover letter').fill(syntheticPacket.coverLetter);
    await form.getByLabel('Synthetic resume').setInputFiles({
      name: syntheticPacket.resumeName, mimeType: 'application/pdf', buffer: resumeBytes,
    });

    if (scenario === 'changed-consent-before-click') {
      await page.locator('[data-consent]').evaluate(node => { node.textContent = 'Updated synthetic consent.'; });
    }
    if (page.url() !== formUrl || !await matchesForm(page)) {
      return { status: 'SYNTHETIC_FORM_DRIFT', posts };
    }

    armed = true;
    let response;
    try {
      const isReceiptPost = (request) => request.url() === receiptUrl && request.method() === 'POST';
      [response] = await Promise.all([
        Promise.race([
          page.waitForResponse((response) => isReceiptPost(response.request())),
          page.waitForEvent('requestfailed', { predicate: isReceiptPost }).then(() => null),
        ]),
        form.getByRole('button', { name: 'Submit synthetic application', exact: true }).click(),
      ]);
      if (response?.status() !== 200) return { status: 'SYNTHETIC_UNKNOWN', posts };
      await page.waitForURL(receiptUrl, { timeout: actionTimeout });
    } catch (error) {
      if (!page.isClosed() && !(error instanceof errors.TimeoutError)) throw error;
      return { status: 'SYNTHETIC_UNKNOWN', posts };
    }

    const receipt = page.locator('output[data-receipt]');
    if (posts === 1 && await receipt.count() === 1 && await receipt.isVisible()
      && await receipt.getAttribute('data-receipt') === receiptReference
      && await receipt.getAttribute('data-packet-sha256') === packetDigest) {
      return { status: 'SYNTHETIC_ACCEPTED', posts, receipt: receiptReference };
    }
    return { status: 'SYNTHETIC_UNKNOWN', posts };
  } finally {
    await context.close();
  }
}
