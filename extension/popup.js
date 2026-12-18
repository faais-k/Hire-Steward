import { readLeverContactForm } from './lever-contact.js';

const ui = Object.fromEntries(['pair', 'pairing', 'code', 'open', 'inspect', 'proposal', 'fill', 'disconnect', 'status']
  .map(id => [id, document.getElementById(id)]));
let inspected;

function workbenchOrigin(value) {
  try {
    const url = new URL(value);
    const port = Number(url.port);
    if (url.protocol !== 'http:' || url.hostname !== '127.0.0.1' || !url.port
        || !Number.isInteger(port) || port < 1024 || port > 65535
        || url.username || url.password || url.search || url.hash
        || !['/', '/workbench'].includes(url.pathname)) return null;
    return url.origin;
  } catch {
    return null;
  }
}

function fillReviewedContact(preview) {
  if (window.top !== window || location.href !== preview.destination || preview.expires <= Date.now()) return false;
  if (document.querySelector('script, iframe, frame')) return false;
  const host = document.querySelector('main[data-hire-steward-form="1"]');
  if (!host || host.dataset.employer !== preview.employer || host.dataset.posting !== preview.posting) return false;
  if (document.forms.length !== 1) return false;
  const form = document.forms[0];
  if (!host.contains(form) || form.action !== preview.destination || form.method !== 'post'
      || form.enctype !== 'multipart/form-data' || form.noValidate || form.target) return false;
  const controls = Array.from(form.elements);
  if (controls.length !== 5 || controls.some(control => control.disabled || control.hasAttribute('form'))) return false;
  const expected = { name: 'text', email: 'email', resume: 'file', cover_letter: 'file' };
  for (const [name, type] of Object.entries(expected)) {
    const field = form.elements.namedItem(name);
    if (!(field instanceof HTMLInputElement) || field.type !== type || field.readOnly || !field.required
        || !field.labels?.length || field.getClientRects().length === 0) return false;
  }
  const [submit] = controls.filter(control => control instanceof HTMLButtonElement);
  if (!submit || submit.type !== 'submit' || ['formaction', 'formmethod', 'formenctype', 'formtarget', 'formnovalidate']
    .some(attribute => submit.hasAttribute(attribute))) return false;
  form.elements.namedItem('name').value = preview.name;
  form.elements.namedItem('email').value = preview.email;
  return true;
}

async function currentPreview() {
  const { preview } = await chrome.storage.session.get('preview');
  return preview?.expires > Date.now() ? preview : null;
}

async function saveProgress(preview, action, form) {
  const question = form?.required.find(label => form.unanswered.includes(label));
  let checkpoint;
  if (action === 'CHROME_REQUIRED_FIELDS' && question && typeof form.schema === 'string') {
    const digest = await crypto.subtle.digest('SHA-256', new TextEncoder().encode(form.schema));
    const form_sha256 = Array.from(new Uint8Array(digest), byte => byte.toString(16).padStart(2, '0')).join('');
    checkpoint = { question, form_sha256 };
  }
  await chrome.runtime.sendMessage({ type: 'save-form-progress', fingerprint: preview.fingerprint, action, checkpoint });
}

async function render() {
  const preview = await currentPreview();
  ui.open.hidden = !preview;
  ui.inspect.hidden = !preview?.hosted;
  ui.fill.hidden = !preview || (preview.hosted && inspected?.fingerprint !== preview.fingerprint);
  ui.proposal.hidden = ui.fill.hidden || !preview?.hosted;
  if (preview) {
    ui.pairing.hidden = true;
    ui.code.value = '';
    if (!preview.hosted || !inspected) ui.status.textContent = preview.hosted
      ? 'Open the reviewed application form, activate this extension in that tab and inspect it.'
      : 'Paired to one reviewed synthetic posting. Open its form, then use Fill this tab.';
  }
}

ui.pair.addEventListener('click', async () => {
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  const origin = workbenchOrigin(tab?.url);
  if (!origin) {
    ui.status.textContent = 'Open Hire-Steward at its loopback workbench URL, then generate a pairing code.';
    return;
  }
  inspected = undefined;
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
  await chrome.runtime.sendMessage({ type: 'disconnect' });
  await chrome.storage.session.set({ pairing: { nonce, origin, expires: Date.now() + 120_000 } });
  ui.code.value = chrome.runtime.id + ':' + nonce;
  ui.pairing.hidden = false;
  ui.code.focus();
  ui.code.select();
  ui.status.textContent = `Code valid for two minutes and one preview from ${origin}.`;
});

ui.open.addEventListener('click', async () => {
  const preview = await currentPreview();
  if (preview) await chrome.tabs.create({ url: preview.destination });
});

