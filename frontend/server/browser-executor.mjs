import { createHash } from 'node:crypto';
import { Resolver } from 'node:dns/promises';
import { request as httpsRequest } from 'node:https';
import { BlockList } from 'node:net';
import { createInterface } from 'node:readline';
import { Readable } from 'node:stream';
import { pathToFileURL } from 'node:url';
import { chromium } from '@playwright/test';

const sha256 = (bytes) => createHash('sha256').update(bytes).digest('hex');
const timeout = 4_000;
const maxHtml = 256 * 1024;
const maxUpload = 2 * 1024 * 1024;
const fields = {
  name: { tag: 'INPUT', type: 'text', source: 'Candidate profile' },
  email: { tag: 'INPUT', type: 'email', source: 'Candidate profile' },
  resume: { tag: 'INPUT', type: 'file', source: 'Reviewed résumé PDF' },
  cover_letter: { tag: 'INPUT', type: 'file', source: 'Reviewed cover letter PDF' },
};
const documentFields = {
  ...fields,
  contact_channel: { tag: 'INPUT', type: 'text', value: 'email', source: 'Candidate email delivery channel' },
  attachment_format: { tag: 'SELECT', type: 'select-one', value: 'pdf', source: 'Reviewed PDFs' },
  include_cover_letter: { tag: 'INPUT', type: 'checkbox', value: 'yes', source: 'Include the reviewed cover letter' },
  reply_channel: { tag: 'INPUT', type: 'radio', value: 'email', source: 'Candidate email reply channel' },
};
const challenges = new Map([
  ['LOGIN', 'BROWSER_LOGIN_REQUIRED'], ['SESSION_EXPIRED', 'BROWSER_SESSION_EXPIRED'],
  ['MFA', 'BROWSER_MFA_REQUIRED'], ['OTP', 'BROWSER_OTP_REQUIRED'], ['CAPTCHA', 'BROWSER_CAPTCHA_REQUIRED'],
]);

function permittedUrl(value, contract) {
  const url = new URL(value);
  if (contract === 'hosted-static-v1' || contract === 'hosted-screening-v1') {
    const labels = url.hostname.split('.');
    if (url.href === value && url.protocol === 'https:' && labels.length > 1
        && labels.every((label) => /^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$/.test(label))
        && /^[a-z]{2,63}$/.test(labels.at(-1))
        && !['local', 'localhost', 'internal', 'invalid', 'test', 'onion'].includes(labels.at(-1))
        && !url.port && !url.username && !url.password && !url.search && !url.hash
        && /^\/[A-Za-z0-9/_-]{1,240}$/.test(url.pathname) && !url.pathname.includes('//')) return url;
    throw new Error('BROWSER_DESTINATION_NOT_PERMITTED');
  }
  if (url.href !== value || url.protocol !== 'http:' || url.hostname !== '127.0.0.1'
      || contract !== undefined
      || !url.port || Number(url.port) < 1024 || url.username || url.password || url.search || url.hash) {
    throw new Error('BROWSER_DESTINATION_NOT_PERMITTED');
  }
  return url;
}

const nonPublic = new BlockList();
for (const [address, bits] of [
  ['0.0.0.0', 8], ['10.0.0.0', 8], ['100.64.0.0', 10], ['127.0.0.0', 8],
  ['169.254.0.0', 16], ['172.16.0.0', 12], ['192.0.0.0', 24], ['192.0.2.0', 24],
  ['192.88.99.0', 24], ['192.168.0.0', 16], ['198.18.0.0', 15], ['198.51.100.0', 24],
  ['203.0.113.0', 24], ['224.0.0.0', 3],
]) nonPublic.addSubnet(address, bits);

async function hostedTransport(origin) {
  const resolver = new Resolver({ timeout: 1200, tries: 1 });
  const addresses = await resolver.resolve4(origin.hostname);
  if (!addresses.length || addresses.some((address) => nonPublic.check(address))) throw new Error('Unsafe resolved destination');
  const [address] = addresses;
  return (url, { method, headers, body, signal }) => {
    const destination = new URL(url);
    if (destination.origin !== origin.origin || destination.pathname !== origin.pathname) throw new Error('Unsafe destination');
    // Keep certificate verification against the original hostname while using the validated address.
    return new Promise((resolve, reject) => {
      const request = httpsRequest(destination, {
        method, headers: body ? { ...headers, 'Content-Length': body.length } : headers,
        signal, agent: false, family: 4, autoSelectFamily: false,
        lookup: (_hostname, _options, callback) => callback(null, address, 4),
      }, (response) => {
        if (![200, 201].includes(response.statusCode)) {
          response.destroy();
          reject(new Error('Unexpected response'));
          return;
        }
        resolve(new Response(Readable.toWeb(response), { status: response.statusCode,
          headers: { 'content-type': response.headers['content-type'] ?? '' } }));
      });
      request.on('error', reject);
      request.end(body);
    });
  };
}

