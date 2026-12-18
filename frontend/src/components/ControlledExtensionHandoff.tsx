import { useState } from 'react';
import { api } from '../api/client';
import type { BrowserReview, ChromeFormAction, ChromeFormPreview } from '../types';

type Preview = Extract<BrowserReview, { status: 'PREVIEW' }>;
type ExtensionReply = { ok: boolean; reason?: string; action?: ChromeFormAction; checkpoint?: { question: string; form_sha256: string } };

function extensionRuntime() {
  return (window as Window & { chrome?: { runtime?: {
    sendMessage(id: string, message: unknown, callback: (reply?: ExtensionReply) => void): void;
    lastError?: { message?: string };
  } } }).chrome?.runtime;
}

function sendPairing(runtime: NonNullable<ReturnType<typeof extensionRuntime>>, id: string, message: unknown) {
  return new Promise<ExtensionReply>((resolve) => {
    runtime.sendMessage(id, message, (response) => {
      const failed = runtime.lastError;
      resolve(!failed && response ? response : { ok: false, reason: 'The extension could not be reached.' });
    });
  });
}

function isLoopbackWorkbenchOrigin(value: string) {
  try {
    const url = new URL(value);
    const port = Number(url.port);
    return url.origin === value && url.protocol === 'http:' && url.hostname === '127.0.0.1'
      && Number.isInteger(port) && port >= 1024 && port <= 65535;
  } catch {
    return false;
  }
}

export function ControlledExtensionHandoff({ planId, preview }: { planId: string; preview: Preview }) {
  const [code, setCode] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  if (!isLoopbackWorkbenchOrigin(window.location.origin) || preview.employer !== 'hire-steward-controlled-demo') return null;

  async function connect() {
    const match = /^([a-p]{32}):([a-f0-9]{32})$/.exec(code.trim());
    const runtime = extensionRuntime();
    if (!match || !runtime?.sendMessage) {
      setMessage('Load the controlled extension in this browser and enter its exact pairing code.');
      return;
    }
    setBusy(true);
    setMessage('');
    try {
      const current = await api.reviewBrowserApplication(planId);
      if (current.status !== 'PREVIEW' || current.destination !== preview.destination
          || current.form_sha256 !== preview.form_sha256 || current.email !== preview.email
          || current.resume_sha256 !== preview.resume_sha256 || current.cover_letter_sha256 !== preview.cover_letter_sha256) {
        setMessage('The form or approved packet changed. Inspect it again before pairing.');
        return;
      }
      const packet = {
        destination: current.destination, employer: current.employer, posting_id: current.posting_id,
        name: current.name, email: current.email, resume_sha256: current.resume_sha256,
        cover_letter_sha256: current.cover_letter_sha256,
      };
      const reply = await sendPairing(runtime, match[1], { type: 'hire-steward-controlled-preview-v1', nonce: match[2], packet });
      setMessage(reply.ok ? 'Paired for this synthetic posting. Open the employer form from the extension.' : reply.reason ?? 'Pairing failed.');
      if (reply.ok) setCode('');
    } catch {
      setMessage('Could not revalidate the approved preview. Inspect the employer form again.');
    } finally {
      setBusy(false);
    }
  }

  return <details>
    <summary>Fill the synthetic form with Chrome</summary>
    <p>Generate a pairing code in Hire-Steward Assistant. This transfers the reviewed synthetic contact fields. Choose the PDFs separately in the employer form.</p>
    <label>Extension pairing code <input className="form-input" type="text" autoComplete="off" spellCheck={false}
      maxLength={65} value={code} onChange={event => setCode(event.target.value)} /></label>
    <button type="button" className="btn-secondary" disabled={busy || !code.trim()} onClick={() => void connect()}>
      {busy ? 'Checking approved form…' : 'Pair with Chrome extension'}
    </button>
    {message && <p role="status">{message}</p>}
  </details>;
}

