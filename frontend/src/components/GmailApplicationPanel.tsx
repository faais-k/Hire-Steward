import { useEffect, useId, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import type { GmailDelivery, GmailReview } from '../types';

const ERROR_TEXT: Record<string, string> = {
  GMAIL_RECIPIENT_NOT_ALLOWED: 'The operator must approve this exact email address.',
  GMAIL_EMAIL_CHANNEL_NOT_VERIFIED: 'The current posting does not clearly list this address as an application channel.',
  GMAIL_POSTING_NOT_VERIFIED: 'A current verified observation of the employer posting is required.',
  GMAIL_POSTING_ALREADY_CLAIMED: 'Hire-Steward already recorded a dispatch attempt for this opportunity.',
  GMAIL_DAILY_CAP_REACHED: 'The workspace has reached its daily application email limit.',
  GMAIL_SEND_DISABLED: 'Application email is disabled in the workspace launcher.',
};

export function GmailApplicationPanel({ planId, disabled = false, onDispatchStarted, onDispatchSettled, onExistingDelivery }: {
  planId: string;
  disabled?: boolean;
  onDispatchStarted?: () => void;
  onDispatchSettled?: () => void;
  onExistingDelivery?: () => void;
}) {
  const sectionId = useId();
  const [available, setAvailable] = useState(false);
  const [recipient, setRecipient] = useState('');
  const [preview, setPreview] = useState<GmailReview>();
  const [delivery, setDelivery] = useState<GmailDelivery>();
  const [sendAttempted, setSendAttempted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  useEffect(() => {
    let active = true;
    void Promise.all([api.getGmailConnection(), api.getGmailDelivery(planId)]).then(([status, state]) => {
      if (!active) return;
      setAvailable(status.send_available === true);
      setDelivery(state.delivery ?? undefined);
      if (state.delivery && state.delivery.status !== 'REJECTED') onExistingDelivery?.();
    }).catch(() => { /* Manual handoff stays available. */ });
    return () => { active = false; };
  }, [planId]);

  const review = async (event: FormEvent) => {
    event.preventDefault();
    if (disabled) return;
    setBusy(true);
    setError('');
    try {
      setPreview(await api.reviewGmailApplication(planId, recipient));
    } catch (failure) {
      const code = failure instanceof Error ? failure.message : '';
      setError(ERROR_TEXT[code] ?? 'Could not verify this address and packet. Review the source or use manual handoff.');
    } finally {
      setBusy(false);
    }
  };

  const refresh = async () => {
    const result = await api.getGmailDelivery(planId);
    setDelivery(result.delivery ?? undefined);
    if (result.delivery) setError('');
  };

  const send = async () => {
    if (!preview || sendAttempted || disabled) return;
    onDispatchStarted?.();
    setBusy(true);
    setSendAttempted(true);
    setError('');
    try {
      setDelivery(await api.sendGmailApplication(planId, preview));
    } catch {
      setError('The send outcome could not be confirmed. Refresh the record and check Gmail Sent before taking another action.');
      try { await refresh(); } catch { /* Keep the uncertainty visible. */ }
    } finally {
      setBusy(false);
      onDispatchSettled?.();
    }
  };

  if (!available && !delivery) return null;
  return (
    <section aria-labelledby={sectionId} style={{ marginTop: '16px' }}>
      <h3 id={sectionId}>Application email</h3>
      {error && <p role="alert">{error}</p>}
      {delivery && <p role="status">
        {delivery.status === 'ACCEPTED'
          ? 'Gmail accepted the message. Employer confirmation has not been recorded.'
          : delivery.status === 'REJECTED'
            ? 'Gmail did not accept the message. Review the delivery code before contacting the employer.'
            : 'Gmail delivery is uncertain. Check Gmail Sent before taking another action.'}
        {delivery.provider_message_id && <> Gmail message ID <code>{delivery.provider_message_id}</code>.</>}
        {delivery.error_code && <> Delivery code <code>{delivery.error_code}</code>.</>}
      </p>}
      {((sendAttempted && !delivery) || delivery?.status === 'CONFIRMATION_UNKNOWN') && (
        <button className="btn-secondary" type="button" disabled={busy} onClick={() => {
          setBusy(true);
          void refresh().then(() => onDispatchSettled?.())
            .catch(() => setError('Could not read the delivery record. Check Gmail Sent before taking another action.'))
            .finally(() => setBusy(false));
        }}>Refresh email delivery</button>
      )}
      {available && !delivery && !sendAttempted && (preview ? (
        <div>
          <p><strong>To</strong> {preview.recipient}</p>
          <p><strong>Subject</strong> {preview.subject}</p>
          <label htmlFor={sectionId + '-body'}>Reviewed message</label>
          <textarea readOnly id={sectionId + '-body'} className="form-input" rows={6} value={preview.body} />
          <p>Attachment {preview.attachment_name}</p>
          <p style={{ overflowWrap: 'anywhere' }}>SHA-256 <code>{preview.attachment_sha256}</code></p>
          <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
            <button className="btn-primary" type="button" disabled={busy || disabled} onClick={() => { void send(); }}>Confirm and send application email</button>
            <button className="btn-secondary" type="button" onClick={() => setPreview(undefined)}>Cancel email review</button>
          </div>
        </div>
      ) : (
        <form onSubmit={event => { void review(event); }}>
          <p>The current posting must list the recipient as an application channel.</p>
          <label htmlFor={sectionId + '-recipient'}>Application email address</label>
          <input id={sectionId + '-recipient'} className="form-input" type="email" required maxLength={254}
            value={recipient} onChange={event => setRecipient(event.target.value)} />
          <button className="btn-secondary" type="submit" disabled={busy || disabled || !recipient.trim()}>Review application email</button>
        </form>
      ))}
    </section>
  );
}