ui.inspect.addEventListener('click', async () => {
  inspected = undefined;
  const preview = await currentPreview();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  await render();
  if (!preview?.hosted || !tab?.id || tab.url !== preview.destination) {
    ui.status.textContent = 'Activate the extension in the exact reviewed employer tab.';
    return;
  }
  try {
    const [result] = await chrome.scripting.executeScript({
      target: { tabId: tab.id }, func: readLeverContactForm,
      args: [{ destination: preview.destination, candidate: {
        name: preview.name, email: preview.email, approved_answers: preview.approved_answers,
      } }],
    });
    if (!result?.result || !result.documentId) {
      await saveProgress(preview, 'CHROME_FORM_CHANGED');
      ui.status.textContent = 'This form needs manual completion. Use Save form progress in Hire-Steward to track it.';
      return;
    }
    inspected = { ...result.result, documentId: result.documentId, tabId: tab.id, fingerprint: preview.fingerprint };
    await saveProgress(preview, inspected.required.length ? 'CHROME_REQUIRED_FIELDS' : 'CHROME_REVIEW_AND_COMPLETE', inspected);
    const contact = document.createElement('p');
    contact.textContent = `Name: ${preview.name} · Email: ${preview.email}`;
    const proposals = document.createElement('p');
    proposals.textContent = inspected.proposals.length
      ? `Proposed fields: ${inspected.proposals.map((field) => `${field.label}: ${field.value}`).join(' · ')}`
      : 'No supported value matches this form.';
    const remaining = document.createElement('p');
    const required = inspected.required.length ? `Required for you: ${inspected.required.join(', ')}.` : 'No unmatched required fields detected.';
    const attachments = inspected.attachments.length
      ? ` Select these reviewed files yourself: ${inspected.attachments.join(', ')}.` : '';
    const unanswered = inspected.unanswered.filter((field) => !inspected.required.includes(field)).slice(0, 12);
    const unknown = unanswered.length ? ` Unmatched fields to review: ${unanswered.join(', ')}.` : '';
    remaining.textContent = `${required}${unknown}${attachments}`;
    ui.proposal.replaceChildren(contact, proposals, remaining);
    await render();
    ui.status.textContent = 'Review the proposal. Filling will disclose your contact details to this page and its scripts.';
  } catch {
    ui.status.textContent = 'The employer tab could not be inspected. Open the official application and try again.';
  }
});

ui.fill.addEventListener('click', async () => {
  const preview = await currentPreview();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!preview || !tab?.id || tab.url !== preview.destination) {
    ui.status.textContent = 'Open the exact reviewed form in the current tab.';
    return;
  }
  try {
    if (preview.hosted) {
      const checked = inspected;
      if (!checked || checked.tabId !== tab.id || checked.fingerprint !== preview.fingerprint) return;
      inspected = undefined;
      const taken = await chrome.runtime.sendMessage({ type: 'take-hosted-preview', fingerprint: preview.fingerprint });
      if (!taken?.ok) return;
      const [result] = await chrome.scripting.executeScript({
        target: { tabId: tab.id, documentIds: [checked.documentId] }, func: readLeverContactForm,
        args: [{ destination: preview.destination, approved: { ...taken.preview, schema: checked.schema } }],
      });
      const filledForm = result?.result;
      const action = !filledForm?.filled ? 'CHROME_FORM_CHANGED'
        : filledForm.required.length || filledForm.validation_errors.length ? 'CHROME_REQUIRED_FIELDS' : 'CHROME_REVIEW_AND_COMPLETE';
      await saveProgress(preview, action, filledForm?.filled ? { ...checked, required: filledForm.required } : undefined);
      ui.status.textContent = result.result?.filled
        ? `${result.result.filled_fields.length} supported field(s) filled. ${result.result.validation_errors.length
          ? `Review validation for: ${result.result.validation_errors.join(', ')}. ` : ''}${result.result.required.length
          ? `Complete: ${result.result.required.join(', ')}. ` : ''}${result.result.attachments.length
          ? `Choose files: ${result.result.attachments.join(', ')}. ` : ''}Review and submit yourself. Save form progress in Hire-Steward.`
        : 'The form changed or contains conflicting values. Review it personally or pair again.';
      return;
    }
    const [result] = await chrome.scripting.executeScript({ target: { tabId: tab.id }, func: fillReviewedContact, args: [preview] });
    ui.status.textContent = result.result
      ? 'Contact fields filled. Select the reviewed PDFs and decide whether to submit.'
      : 'The form changed. Review it again in the workbench.';
  } catch {
    ui.status.textContent = 'Reopen the extension from the reviewed employer tab and try again.';
  }
});

ui.disconnect.addEventListener('click', async () => {
  const result = await chrome.runtime.sendMessage({ type: 'disconnect' });
  if (result?.ok) {
    inspected = undefined;
    ui.code.value = '';
    ui.pairing.hidden = true;
    ui.status.textContent = 'Disconnected. Pair again to load another preview.';
    await render();
  }
});

chrome.storage.onChanged.addListener(() => { void render(); });
void render();
