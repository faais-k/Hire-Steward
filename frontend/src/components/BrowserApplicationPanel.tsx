import { useId, useRef, useState } from 'react';
import { api } from '../api/client';
import type { BrowserDelivery, BrowserReview } from '../types';
import { ControlledExtensionHandoff } from './ControlledExtensionHandoff';

export function BrowserApplicationPanel({ planId, disabled, onStarted, onSettled, onConfirmed, controlled = true }: {
  planId: string;
  disabled: boolean;
  onStarted: () => void;
  onSettled: () => void;
  onConfirmed: () => void;
  controlled?: boolean;
}) {
  const heading = useId();
  const inFlight = useRef(false);
  const [busy, setBusy] = useState(false);
  const [review, setReview] = useState<BrowserReview>();
  const [delivery, setDelivery] = useState<BrowserDelivery>();
  const [attempted, setAttempted] = useState(false);
  const [approved, setApproved] = useState(false);
  const [error, setError] = useState('');

  async function run(action: 'review' | 'send' | 'refresh' | 'cancel') {
    if (inFlight.current || (action !== 'refresh' && disabled)) return;
    if (action === 'cancel' && (delivery?.status !== 'QUEUED' || !delivery.task_id)) return;
    if (action === 'send' && (!approved || review?.status !== 'PREVIEW' || attempted)) return;
    inFlight.current = true;
    setError('');
    setBusy(true);
    if (action === 'send') {
      setAttempted(true);
      onStarted();
    }
    try {
      if (action === 'review') {
        const previous = await api.getBrowserDelivery(planId);
        if (previous.delivery && !previous.delivery.review_available) {
          setDelivery(previous.delivery);
          if (previous.delivery.status !== 'REJECTED') onStarted();
          onSettled();
        } else {
          setApproved(false);
          const freshReview = await api.reviewBrowserApplication(planId);
          setAttempted(false);
          setDelivery(undefined);
          setReview(freshReview);
        }
      } else {
        if (action === 'cancel' && delivery?.task_id) await api.cancelTask(delivery.task_id);
        const outcome = action === 'send' && review?.status === 'PREVIEW'
          ? await api.sendBrowserApplication(planId, review.review_token)
          : (await api.getBrowserDelivery(planId)).delivery;
        if (outcome) {
          setDelivery(outcome);
          if (outcome.status === 'CONFIRMED') onConfirmed();
        } else {
          setError('There is no recorded receipt. Check the employer before trying another channel.');
        }
      }
    } catch (failure) {
      setError(action === 'review' && failure instanceof Error ? failure.message : 'Could not verify delivery. Refresh and check the employer record.');
    } finally {
      if (action !== 'review') onSettled();
      setBusy(false);
      inFlight.current = false;
    }
  }

  return <section aria-labelledby={heading} style={{ marginTop: 16, overflowWrap: 'anywhere' }}>
    <h3 id={heading}>{controlled ? 'Employer test form' : 'Managed browser'}</h3>
    {error && <p role="alert">{error}</p>}
    {busy && <p role="status">{attempted ? 'Checking delivery…' : 'Inspecting form…'}</p>}
    {review?.status === 'ACTION_NEEDED' && <div>
      <p role="status">{review.reason === 'BROWSER_SCREENING_ANSWER_REQUIRED'
        ? 'This form asks a screening question without an exact approved answer. Review the question and approve a fresh packet before trying again, or finish on the employer site.'
        : <>The form requires manual review. <code>{review.reason}</code></>}</p>
      {review.action_url && <p><a href={review.action_url} target="_blank" rel="noopener noreferrer">Open the employer draft to continue</a>. After completing the employer step, inspect the form again to review its current contents.</p>}
    </div>}
    {delivery && <p role="status">{delivery.phase === 'FILLING' ? 'The worker is filling and validating the reviewed form.'
      : delivery.phase === 'SUBMITTING' ? 'Submission has started. Wait for the employer receipt.'
      : delivery.status === 'QUEUED' ? 'Waiting for the local application worker.'
      : delivery.status === 'CONFIRMED' ? `The ${controlled ? 'employer test form' : 'employer form'} returned receipt ${delivery.provider_application_id}`
      : delivery.status === 'REJECTED' ? 'The form was stopped before dispatch.' : 'Delivery is uncertain. Check with the employer before using another channel.'}
      {delivery.error_code && <> <code>{delivery.error_code}</code></>}
    </p>}
    {((!attempted && !delivery) || delivery?.review_available) &&
      <button className="btn-secondary" type="button" disabled={busy || disabled} onClick={() => void run('review')}>
        {delivery?.review_available || (review?.status === 'ACTION_NEEDED' && review.action_url) ? 'Reinspect employer draft' : 'Inspect employer form'}
      </button>}
    {(attempted || delivery?.status === 'QUEUED' || delivery?.status === 'CONFIRMATION_UNKNOWN') && <button className="btn-secondary" type="button" disabled={busy} onClick={() => void run('refresh')}>Refresh browser delivery</button>}
    {delivery?.status === 'QUEUED' && delivery.task_id &&
      <button className="btn-secondary" type="button" disabled={busy || disabled} onClick={() => void run('cancel')}>Cancel before submission</button>}
    {review?.status === 'PREVIEW' && !attempted && !delivery && <div>
      <p>{review.employer} · {review.posting_id}<br />{review.destination}</p>
      <p>{review.name} · {review.email}</p>
      <details><summary>Fields and attachments</summary>
        <ul>{review.fields.map(field => <li key={field.name}>{field.label} → {field.answer ?? field.source}</li>)}</ul>
        <p>Résumé PDF <code>{review.resume_sha256}</code></p>
        <p>Cover letter PDF <code>{review.cover_letter_sha256}</code></p>
      </details>
      <p>{review.disclosure}</p>
      {controlled && <ControlledExtensionHandoff planId={planId} preview={review} />}
      <label><input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} /> I approve submitting this form with the reviewed packet.</label>
      <button className="btn-primary" type="button" disabled={!approved || disabled || busy} onClick={() => void run('send')}>
        {controlled ? 'Send to employer test form' : 'Queue reviewed application'}</button>
    </div>}
  </section>;
}