async function readHtml(response) {
  if (![200, 201].includes(response.status) || !/^text\/html(?:;|$)/i.test(response.headers.get('content-type') ?? '')) {
    await response.body?.cancel();
    throw new Error('Unexpected response');
  }
  const chunks = [];
  let total = 0;
  for await (const chunk of response.body) {
    total += chunk.length;
    if (total > maxHtml) throw new Error('Oversized response');
    chunks.push(chunk);
  }
  return Buffer.concat(chunks);
}

async function inspect(page, input, version, expectedFields) {
  const inspection = await page.evaluate(({ contractVersion, screening }) => {
    const root = document.querySelector(`main[data-hire-steward-form="${contractVersion}"]`);
    const form = root?.querySelector('form');
    if (!form || document.forms.length !== 1 || document.querySelector('iframe, frame, dialog[open], [data-human-verification]')) {
      return null;
    }
    const attributes = (element) => Object.fromEntries([...element.attributes].map(({ name, value }) => [name, value]).sort());
    return {
      employer: root.dataset.employer, posting: root.dataset.posting, disclosure: document.body.innerText.trim(),
      action: form.action, method: form.method, enctype: form.enctype, attributes: attributes(form),
      fields: [...form.elements].map((control) => ({
        tag: control.tagName, name: control.name, type: control.type, attributes: attributes(control),
        options: Array.from(control.options ?? control.list?.options ?? [], (option) => ({
          value: option.value, label: option.label, disabled: option.matches(':disabled'),
        })),
        condition: control.closest('details[data-hire-steward-when]')?.dataset.hireStewardWhen,
        label: [...(control.labels ?? [])].map((item) => {
          if (!screening) return item.textContent.trim();
          const copy = item.cloneNode(true);
          copy.querySelectorAll('input, select, textarea').forEach((field) => field.remove());
          return copy.textContent.trim();
        }).join(' ') || (screening && control.getAttribute('aria-label')) || control.textContent.trim(),
        visible: Boolean(control.getClientRects().length && getComputedStyle(control).visibility === 'visible'),
        disabled: control.matches(':disabled'), readOnly: Boolean(control.readOnly),
      })),
    };
  }, { contractVersion: version, screening: Array.isArray(input.screening_answers) });
  if (!inspection || inspection.posting !== input.posting || inspection.employer !== input.employer
      || inspection.action !== input.url || inspection.method !== 'post' || inspection.enctype !== 'multipart/form-data'
      || 'target' in inspection.attributes || 'novalidate' in inspection.attributes || inspection.disclosure.length > 8000
      || inspection.fields.length > 80) return null;
  const digest = sha256(JSON.stringify(inspection));
  const seen = new Set();
  const usedQuestions = new Set();
  const resolved = { ...expectedFields };
  for (const control of inspection.fields) {
    const { tag, name, type, label, visible, disabled, readOnly, attributes } = control;
    if (!visible || disabled || readOnly || !label || label.length > 250 || ['form', 'formaction', 'formmethod', 'formenctype', 'formtarget', 'formnovalidate', 'multiple']
      .some((key) => key in attributes)) return null;
    if (tag === 'BUTTON' && type === 'submit' && !name && !seen.has('submit')) {
      seen.add('submit');
      continue;
    }
    if (seen.has(name)) return null;
    if (!Object.hasOwn(expectedFields, name)) {
      if (!Array.isArray(input.screening_answers) || !/^question_[a-z0-9_]{1,64}$/.test(name)
          || control.condition !== undefined || !['text', 'tel', 'date', 'number', 'textarea', 'select-one'].includes(type)) return null;
      const question = label.normalize('NFC').replace(/\s+/g, ' ').trim();
      const matches = input.screening_answers.filter((answer) =>
        answer.question.normalize('NFC').replace(/\s+/g, ' ').trim() === question);
      if (matches.length !== 1 || usedQuestions.has(question)) return { reason: 'BROWSER_SCREENING_ANSWER_REQUIRED', question, digest };
      usedQuestions.add(question);
      const value = matches[0].answer;
      if (type === 'select-one' && control.options.filter((option) => option.value === value && !option.disabled).length !== 1) {
        return { reason: 'BROWSER_SCREENING_ANSWER_REQUIRED', question, digest };
      }
      resolved[name] = { tag, type, value, source: 'Approved screening answer', screening: true };
    }
    const field = resolved[name];
    if (field.tag !== tag || field.type !== type) return null;
    if (control.condition !== undefined && (version !== '2' || name !== 'cover_letter' || control.condition !== 'include_cover_letter')) return null;
    if (field.value && (type === 'radio' || type === 'checkbox') && attributes.value !== field.value) return null;
    if (field.value && !field.screening && (type === 'select-one' || type === 'text')
        && control.options.filter((option) => option.value === field.value && !option.disabled).length !== 1) return null;
    seen.add(name);
  }
  if (seen.size !== Object.keys(resolved).length + 1) return null;
  return { digest, disclosure: inspection.disclosure, resolved,
    fields: inspection.fields.filter(({ name }) => name).map(({ name, label }) => ({
      name, label, source: resolved[name].source, ...(resolved[name].screening ? { answer: resolved[name].value } : {}),
    })) };
}

