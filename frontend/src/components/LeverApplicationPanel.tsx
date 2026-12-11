import { useEffect, useId, useRef, useState } from 'react';
import { api } from '../api/client';
import type { LeverDelivery, LeverReview } from '../types';

const DELIVERY_TEXT: Record<LeverDelivery['status'], string> = {
  CONFIRMED: 'Lever confirmed the application.',
  REJECTED: 'Lever did not accept the application. Review the delivery code before taking another action.',
  CONFIRMATION_UNKNOWN: 'Lever delivery is uncertain. Check the employer portal before taking another action.',
};

interface LeverApplicationPanelProps {
  planId: string;
  onConfirmed?: () => void;
  disabled?: boolean;
  onDispatchStarted?: () => void;
  onDispatchSettled?: () => void;
  onExistingDelivery?: () => void;
}

export function LeverApplicationPanel({ planId, onConfirmed, disabled = false, onDispatchStarted,
  onDispatchSettled, onExistingDelivery }: LeverApplicationPanelProps) {
  const sectionId = useId();
  const [preview, setPreview] = useState<{ planId: string; application: LeverReview }>();
  const [delivery, setDelivery] = useState<LeverDelivery>();
  const [approved, setApproved] = useState(false);
  const [attempted, setAttempted] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const sendingPlan = useRef<string>();

  useEffect(() => {
    let active = true;
    async function loadReview() {
      try {
        const current = await api.getLeverDelivery(planId);
        if (!active) return;
        if (current.delivery) {
          setDelivery(current.delivery);
          if (current.delivery.status !== 'REJECTED') onExistingDelivery?.();
        } else if (current.configured) {
          const application = await api.reviewLeverApplication(planId);
          if (active) setPreview({ planId, application });
        }
      } catch {
        // An unavailable Lever form leaves the manual handoff available.
      }
    }
    void loadReview();
    return () => { active = false; };
  }, [planId]);

  const application = preview?.planId === planId ? preview.application : undefined;

  async function submit() {
    if (!application || !approved || disabled || sendingPlan.current === planId) return;
    sendingPlan.current = planId;
    onDispatchStarted?.();
    setAttempted(true);
    setBusy(true);
    setError('');
    try {
      const result = await api.sendLeverApplication(planId, application.submission_sha256);
      setDelivery(result);
    } catch {
      setError('Hire-Steward could not confirm delivery. Refresh the record and check the employer portal.');
    } finally {
      setPreview(undefined);
      setBusy(false);
      onDispatchSettled?.();
    }
  }

  async function refresh() {
    setBusy(true);
    try {
      const current = await api.getLeverDelivery(planId);
      if (current.delivery) {
        setDelivery(current.delivery);
        setError('');
        onDispatchSettled?.();
      } else {
        setError('There is no recorded delivery yet. Check the employer portal before taking another action.');
      }
    } catch {
      setError('Hire-Steward could not read the delivery record. Check the employer portal before taking another action.');
    } finally {
      setBusy(false);
    }
  }

  const notifiedDelivery = useRef<LeverDelivery>();
  useEffect(() => {
    if (delivery?.status === 'CONFIRMED' && notifiedDelivery.current !== delivery) {
      notifiedDelivery.current = delivery;
      onConfirmed?.();
    }
  }, [delivery, onConfirmed]);

  if (!application && !delivery && !attempted) return null;

  return (
    <section aria-labelledby={sectionId} style={{ marginTop: '16px', minWidth: 0 }}>
      <h3 id={sectionId}>Lever application</h3>
      {error && <p role="alert">{error}</p>}
      {delivery && <p role="status" style={{ overflowWrap: 'anywhere' }}>
        {DELIVERY_TEXT[delivery.status]}
        {delivery.provider_application_id && <> Application ID <code>{delivery.provider_application_id}</code>.</>}
        {delivery.error_code && <> Delivery code <code>{delivery.error_code}</code>.</>}
      </p>}
      {attempted && busy && !delivery && <p role="status">Checking Lever delivery…</p>}
      {((attempted && !delivery) || delivery?.status === 'CONFIRMATION_UNKNOWN') && (
        <button className="btn-secondary" type="button" disabled={busy} onClick={() => { void refresh(); }}>
          Refresh Lever delivery
        </button>
      )}
      {application && !attempted && !delivery && (
        <div style={{ minWidth: 0, overflowWrap: 'anywhere' }}>
          <dl style={{ display: 'grid', gridTemplateColumns: 'max-content minmax(0, 1fr)', gap: '4px 12px' }}>
            <dt>Lever site</dt><dd style={{ margin: 0 }}>{application.site}</dd>
            <dt>Posting ID</dt><dd style={{ margin: 0 }}>{application.posting_id}</dd>
            <dt>Applicant name</dt><dd style={{ margin: 0 }}>{application.applicant_name}</dd>
            <dt>Applicant email</dt><dd style={{ margin: 0 }}>{application.applicant_email}</dd>
            <dt>Résumé PDF SHA-256</dt><dd style={{ margin: 0 }}><code>{application.resume_pdf_sha256}</code></dd>
          </dl>
          <label htmlFor={sectionId + '-cover-letter'}>Cover letter</label>
          <textarea readOnly id={sectionId + '-cover-letter'} className="form-input" rows={6} value={application.cover_letter} />
          <label style={{ display: 'flex', gap: '8px', alignItems: 'baseline', margin: '8px 0' }}>
            <input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />
            I reviewed this application and approve submitting it to Lever.
          </label>
          <button className="btn-primary" type="button" disabled={!approved || disabled} onClick={() => { void submit(); }}>
            Submit application to Lever
          </button>
        </div>
      )}
    </section>
  );
}
