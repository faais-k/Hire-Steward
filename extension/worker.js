const employer = 'hire-steward-controlled-demo';
const posting = '891ca362-b45e-48a8-901e-ac52d937bed6';
const contact = { name: 'Synthetic Candidate', email: 'candidate@example.test' };
const answerCategories = new Set(['general', 'situational', 'behavioral', 'technical', 'experience', 'skills', 'projects', 'project']);
const sensitiveQuestion = /citizenship|work authori[sz]ation|authori[sz]ed to work|visa|sponsor|disabilit|gender|race|ethnic|veteran|date of birth|\bage\b|criminal|conviction|background check|legal|terms|agreement|salary history|social security|\bssn\b|national id|marital|medical|religion|agree to|consent to|certify that|legally/i;
const formActions = new Set(['CHROME_REQUIRED_FIELDS', 'CHROME_FORM_CHANGED', 'CHROME_REVIEW_AND_COMPLETE']);
let stateUpdate = Promise.resolve();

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

async function accept(message, sender) {
  const hosted = message?.type === 'hire-steward-lever-contact-v1';
  const origin = workbenchOrigin(sender?.url);
  if (!origin || sender.id || sender.frameId !== 0 || sender.origin !== origin
      || workbenchOrigin(sender.url) !== origin) {
    return { ok: false, reason: 'The message did not come from the paired workbench.' };
  }
  if (message?.type === 'hire-steward-form-progress-v1') {
    const { formProgress } = await chrome.storage.session.get('formProgress');
    if (formProgress?.origin !== origin || formProgress.expires <= Date.now()
        || formProgress.fingerprint !== message.fingerprint) return { ok: false, reason: 'Inspect the paired employer form first.' };
    return { ok: true, action: formProgress.action, ...(formProgress.checkpoint ? { checkpoint: formProgress.checkpoint } : {}) };
  }
  if (!hosted && message?.type !== 'hire-steward-controlled-preview-v1') return { ok: false };
  const { pairing } = await chrome.storage.session.get('pairing');
  if (!pairing || pairing.expires < Date.now() || pairing.nonce !== message.nonce || pairing.origin !== origin) {
    return { ok: false, reason: 'The pairing code expired or was already used.' };
  }
  const packet = message.packet;
  if (hosted) {
    if (!packet || typeof packet.employer !== 'string' || !/^[a-z0-9][a-z0-9_-]{0,127}$/.test(packet.employer)
        || typeof packet.posting_id !== 'string' || !/^[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}$/.test(packet.posting_id)
        || packet.destination !== `https://jobs.lever.co/${packet.employer}/${packet.posting_id}/apply`
        || typeof packet.name !== 'string' || !packet.name.trim() || packet.name.length > 200
        || typeof packet.email !== 'string' || packet.email.length > 254 || !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(packet.email)
        || !Number.isSafeInteger(packet.expires_at_ms) || packet.expires_at_ms <= Date.now()
        || ![packet.packet_fingerprint, packet.resume_sha256, packet.cover_letter_sha256].every(
          (digest) => typeof digest === 'string' && /^[a-f0-9]{64}$/.test(digest))
        || !Array.isArray(packet.approved_answers) || packet.approved_answers.length > 20
        || packet.approved_answers.some((answer) => !answer || typeof answer.question !== 'string'
          || !answer.question.trim() || answer.question.length > 500 || sensitiveQuestion.test(answer.question)
          || typeof answer.answer !== 'string' || !answer.answer.trim() || answer.answer.length > 4000
          || typeof answer.category !== 'string' || !answerCategories.has(answer.category))) {
      return { ok: false, reason: 'The contact preview is outside the supported Lever form contract.' };
    }
    await chrome.storage.session.remove('pairing');
    await chrome.storage.session.set({ preview: {
      hosted: true, destination: packet.destination, name: packet.name, email: packet.email,
      approved_answers: packet.approved_answers, fingerprint: packet.packet_fingerprint, origin,
      expires: Math.min(packet.expires_at_ms, Date.now() + 120_000),
    } });
    return { ok: true };
  }
  if (!packet || packet.employer !== employer || packet.posting_id !== posting
      || packet.name !== contact.name || packet.email !== contact.email
      || !/^http:\/\/127\.0\.0\.1:[1-9]\d{3,4}\/apply$/.test(packet.destination)
      || typeof packet.resume_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(packet.resume_sha256)
      || typeof packet.cover_letter_sha256 !== 'string' || !/^[a-f0-9]{64}$/.test(packet.cover_letter_sha256)) {
    return { ok: false, reason: 'This preview is outside the supported synthetic form contract.' };
  }
  await chrome.storage.session.remove('pairing');
  await chrome.storage.session.set({ preview: {
    destination: packet.destination, name: contact.name, email: contact.email,
    employer, posting, expires: Date.now() + 5 * 60_000,
  } });
  return { ok: true };
}

chrome.runtime.onMessageExternal.addListener((message, sender, respond) => {
  const receive = stateUpdate.then(() => accept(message, sender));
  stateUpdate = receive.then(() => undefined, () => undefined);
  receive.then(respond, () => respond({ ok: false, reason: 'The controlled extension could not save the preview.' }));
  return true;
});

chrome.runtime.onMessage.addListener((message, sender, respond) => {
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL('popup.html')
      || !['disconnect', 'take-hosted-preview', 'save-form-progress'].includes(message?.type)) return;
  const operation = stateUpdate.then(async () => {
    if (message.type === 'disconnect') {
      await chrome.storage.session.remove(['pairing', 'preview', 'formProgress']);
      return { ok: true };
    }
    const { preview } = await chrome.storage.session.get('preview');
    if (message.type === 'save-form-progress') {
      const { formProgress } = await chrome.storage.session.get('formProgress');
      const binding = preview?.hosted ? preview : formProgress;
      if (!binding || binding.expires <= Date.now() || binding.fingerprint !== message.fingerprint
          || !formActions.has(message.action)) return { ok: false };
      const { origin, expires, fingerprint } = binding;
      const question = message.checkpoint?.question;
      const form_sha256 = message.checkpoint?.form_sha256;
      const checkpoint = message.action === 'CHROME_REQUIRED_FIELDS' && typeof question === 'string'
        && question.trim() && question.length <= 250 && !/[\p{Cc}\p{Cf}]/u.test(question)
        && typeof form_sha256 === 'string' && /^[a-f0-9]{64}$/.test(form_sha256) ? { question, form_sha256 } : undefined;
      await chrome.storage.session.set({ formProgress: { origin, expires, fingerprint, action: message.action,
        ...(checkpoint ? { checkpoint } : {}) } });
      return { ok: true };
    }
    if (!preview?.hosted || preview.expires <= Date.now() || preview.fingerprint !== message.fingerprint) return { ok: false };
    await chrome.storage.session.remove('preview');
    return { ok: true, preview };
  });
  stateUpdate = operation.then(() => undefined, () => undefined);
  operation.then(respond, () => respond({ ok: false }));
  return true;
});
