import { useEffect, useId, useRef, useState } from 'react';
import { api } from '../api/client';
import type { BrowserDelivery, BrowserReview, BrowserSitePermission } from '../types';
import { ControlledExtensionHandoff } from './ControlledExtensionHandoff';

export function BrowserApplicationPanel({ planId, disabled, onStarted, onSettled, onConfirmed, onReviewed, controlled = true }: {
  planId: string;
  disabled: boolean;
  onStarted: () => void;
  onSettled: () => void;
  onConfirmed: () => void;
  onReviewed?: () => void;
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
  const [sitePermission, setSitePermission] = useState<BrowserSitePermission>();
  const [minutes, setMinutes] = useState(30);
  const [disclosureConfirmed, setDisclosureConfirmed] = useState(false);
  const permissionActive = Boolean(sitePermission?.action && (sitePermission.expires_at_ms ?? 0) > Date.now());

  useEffect(() => {
    if (controlled) return;
    let active = true;
    void api.getBrowserSitePermission(planId).then(permission => {
      if (active) setSitePermission(permission);
    }).catch(() => { if (active) setError('Could not read the current browser permission. Reopen Handoff to retry.'); });
    return () => { active = false; };
  }, [controlled, planId]);

  async function changePermission(action: 'INSPECT' | 'SUBMIT' | 'REVOKE') {
    if (inFlight.current || (action === 'SUBMIT' && !disclosureConfirmed)) return;
    inFlight.current = true;
    setBusy(true);
    setError('');
    try {
      setSitePermission(await api.updateBrowserSitePermission(planId, action, minutes));
      setReview(undefined);
      setApproved(false);
      setDisclosureConfirmed(false);
    } catch (failure) {
      setError(failure instanceof Error ? failure.message : 'Could not update browser permission.');
    } finally {
      inFlight.current = false;
      setBusy(false);
    }
  }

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
          onReviewed?.();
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
    {sitePermission?.available && <fieldset>
      <legend>Permission for this application</legend>
      {sitePermission.destination && <p>{sitePermission.destination}</p>}
      <p>{permissionActive && sitePermission.expires_at_ms
        ? `Allowed until ${new Date(sitePermission.expires_at_ms).toLocaleString()} · ${sitePermission.action === 'SUBMIT'
          ? 'Inspect and submit after form review' : 'Inspect only'}`
        : 'No active permission for the current packet.'}</p>
      {sitePermission.destination && <>
        <label>Permission duration
          <select value={minutes} disabled={busy || disabled} onChange={event => setMinutes(Number(event.target.value))}>
            <option value={10}>10 minutes</option>
            <option value={30}>30 minutes</option>
            <option value={60}>60 minutes</option>
          </select>
        </label>
        <button type="button" className="btn-secondary" disabled={busy || disabled}
          onClick={() => void changePermission('INSPECT')}>Allow form inspection</button>
        <label><input type="checkbox" checked={disclosureConfirmed} disabled={busy || disabled}
          onChange={event => setDisclosureConfirmed(event.target.checked)} /> Allow release of my reviewed contact details,
          approved screening answers and both PDFs after I approve this exact employer form.</label>
        <button type="button" className="btn-secondary" disabled={busy || disabled || !disclosureConfirmed}
          onClick={() => void changePermission('SUBMIT')}>Allow submission after review</button>
      </>}
      <button type="button" className="btn-secondary" disabled={busy} onClick={() => void changePermission('REVOKE')}>Revoke browser permission</button>
    </fieldset>}
    {busy && <p role="status">{attempted ? 'Checking delivery…' : 'Inspecting form…'}</p>}
    {review?.status === 'ACTION_NEEDED' && <div>
      <p role="status">{review.reason === 'BROWSER_SCREENING_ANSWER_REQUIRED'
        ? 'This form asks a screening question without an exact approved answer. Review the question and approve a fresh packet before trying again, or finish on the employer site.'
        : <>The form requires manual review. <code>{review.reason}</code></>}</p>
      {review.question && <p><strong>Employer question</strong> {review.question}</p>}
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
      <button className="btn-secondary" type="button" disabled={busy || disabled || (sitePermission?.available && !permissionActive)}
        onClick={() => void run('review')}>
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
      <button className="btn-primary" type="button" disabled={!approved || disabled || busy
        || (sitePermission?.available && (!permissionActive || sitePermission.action !== 'SUBMIT'))} onClick={() => void run('send')}>
        {controlled ? 'Send to employer test form' : 'Queue reviewed application'}</button>
    </div>}
  </section>;
}
