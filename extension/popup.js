const ui = Object.fromEntries(['pair', 'pairing', 'code', 'open', 'fill', 'disconnect', 'status']
  .map(id => [id, document.getElementById(id)]));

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

async function render() {
  const preview = await currentPreview();
  ui.open.hidden = ui.fill.hidden = !preview;
  if (preview) {
    ui.pairing.hidden = true;
    ui.code.value = '';
    ui.status.textContent = 'Paired to one reviewed synthetic posting. Open its form, then use Fill this tab.';
  }
}

ui.pair.addEventListener('click', async () => {
  const nonce = Array.from(crypto.getRandomValues(new Uint8Array(16)), byte => byte.toString(16).padStart(2, '0')).join('');
  await chrome.storage.session.set({ pairing: { nonce, expires: Date.now() + 120_000 } });
  ui.code.value = chrome.runtime.id + ':' + nonce;
  ui.pairing.hidden = false;
  ui.code.focus();
  ui.code.select();
  ui.status.textContent = 'Code valid for two minutes and one preview.';
});

ui.open.addEventListener('click', async () => {
  const preview = await currentPreview();
  if (preview) await chrome.tabs.create({ url: preview.destination });
});

ui.fill.addEventListener('click', async () => {
  const preview = await currentPreview();
  const [tab] = await chrome.tabs.query({ active: true, currentWindow: true });
  if (!preview || !tab?.id || tab.url !== preview.destination) {
    ui.status.textContent = 'Open the exact reviewed synthetic form in the current tab.';
    return;
  }
  try {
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
    ui.code.value = '';
    ui.pairing.hidden = true;
    ui.status.textContent = 'Disconnected. Pair again to load another preview.';
    await render();
  }
});

chrome.storage.onChanged.addListener(() => { void render(); });
void render();
