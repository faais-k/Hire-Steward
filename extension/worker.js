const workspaceOrigin = 'http://127.0.0.1:8796';
const employer = 'hire-steward-controlled-demo';
const posting = '891ca362-b45e-48a8-901e-ac52d937bed6';
const contact = { name: 'Synthetic Candidate', email: 'candidate@example.test' };
let stateUpdate = Promise.resolve();

async function accept(message, sender) {
  if (sender.id || sender.frameId !== 0 || sender.origin !== workspaceOrigin || sender.url !== workspaceOrigin + '/'
      || message?.type !== 'hire-steward-controlled-preview-v1') {
    return { ok: false, reason: 'The message did not come from the controlled workbench.' };
  }
  const { pairing } = await chrome.storage.session.get('pairing');
  if (!pairing || pairing.expires < Date.now() || pairing.nonce !== message.nonce) {
    return { ok: false, reason: 'The pairing code expired or was already used.' };
  }
  const packet = message.packet;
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
  if (sender.id !== chrome.runtime.id || sender.url !== chrome.runtime.getURL('popup.html') || message?.type !== 'disconnect') return;
  const revoke = stateUpdate.then(() => chrome.storage.session.remove(['pairing', 'preview']));
  stateUpdate = revoke.then(() => undefined, () => undefined);
  revoke.then(() => respond({ ok: true }), () => respond({ ok: false }));
  return true;
});