async function openCoverLetterFields(page) {
  const sections = page.locator('details[data-hire-steward-when]');
  if (!await sections.count()) return true;
  if (await sections.count() !== 1 || await sections.getAttribute('data-hire-steward-when') !== 'include_cover_letter'
      || await sections.locator('input, select, textarea, button').count() !== 1
      || await sections.locator('input[type="file"][name="cover_letter"][required]').count() !== 1
      || await page.locator('form input[type="checkbox"][name="include_cover_letter"][value="yes"][required]').count() !== 1) return false;
  if (await sections.getAttribute('open') === null) await sections.locator(':scope > summary').click();
  return true;
}

async function inspectEntry(page, input) {
  const entry = await page.evaluate(() => {
    const roots = document.querySelectorAll('main[data-hire-steward-form="2"]');
    if (roots.length !== 1) return null;
    const root = roots[0];
    const links = [...root.querySelectorAll('a[rel="next"]')];
    const challenge = root.querySelector('[data-human-verification]');
    return {
      employer: root.dataset.employer, posting: root.dataset.posting, challenge: challenge?.dataset.humanVerification,
      next: links.length === 1 && links[0].getClientRects().length && links[0].href,
      disclosure: document.body.innerText.trim(), blocked: !!document.querySelector('form, iframe, frame, dialog[open]'),
    };
  });
  if (!entry) return null;
  if (entry.employer !== input.employer || entry.posting !== input.posting || entry.disclosure.length > 8_000) return {};
  if (challenges.has(entry.challenge)) return { reason: challenges.get(entry.challenge), action_url: `${input.url}?step=assistance` };
  if (entry.blocked || entry.challenge !== undefined || entry.next !== `${input.url}?step=documents`) return {};
  return { next: entry.next, disclosure: entry.disclosure };
}

async function matchesPayload(request, textValues, uploads) {
  const body = request.postDataBuffer();
  if (!body || body.length > maxUpload * 2 + 8192) return false;
  const data = await new Response(body, { headers: { 'content-type': request.headers()['content-type'] } }).formData();
  if ([...data.keys()].length !== Object.keys(textValues).length + Object.keys(uploads).length
      || Object.entries(textValues).some(([key, value]) => data.get(key) !== value)) return false;
  for (const [name, buffer] of Object.entries(uploads)) {
    const file = data.get(name);
    if (!(file instanceof File) || file.name !== `${name}.pdf` || file.type !== 'application/pdf'
      || !buffer.equals(Buffer.from(await file.arrayBuffer()))) return false;
  }
  return true;
}

