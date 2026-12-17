// Candidate-invoked, read/fill-only adapter for the exact public Lever application URL.
// This function is injected as packaged code; it never navigates, uploads, or submits.
export function readLeverContactForm({ destination, candidate, approved } = {}) {
  if (window.top !== window || location.href !== destination
      || !/^https:\/\/jobs\.lever\.co\/[a-z0-9][a-z0-9_-]*\/[a-f0-9-]{36}\/apply$/.test(destination)) return null;
  if (document.querySelector('dialog[open], [data-sitekey], iframe[src*="captcha"], iframe[src*="challenge"]')) return null;
  const forms = [...document.forms].filter((form) => form.elements.namedItem('name') && form.elements.namedItem('email'));
  if (forms.length !== 1) return null;
  const [form] = forms;
  if (form.action !== destination || form.method !== 'post' || form.target || form.noValidate) return null;
  const controls = [...form.elements];
  if (controls.length > 80 || controls.some((field) =>
    ['form', 'formaction', 'formmethod', 'formenctype', 'formtarget', 'formnovalidate'].some((key) => field.hasAttribute(key)))) return null;

  const visible = (field) => field.getClientRects().length > 0 && getComputedStyle(field).visibility === 'visible';
  const label = (field) => {
    // A wrapping <label> contains the control itself. For a <select>, its
    // textContent also contains every option, which makes exact answer matching
    // fail (and can accidentally disclose option text as part of the question).
    const labelled = Array.from(field.labels ?? [], (item) => {
      const copy = item.cloneNode(true);
      copy.querySelectorAll('input, textarea, select').forEach((control) => control.remove());
      return copy.textContent;
    }).join(' ');
    const legend = field.closest('fieldset')?.querySelector('legend')?.textContent ?? '';
    return (labelled || legend || field.getAttribute('aria-label') || field.getAttribute('placeholder') || field.name || '')
      .trim().replace(/\s+/g, ' ').slice(0, 160);
  };
  const normalize = (value) => String(value ?? '').normalize('NFKD').toLowerCase()
    .replace(/[\u0300-\u036f]/g, '').replace(/[^a-z0-9]+/g, ' ').trim();
  const sensitive = /citizenship|work authori[sz]ation|authori[sz]ed to work|visa|sponsor|disabilit|gender|race|ethnic|veteran|date of birth|\bage\b|criminal|conviction|background check|legal|terms|agreement|salary history|social security|\bssn\b|national id|marital|medical|religion|agree to|consent to|certify that|legally/i;
  const fieldControls = controls.filter((field) => field instanceof HTMLInputElement
    ? !['hidden', 'submit', 'button', 'reset', 'image'].includes(field.type)
    : field instanceof HTMLTextAreaElement || field instanceof HTMLSelectElement);
  if (fieldControls.some((field) => field.name && field.name.length > 128)) return null;
  const schema = JSON.stringify([form.action, form.method, form.enctype, fieldControls.map((field) => [
    field.tagName, field.type ?? 'textarea', field.name, label(field), Boolean(field.required), field.matches(':disabled'),
    Boolean(field.readOnly), visible(field), field.getAttribute('maxlength'), field.getAttribute('pattern'),
    field.getAttribute('minlength'), field.getAttribute('min'), field.getAttribute('max'), field.getAttribute('step'),
    field.getAttribute('accept'), field.getAttribute('value'), field.multiple ?? false,
    Array.from(field.options ?? [], (option) => [option.value, option.label, option.matches(':disabled')]),
  ])]);
  if (schema.length > 24_000) return null;

  const name = form.elements.namedItem('name');
  const email = form.elements.namedItem('email');
  if (!(name instanceof HTMLInputElement) || !(email instanceof HTMLInputElement)
      || name.type !== 'text' || email.type !== 'email'
      || !/^(?:full |your )?name\s*[*:]?$/i.test(label(name))
      || !/^(?:your )?e-?mail(?: address)?\s*[*:]?$/i.test(label(email))) return null;

  const answers = Array.isArray(candidate?.approved_answers) ? candidate.approved_answers : [];
  const proposals = [];
  const used = new Set();
  const contactNames = new Set(['name', 'email']);
  function addProposal(field, value, kind = 'value', group = [field], displayLabel = label(field)) {
    const fieldName = field.name;
    if (!fieldName || used.has(fieldName) || group.some((item) => item.matches(':disabled') || !visible(item) || item.readOnly)) return;
    used.add(fieldName);
    proposals.push({ name: fieldName, label: displayLabel, type: field.type ?? field.tagName.toLowerCase(), value, kind,
      options: group.map((item) => item.value).filter(Boolean) });
  }
  function matchingAnswer(fieldLabel) {
    const key = normalize(fieldLabel);
    if (!key || sensitive.test(fieldLabel)) return null;
    const matches = answers.filter((item) => item && typeof item.question === 'string'
      && normalize(item.question) === key && typeof item.answer === 'string');
    return matches.length === 1 ? matches[0].answer : null;
  }
  const candidateName = typeof candidate?.name === 'string' ? candidate.name : '';
  const candidateEmail = typeof candidate?.email === 'string' ? candidate.email : '';
  if (candidateName && !name.disabled && !name.readOnly && visible(name)) addProposal(name, candidateName);
  if (candidateEmail && !email.disabled && !email.readOnly && visible(email)) addProposal(email, candidateEmail);

  for (const field of fieldControls) {
    if (field === name || field === email || field.type === 'file' || field.disabled || field.readOnly || !visible(field)) continue;
    const fieldLabel = field instanceof HTMLInputElement && ['radio', 'checkbox'].includes(field.type)
      ? (field.closest('fieldset')?.querySelector('legend')?.textContent || label(field)) : label(field);
    const answer = matchingAnswer(fieldLabel);
    if (answer === null) continue;
    if (field instanceof HTMLSelectElement) {
      if (field.multiple) continue;
      const options = Array.from(field.options).filter((item) => !item.matches(':disabled') && item.value
        && [item.value, item.label, item.textContent].some((value) => normalize(value) === normalize(answer)));
      if (options.length === 1) addProposal(field, options[0].value, 'value', [field], fieldLabel);
    } else if (field instanceof HTMLInputElement && field.type === 'radio') {
      const group = fieldControls.filter((item) => item instanceof HTMLInputElement && item.type === 'radio'
        && item.name === field.name && visible(item) && !item.disabled);
      const choices = group.filter((item) => [item.value, label(item)].some((value) => normalize(value) === normalize(answer)));
      if (choices.length === 1 && group.filter((item) => item.value === choices[0].value).length === 1) {
        addProposal(choices[0], choices[0].value, 'radio', group, fieldLabel);
      }
    } else if (field instanceof HTMLInputElement && field.type === 'checkbox') {
      const group = fieldControls.filter((item) => item instanceof HTMLInputElement && item.type === 'checkbox'
        && item.name === field.name && visible(item) && !item.disabled);
      const bool = /^(yes|true|checked|1)$/i.test(answer) ? true
        : /^(no|false|unchecked|0)$/i.test(answer) ? false : null;
      if (group.length === 1 && bool !== null) addProposal(field, bool ? 'true' : 'false', 'checkbox', group, fieldLabel);
    } else if (field instanceof HTMLTextAreaElement || (field instanceof HTMLInputElement
      && ['text', 'email', 'tel', 'url', 'number'].includes(field.type))) {
      if (field.type === 'email' && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(answer)) continue;
      if (field.type === 'number' && (!/^-?\d+(?:\.\d+)?$/.test(answer)
        || (field.min !== '' && Number(answer) < Number(field.min))
        || (field.max !== '' && Number(answer) > Number(field.max)))) continue;
      if (answer.length <= (field.maxLength > 0 ? field.maxLength : 4000)) addProposal(field, answer);
    }
  }

  const files = fieldControls.filter((field) => field instanceof HTMLInputElement && field.type === 'file' && visible(field));
  const attachments = files.map((field) => label(field) || field.name || 'Employer attachment field');
  const proposedNames = new Set(proposals.map((item) => item.name));
  const required = fieldControls.filter((field) => field.required && !field.disabled && visible(field)
    && !proposedNames.has(field.name) && !contactNames.has(field.name)).map((field) => label(field) || field.name || 'Required field');
  const unanswered = fieldControls.filter((field) => !field.disabled && visible(field) && field.type !== 'file'
    && !proposedNames.has(field.name) && !contactNames.has(field.name) && label(field)).map((field) => label(field));

  if (!approved) return { schema, proposals, required, unanswered: [...new Set(unanswered)].slice(0, 40), attachments };
  if (approved.schema !== schema || approved.expires <= Date.now() || approved.destination !== destination
      || (name.value && name.value !== approved.name) || (email.value && email.value !== approved.email)) return null;
  const fresh = readLeverContactForm({ destination, candidate: approved });
  if (!fresh || fresh.schema !== approved.schema) return null;
  for (const proposal of fresh.proposals) {
    const field = form.elements.namedItem(proposal.name);
    if (!field) return null;
    let current = '';
    let hasCurrent = false;
    if (proposal.kind === 'checkbox') {
      current = String(field.checked);
      hasCurrent = field.checked;
    } else if (proposal.kind === 'radio') {
      const selected = fieldControls.find((item) => item instanceof HTMLInputElement
        && item.type === 'radio' && item.name === proposal.name && item.checked);
      current = selected?.value ?? '';
      hasCurrent = Boolean(selected);
    } else {
      current = field.value;
      hasCurrent = Boolean(current);
    }
    if (hasCurrent && current !== proposal.value) return null;
  }
  const filledFields = [];
  for (const proposal of fresh.proposals) {
    const field = form.elements.namedItem(proposal.name);
    if (proposal.kind === 'radio') {
      for (const option of fieldControls.filter((item) => item instanceof HTMLInputElement
        && item.type === 'radio' && item.name === proposal.name)) {
        const checked = option.value === proposal.value;
        Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'checked').set.call(option, checked);
        option.dispatchEvent(new Event('input', { bubbles: true }));
        option.dispatchEvent(new Event('change', { bubbles: true }));
      }
    } else if (proposal.kind === 'checkbox') {
      Object.getOwnPropertyDescriptor(HTMLInputElement.prototype, 'checked').set.call(field, proposal.value === 'true');
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    } else {
      const proto = field instanceof HTMLInputElement ? HTMLInputElement.prototype
        : field instanceof HTMLTextAreaElement ? HTMLTextAreaElement.prototype : HTMLSelectElement.prototype;
      Object.getOwnPropertyDescriptor(proto, 'value').set.call(field, proposal.value);
      field.dispatchEvent(new Event('input', { bubbles: true }));
      field.dispatchEvent(new Event('change', { bubbles: true }));
    }
    filledFields.push(proposal.label);
  }
  const invalid = fieldControls.filter((field) => field.matches(':invalid') && visible(field))
    .map((field) => label(field) || field.name || 'Invalid field');
  return {
    filled: true, filled_fields: filledFields, required: fresh.required,
    unanswered: fresh.unanswered, attachments: fresh.attachments,
    validation_errors: [...new Set(invalid)].slice(0, 40),
  };
}
