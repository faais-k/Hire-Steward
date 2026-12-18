import { useEffect, useState } from 'react';
import { api, type GmailDraftReview, type GmailDraftRecord } from '../api/client';

export function GmailDraftPanel({ planId, onChanged, disabled, publishedRecipient }: {
  planId?: string; onChanged?: () => void; disabled?: boolean; publishedRecipient?: string | null;
}) {
  const [connection, setConnection] = useState<Awaited<ReturnType<typeof api.getGmailDraftConnection>>>();
  const [oauth, setOauth] = useState('');
  const [recipient, setRecipient] = useState(publishedRecipient ?? '');
  const [review, setReview] = useState<GmailDraftReview>();
  const [draft, setDraft] = useState<GmailDraftRecord>();
  const [consent, setConsent] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  async function load() {
    setConnection(await api.getGmailDraftConnection());
    if (planId) setDraft((await api.getGmailDraft(planId)).draft ?? undefined);
  }

  useEffect(() => {
    if (typeof api.getGmailDraftConnection !== 'function') return;
    void load().catch(() => setError('Gmail draft status unavailable. Refresh before creating a draft.'));
  }, [planId]);

  async function run(action: () => Promise<void>) {
    setError('');
    setBusy(true);
    try {
      await action();
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Gmail draft action failed.');
    } finally {
      setBusy(false);
    }
  }

  const connected = connection?.state === 'connected' || connection?.state === 'expired';
  if (!connection?.enabled && !draft && !error) return planId ? null : <p>Gmail drafts can be enabled in Manual mode with <code>-EnableGmailDrafts</code>.</p>;
  return <section className="section-card" aria-label="Gmail draft handoff">
    <h4>Gmail draft handoff</h4>
    <p role="status">{connection?.state === 'revocation_required' ? `Revoke the existing draft grant for ${connection.mailbox} before connecting the new mailbox.` :
      connection?.state === 'reauthorization_required' ? 'Reconnect the draft account to verify the current mailbox.' :
      connection?.error === 'GMAIL_DRAFT_MAILBOX_REQUIRED' ? 'Set the exact Gmail draft mailbox in the private launcher configuration.' :
      connection?.error === 'GMAIL_DRAFT_MAILBOX_MISMATCH' ? 'Google authorized a different mailbox. Restart sign-in and select the configured account.' :
      connection?.state === 'not_configured' ? 'Gmail draft OAuth setup required.' :
      connected ? `Gmail draft account connected · ${connection.mailbox}` : (connection?.state || 'Checking Gmail connection…').replaceAll('_', ' ')}</p>
    {!planId && <>
      {connection?.enabled && !connected && ['disconnected', 'connect_failed', 'reauthorization_required'].includes(connection.state) &&
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => void run(async () => {
          setOauth((await api.connectGmailDrafts()).authorization_url);
          await load();
        })}>Prepare Google sign-in</button>}
      {oauth && <a href={oauth} target="_blank" rel="noreferrer">Open Google consent</a>}
      {connection?.enabled && <>
        <button type="button" className="btn-secondary" disabled={busy} onClick={() => void run(load)}>Refresh connection</button>
        {(connected || ['revocation_pending', 'revocation_required', 'reauthorization_required'].includes(connection.state)) && <button type="button" className="btn-secondary"
          disabled={busy} onClick={() => void run(async () => { await api.revokeGmailDrafts(); setOauth(''); await load(); })}>
          Revoke draft connection
        </button>}
      </>}
    </>}
    {draft && <>
      <p role="status">{draft.state === 'DRAFT_READY' && draft.last_check === 'NOT_FOUND'
        ? 'Needs Action · Gmail no longer lists this draft. Check Sent and record the outcome yourself.'
        : draft.state === 'DRAFT_READY' ? 'Needs Action · Draft saved. Review and send it yourself in Gmail.'
        : draft.state === 'PROVEN_NOT_SENT' ? 'Draft creation was rejected. Check the account and use the official handoff.'
        : 'Draft outcome needs review. Check Gmail Drafts before taking another application action.'}</p>
      {draft.draft_id && <p>Draft ID <code>{draft.draft_id}</code></p>}
      {draft.draft_id && connected && planId === draft.plan_id && <button type="button" className="btn-secondary" disabled={busy}
        onClick={() => void run(async () => {
          const result = await api.checkGmailDraft(planId);
          setDraft(current => current ? { ...current, last_check: result.status } : undefined);
        })}>Check draft in Gmail</button>}
      {draft.last_check === 'PRESENT' && <p role="status">The last check found this draft in Gmail.</p>}
      {draft.last_check === 'CONTENT_MATCHED' && <p role="status">Gmail returned the reviewed recipient, subject, message and both attachments.</p>}
      {draft.last_check === 'CONTENT_CHANGED' && <p role="status">The Gmail draft differs from the reviewed packet. Inspect the draft before sending.</p>}
      {draft.last_check === 'UNKNOWN' && <p role="status">The last check could not verify this draft in Gmail.</p>}
      <a href={draft.gmail_url || 'https://mail.google.com/mail/u/0/#drafts'} target="_blank" rel="noreferrer">Open Gmail Drafts</a>
    </>}
    {planId && !draft && connected && <>
      <label htmlFor="gmail-draft-recipient">Employer’s published application email</label>
      <input id="gmail-draft-recipient" type="email" className="form-input" value={recipient} disabled={busy || disabled}
        onChange={event => { setRecipient(event.target.value); setReview(undefined); setConsent(false); }} />
      <button type="button" className="btn-secondary" disabled={busy || disabled || !recipient.trim()} onClick={() => void run(async () => {
        setReview(await api.reviewGmailDraft(planId, recipient)); setConsent(false);
      })}>Review Gmail draft</button>
      {review && <>
        <p><strong>Save to Gmail mailbox</strong> {review.mailbox}</p>
        <p><strong>To</strong> {review.recipient}</p>
        <p><strong>Subject</strong> {review.subject}</p>
        <pre style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>{review.body}</pre>
        <p>Attachments · resume.docx and cover-letter.docx</p>
        <details><summary>Attachment fingerprints</summary><ul>
          <li><code>{review.resume_sha256}</code></li><li><code>{review.cover_letter_sha256}</code></li>
        </ul></details>
        <label><input type="checkbox" checked={consent} disabled={busy || disabled} onChange={event => setConsent(event.target.checked)} />
          {' '}Share this reviewed recipient, message and both attachments with Google and save them in this mailbox’s Drafts folder</label>
        <button type="button" className="btn-primary" disabled={busy || disabled || !consent} onClick={() => void run(async () => {
          try {
            setDraft(await api.createGmailDraft(planId, review.recipient, review.message_sha256));
          } catch (failure) {
            setReview(undefined);
            setConsent(false);
            await load();
            throw failure;
          } finally {
            onChanged?.();
          }
        })}>Create Gmail draft</button>
      </>}
    </>}
    {planId && connection?.enabled && !connected && !draft && <p>Connect your draft account in Settings &amp; Policy → Delivery connections.</p>}
    {error && <p role="alert">{error.includes('GMAIL_REAUTHORIZATION_REQUIRED')
      ? 'Reconnect the Gmail draft account in Settings & Policy.'
      : error.includes('GMAIL_TOKEN_REFRESH_FAILED')
      ? 'Google could not refresh the draft connection. Check the connection before trying again.'
      : error}</p>}
  </section>;
}
