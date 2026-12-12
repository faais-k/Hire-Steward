import { useState } from 'react';
import { api } from '../api/client';
import type { BrowserReview } from '../types';

type Preview = Extract<BrowserReview, { status: 'PREVIEW' }>;
type ExtensionReply = { ok: boolean; reason?: string };

function extensionRuntime() {
  return (window as Window & { chrome?: { runtime?: {
    sendMessage(id: string, message: unknown, callback: (reply?: ExtensionReply) => void): void;
    lastError?: { message?: string };
  } } }).chrome?.runtime;
}

export function ControlledExtensionHandoff({ planId, preview }: { planId: string; preview: Preview }) {
  const [code, setCode] = useState('');
  const [message, setMessage] = useState('');
  const [busy, setBusy] = useState(false);
  if (window.location.origin !== 'http://127.0.0.1:8796' || preview.employer !== 'hire-steward-controlled-demo') return null;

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
      const reply = await new Promise<ExtensionReply>((resolve) => {
        runtime.sendMessage(match[1], { type: 'hire-steward-controlled-preview-v1', nonce: match[2], packet }, (response) => {
          const failed = runtime.lastError;
          resolve(!failed && response ? response : { ok: false, reason: 'The extension could not be reached.' });
        });
      });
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
    <p>Generate a pairing code in Hire-Steward Controlled Assistant. This transfers the reviewed synthetic contact fields. Choose the PDFs separately in the employer form.</p>
    <label>Extension pairing code <input className="form-input" type="text" autoComplete="off" spellCheck={false}
      maxLength={65} value={code} onChange={event => setCode(event.target.value)} /></label>
    <button type="button" className="btn-secondary" disabled={busy || !code.trim()} onClick={() => void connect()}>
      {busy ? 'Checking approved form…' : 'Pair with Chrome extension'}
    </button>
    {message && <p role="status">{message}</p>}
  </details>;
}