// Browser traffic is intercepted. The only socket calls are bounded native GET and POST to the approved literal URL.
export async function executeForm(browser, input, authorize = async () => true) {
  const destination = permittedUrl(input.url, input.contract);
  const context = await browser.newContext({ javaScriptEnabled: false, serviceWorkers: 'block', offline: true });
  let sent = false;
  let denied = false;
  try {
    const transport = destination.protocol === 'https:' ? await hostedTransport(destination) : fetch;
    const page = await context.newPage();
    page.setDefaultTimeout(timeout);
    await context.routeWebSocket('**/*', (socket) => socket.close());
    let armed = false;
    let receiptSha256;
    let next;
    const opened = new Set();
    const textValues = { name: input.name, email: input.email };
    const uploads = Object.fromEntries(['resume', 'cover_letter'].map((name) => [name, Buffer.from(input[name], 'base64')]));
    if (Object.values(uploads).some((buffer) => !buffer.subarray(0, 5).equals(Buffer.from('%PDF-')) || buffer.length > maxUpload)) {
      return { status: 'ACTION_NEEDED', reason: 'BROWSER_ATTACHMENT_INVALID' };
    }
    await context.route('**/*', async (route) => {
      const request = route.request();
      try {
        if (!request.isNavigationRequest() || request.frame() !== page.mainFrame()) return route.abort();
        const method = request.method();
        const url = request.url();
        const headers = { Accept: 'text/html' };
        let body;
        if (url === input.url && method === 'POST' && armed && await matchesPayload(request, textValues, uploads) && !sent) {
          armed = false;
          if (!await authorize()) {
            denied = true;
            return route.abort();
          }
          sent = true;
          headers['Content-Type'] = request.headers()['content-type'];
          body = request.postDataBuffer();
        } else if (method === 'GET' && !sent && (url === input.url || url === next) && !opened.has(url)) {
          opened.add(url);
        } else {
          return route.abort();
        }
        const response = await transport(url, { method, headers, body, redirect: 'manual', signal: AbortSignal.timeout(timeout) });
        const html = await readHtml(response);
        if (method === 'GET' && /<template\b[^>]*\bshadowrootmode\b/i.test(html.toString('utf8'))) return route.abort();
        if (method === 'POST') receiptSha256 = sha256(html);
        await route.fulfill({ status: response.status, contentType: 'text/html; charset=utf-8', body: html,
          headers: { 'Content-Security-Policy': "default-src 'none'; base-uri 'none'; form-action 'self'" } });
      } catch {
        await route.abort().catch(() => {});
      }
    });
    await page.goto(input.url, { timeout: timeout * 2 });
    const entry = await inspectEntry(page, input);
    if (entry && !entry.next) return entry.reason ? { status: 'ACTION_NEEDED', ...entry }
      : { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_REVIEW_REQUIRED' };
    const expectedFields = entry ? documentFields : fields;
    const version = entry ? '2' : '1';
    if (entry) {
      next = entry.next;
      await page.goto(next, { timeout: timeout * 2 });
      if (!await openCoverLetterFields(page)) return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_REVIEW_REQUIRED' };
    }
    const form = await inspect(page, input, version, expectedFields);
    const digest = form && (entry ? sha256(JSON.stringify([entry, form.digest])) : form.digest);
    if (form?.reason) return { status: 'ACTION_NEEDED', reason: form.reason, question: form.question, form_sha256: digest };
    if (!form || (input.form_sha256 && digest !== input.form_sha256)) {
      return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_REVIEW_REQUIRED' };
    }
    if (!input.form_sha256) return { status: 'PREVIEW', form_sha256: digest, fields: form.fields,
      disclosure: entry ? `${entry.disclosure}\n\n${form.disclosure}` : form.disclosure };
    for (const [name, field] of Object.entries(form.resolved)) {
      if (field.type === 'file') continue;
      const element = page.locator(`form [name="${name}"]`);
      const value = field.value ?? input[name];
      if (field.type === 'checkbox' || field.type === 'radio') await element.check();
      else if (field.type === 'select-one') await element.selectOption({ value });
      else await element.fill(value);
      if (await element.inputValue() !== value) {
        return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_VALIDATION_FAILED' };
      }
      textValues[name] = value;
    }
    for (const [name, buffer] of Object.entries(uploads)) {
      await page.locator(`form [name="${name}"]`).setInputFiles({ name: `${name}.pdf`, mimeType: 'application/pdf', buffer });
    }
    if ((await inspect(page, input, version, expectedFields))?.digest !== form.digest) {
      return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_REVIEW_REQUIRED' };
    }
    if (!await page.locator('form').evaluate((node) => node.checkValidity())) {
      return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_VALIDATION_FAILED' };
    }
    armed = true;
    await Promise.all([page.waitForEvent('domcontentloaded', { timeout: timeout * 2 }), page.locator('form button[type="submit"]').click()]);
    const output = page.locator('output[data-browser-receipt]');
    if (sent && receiptSha256 && await output.count() === 1 && await output.isVisible() && await output.getAttribute('data-posting') === input.posting) {
      const receipt = await output.getAttribute('data-browser-receipt');
      if (/^[A-Za-z0-9_-]{8,128}$/.test(receipt ?? '')) return { status: 'CONFIRMED', receipt, receipt_sha256: receiptSha256 };
    }
  } catch (error) {
    // A transport interruption after release of the POST has no safe retry classification.
    if (!sent && !denied && error?.name === 'TimeoutError') return { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_TIMEOUT' };
  } finally {
    await context.close().catch(() => {});
  }
  if (denied) return { status: 'ACTION_NEEDED', reason: 'BROWSER_DISPATCH_NOT_AUTHORIZED' };
  return sent ? { status: 'CONFIRMATION_UNKNOWN', reason: 'BROWSER_RECEIPT_UNVERIFIED' }
    : { status: 'ACTION_NEEDED', reason: 'BROWSER_FORM_UNAVAILABLE' };
}

const traceBrowser = process.env.HIRE_STEWARD_TEST_BROWSER_TRACE === '1';

function traceExecutor(stage, category, started) {
  if (traceBrowser) {
    const elapsed = Math.min(999_999, Math.round(performance.now() - started));
    process.stderr.write(`HS_BROWSER_TRACE ${stage} ${category} ${elapsed}\n`);
  }
}

function launchFailure(error) {
  // Use known signatures to select a fixed category. Never emit the message,
  // which can contain Chrome command lines, paths or page data.
  const message = typeof error?.message === 'string' ? error.message.slice(0, 8192) : '';
  if (/error while loading shared libraries|host system is missing dependencies|cannot open shared object file/i.test(message)) {
    return 'shared_library_missing';
  }
  if (/distribution .* is not found|executable (?:doesn't exist|not found)|\bENOENT\b/i.test(message)) {
    return 'executable_unavailable';
  }
  if (/no usable sandbox|sandbox_linux|setuid sandbox|running as root without --no-sandbox|failed to move to new namespace/i.test(message)) {
    return 'sandbox_failed';
  }
  return error?.name === 'TimeoutError' ? 'launch_timeout' : 'launch_failed';
}

async function main() {
  const channel = createInterface({ input: process.stdin, crlfDelay: Infinity });
  const messages = channel[Symbol.asyncIterator]();
  try {
    const { value } = await messages.next();
    if (typeof value !== 'string' || value.length > maxUpload * 3) throw new Error('Invalid input');
    const input = JSON.parse(value);
    permittedUrl(input.url, input.contract);
    const launchStarted = performance.now();
    traceExecutor('chrome_launch', 'started', launchStarted);
    let browser;
    try {
      // Cold Chrome on Linux CI can exceed eight seconds before a preview.
      // Keep the dispatch launch limit and the parent's total deadline unchanged.
      browser = await chromium.launch({ channel: 'chrome', headless: true, timeout: input.form_sha256 ? 8_000 : 18_000 });
    } catch (error) {
      if (traceBrowser) traceExecutor('chrome_launch', launchFailure(error), launchStarted);
      throw error;
    }
    traceExecutor('chrome_launch', 'ready', launchStarted);
    const sessionStarted = performance.now();
    let result;
    try {
      result = await executeForm(browser, input, async () => {
        process.stdout.write('{"status":"READY_TO_POST"}\n');
        const decision = await messages.next();
        const until = Number(decision.value);
        return !decision.done && Number.isSafeInteger(until) && Date.now() < until;
      });
    } catch (error) {
      traceExecutor('browser_session', 'session_failed', sessionStarted);
      throw error;
    } finally {
      const closeStarted = performance.now();
      try {
        await browser.close();
      } catch (error) {
        traceExecutor('chrome_close', 'close_failed', closeStarted);
        throw error;
      }
    }
    process.stdout.write(`${JSON.stringify(result)}\n`);
  } finally {
    channel.close();
    process.stdin.pause();
  }
}

if (process.argv[1] && import.meta.url === pathToFileURL(process.argv[1]).href) {
  main().catch(() => { process.exitCode = 1; });
}