export function CandidateExtensionHandoff({ planId, disabled, onProgressSaved }: {
  planId: string; disabled: boolean; onProgressSaved: () => void;
}) {
  const [code, setCode] = useState('');
  const [consent, setConsent] = useState(false);
  const [includeApprovedAnswers, setIncludeApprovedAnswers] = useState(false);
  const [review, setReview] = useState<ChromeFormPreview>();
  const [paired, setPaired] = useState<{ id: string; fingerprint: string }>();
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState('');
  const localOrigin = isLoopbackWorkbenchOrigin(window.location.origin);

  async function reviewFields() {
    if (!localOrigin || disabled || busy || !consent) return;
    setBusy(true);
    setMessage('');
    try {
      setReview(await api.reviewChromeAssistance(planId, includeApprovedAnswers));
      setMessage('Review the exact contact fields and any approved answers below before pairing.');
    } catch (failure) {
      setReview(undefined);
      setMessage(failure instanceof Error ? failure.message : 'Could not review the current application packet.');
    } finally {
      setBusy(false);
    }
  }

  async function pair() {
    const match = /^([a-p]{32}):([a-f0-9]{32})$/.exec(code.trim());
    const runtime = extensionRuntime();
    if (!localOrigin || disabled || busy || !consent || !review || !match || !runtime?.sendMessage) {
      setMessage('Load the extension and enter the current one-time pairing code.');
      return;
    }
    setBusy(true);
    setMessage('');
    try {
      const packet = await api.reviewChromeAssistance(planId, includeApprovedAnswers);
      const reviewed = (value: ChromeFormPreview) => JSON.stringify({ ...value, expires_at_ms: 0 });
      if (reviewed(packet) !== reviewed(review)) {
        setReview(packet);
        setMessage('The packet or approved answers changed. Review the current values before pairing.');
        return;
      }
      const reply = await sendPairing(runtime, match[1], { type: 'hire-steward-lever-contact-v1', nonce: match[2], packet });
      setMessage(reply.ok ? 'Paired for one review. Activate the extension in the exact employer tab and inspect the form.' : reply.reason ?? 'Pairing failed.');
      if (reply.ok) {
        setPaired({ id: match[1], fingerprint: packet.packet_fingerprint });
        setCode('');
        setConsent(false);
        setIncludeApprovedAnswers(false);
        setReview(undefined);
      }
    } catch (failure) {
      setMessage(failure instanceof Error ? failure.message : 'Could not revalidate the reviewed packet.');
    } finally {
      setBusy(false);
    }
  }

  async function saveProgress() {
    const runtime = extensionRuntime();
    if (!runtime || !paired || busy || disabled) return;
    setBusy(true);
    try {
      const reply = await sendPairing(runtime, paired.id, {
        type: 'hire-steward-form-progress-v1', fingerprint: paired.fingerprint,
      });
      if (!reply.ok || !reply.action) {
        setMessage(reply.reason ?? 'Inspect the paired employer form first.');
        return;
      }
      await api.saveChromeFormProgress(planId, paired.fingerprint, reply.action, reply.checkpoint);
      setMessage('Saved in Applications under Needs Action. Finish and submit on the employer site yourself.');
      onProgressSaved();
    } catch (failure) {
      setMessage(failure instanceof Error ? failure.message : 'Could not save form progress.');
    } finally {
      setBusy(false);
    }
  }

  if (!localOrigin) return <p>Chrome pairing requires the workbench to use its loopback address, <code>http://127.0.0.1:&lt;current-port&gt;</code>.</p>;
  return <details>
    <summary>Use the Chrome assistant</summary>
    <p>Open the extension popup from this workbench tab to bind its one-time code to this exact local origin. It fills only supported fields shown in the preview. Attachments and final submission remain yours.</p>
    <label>Extension pairing code <input className="form-input" type="text" autoComplete="off" spellCheck={false}
      maxLength={65} value={code} onChange={event => setCode(event.target.value)} /></label>
    <label><input type="checkbox" checked={consent} disabled={busy || disabled} onChange={event => {
      setConsent(event.target.checked); setReview(undefined); setMessage('');
    }} /> Release my reviewed name and email to this exact form for preview and filling.</label>
    <label><input type="checkbox" checked={includeApprovedAnswers} disabled={busy || disabled || !consent}
      onChange={event => { setIncludeApprovedAnswers(event.target.checked); setReview(undefined); setMessage(''); }} />
      Also include only consented, non-sensitive answers already frozen in this reviewed packet.</label>
    <button type="button" className="btn-secondary" disabled={disabled || busy || !consent}
      onClick={() => void reviewFields()}>{busy ? 'Reviewing packet…' : 'Review fields and answers'}</button>
    {review && <div aria-label="Reviewed extension disclosure">
      <p><strong>Destination:</strong> <code>{review.destination}</code></p>
      <p><strong>Name:</strong> {review.name} · <strong>Email:</strong> {review.email}</p>
      {review.approved_answers.length > 0 ? <ul>{review.approved_answers.map((answer, index) => (
        <li key={`${answer.category}-${index}`}><strong>{answer.question}</strong>: {answer.answer}</li>
      ))}</ul> : includeApprovedAnswers && <p>No reusable non-sensitive approved answers are available in this packet.</p>}
      <p>Documents are not sent to the extension. Choose files yourself on the employer page.</p>
      <button type="button" className="btn-secondary" disabled={disabled || busy || !code.trim()}
        onClick={() => void pair()}>{busy ? 'Rechecking packet…' : 'Pair and share these reviewed fields'}</button>
    </div>}
    {paired && <button type="button" className="btn-secondary" disabled={disabled || busy}
      onClick={() => void saveProgress()}>Save form progress</button>}
    {message && <p role="status">{message}</p>}
  </details>;
}
