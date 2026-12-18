import React, { useEffect, useId, useLayoutEffect, useRef, useState } from 'react';
import { api, ApiError } from '../api/client';
import type { ManualHandoffPacket, TrackedApplicationDetail } from '../types';
import { GmailApplicationPanel } from './GmailApplicationPanel';
import { GmailDraftPanel } from './GmailDraftPanel';
import { LeverApplicationPanel } from './LeverApplicationPanel';
import { BrowserApplicationPanel } from './BrowserApplicationPanel';
import { BrowserQuestionPanel } from './BrowserQuestionPanel';
import { DeliveryHistory } from './DeliveryHistory';
import { ApplicationChannel } from './ApplicationChannel';
import { CandidateExtensionHandoff } from './ControlledExtensionHandoff';

interface ManualHandoffModalProps {
  applicationId: string;
  isOpen: boolean;
  onClose: () => void;
  openerRef?: React.RefObject<HTMLButtonElement>;
  onSubmissionConfirmed?: () => void;
  expectedPlanId?: string;
  reconciliationOnly?: boolean;
  rejectedGmailPlanId?: string;
  rejectedLeverPlanId?: string;
  onDispatchSettled?: () => void;
}

function currentLocalMinute() {
  const now = new Date();
  return new Date(now.getTime() - now.getTimezoneOffset() * 60_000).toISOString().slice(0, 16);
}

export const ManualHandoffModal: React.FC<ManualHandoffModalProps> = ({
  applicationId,
  isOpen,
  onClose,
  openerRef,
  onSubmissionConfirmed,
  expectedPlanId,
  reconciliationOnly = false,
  rejectedGmailPlanId,
  rejectedLeverPlanId,
  onDispatchSettled,
}) => {
  const [loadedPacket, setPacket] = useState<ManualHandoffPacket | null>(null);
  const [historyTarget, setHistoryTarget] = useState<TrackedApplicationDetail | null>(null);
  const [isLoading, setIsLoading] = useState(false);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [activeTab, setActiveTab] = useState<'resume' | 'cover_letter' | 'answers'>('resume');
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [copyError, setCopyError] = useState<string | null>(null);

  // Manual submission confirmation state
  const [notes, setNotes] = useState('');
  const [appliedAt, setAppliedAt] = useState(currentLocalMinute);
  const [isConfirming, setIsConfirming] = useState(false);
  const [confirmSuccess, setConfirmSuccess] = useState(false);
  const [leverConfirmed, setLeverConfirmed] = useState(false);
  const [confirmError, setConfirmError] = useState<string | null>(null);
  const [dispatchChannel, setDispatchChannel] = useState<'GMAIL' | 'LEVER' | 'BROWSER'>();
  const [dispatchPending, setDispatchPending] = useState(false);
  const [questionRefresh, setQuestionRefresh] = useState(0);
  const dialogRef = useRef<HTMLDialogElement>(null);
  const closeRef = useRef<HTMLButtonElement>(null);
  const titleId = useId();
  const submittedAtId = useId();
  const confirmationNotesId = useId();

  useLayoutEffect(() => {
    const dialog = dialogRef.current;
    if (!isOpen || !dialog) return;
    const opener = openerRef?.current ?? document.activeElement;
    dialog.showModal?.();
    if (!dialog.open) dialog.open = true;
    closeRef.current?.focus();
    return () => {
      dialog.close?.();
      if (opener instanceof HTMLElement) opener.focus();
    };
  }, [isOpen, openerRef]);

  useEffect(() => {
    if (isOpen && applicationId) {
      let current = true;
      setIsLoading(true);
      setPacket(null);
      setHistoryTarget(null);
      setLoadError(null);
      setCopiedKey(null);
      setCopyError(null);
      setConfirmSuccess(false);
      setLeverConfirmed(false);
      setConfirmError(null);
      setDispatchChannel(undefined);
      setDispatchPending(false);
      const read = reconciliationOnly
        ? api.getApplication(applicationId).then((res) => {
          if (!current) return;
          if (res.id === applicationId) setHistoryTarget(res);
          else setLoadError('The returned record belongs to a different application.');
        })
        : api.getApplicationHandoff(applicationId).then((res) => {
          if (!current) return;
          if (res.application_id === applicationId) setPacket(res);
          else setLoadError('The returned handoff belongs to a different application.');
        });
      void read
        .catch((err: unknown) => {
          if (current) setLoadError(err instanceof Error ? err.message : 'Failed to generate manual handoff packet.');
        })
        .finally(() => {
          if (current) setIsLoading(false);
        });
      return () => { current = false; };
    }
  }, [isOpen, applicationId, reconciliationOnly]);

  if (!isOpen) return null;

  const packet = loadedPacket?.application_id === applicationId ? loadedPacket : null;
  const history = historyTarget?.id === applicationId ? historyTarget : null;
  const delivery = history?.delivery ?? packet?.delivery;
  const reconciliation = delivery?.attempts.find(attempt => attempt.can_attest);
  const packetChanged = Boolean(packet && expectedPlanId && (
    packet.handoff_plan_id !== expectedPlanId || packet.material_status !== 'VERIFIED_APPROVED'
    || packet.review_required || packet.unresolved_gates.length > 0
  ));
  const dispatchChanged = Boolean(packet && expectedPlanId && (
    (packet.gmail_dispatch_plan_id && packet.gmail_dispatch_plan_id !== rejectedGmailPlanId)
    || (packet.lever_dispatch_plan_id && packet.lever_dispatch_plan_id !== rejectedLeverPlanId)
  ));
  const handoffUnavailable = packetChanged || dispatchChanged;
  const showMaterials = !reconciliationOnly && !reconciliation && !dispatchChannel && !(expectedPlanId && confirmSuccess);
  const confirmationPlanId = reconciliationOnly ? undefined : packet?.handoff_plan_id;
  const canRecord = reconciliationOnly
    ? Boolean(history && ['SAVED', 'PREPARING', 'READY_FOR_REVIEW'].includes(history.status)
      && !history.applied_at && history.submitted_resume_snapshot === null && history.submitted_cover_letter_snapshot === null)
    : Boolean(packet && !delivery?.related_hold && !handoffUnavailable && !dispatchChannel && !leverConfirmed
      && !packet.unresolved_gates.includes('APPLICATION_NOT_OPEN_FOR_SUBMISSION'));
  const confirmationVersion = reconciliationOnly ? history?.version : packet?.application_version;

  const startDispatch = (channel: 'GMAIL' | 'LEVER' | 'BROWSER') => {
    setDispatchChannel(channel);
    setDispatchPending(true);
  };

  const finishDispatch = () => {
    setDispatchPending(false);
    onDispatchSettled?.();
  };

  const observeDispatch = (channel: 'GMAIL' | 'LEVER') => {
    setDispatchChannel(current => current ?? channel);
    onDispatchSettled?.();
  };

  const handleCopy = async (text: string, key: string) => {
    setCopyError(null);
    setCopiedKey(null);
    try {
      await navigator.clipboard.writeText(text);
      setCopiedKey(key);
    } catch {
      setCopyError('Clipboard access failed. Select and copy the text manually.');
    }
  };

  const handleConfirmSubmission = async (e: React.FormEvent) => {
    e.preventDefault();
    if (confirmationVersion === undefined || !canRecord || isConfirming || confirmSuccess) return;
    setIsConfirming(true);
    setConfirmError(null);
    try {
      const observed = {
        applied_at: new Date(appliedAt).toISOString(),
        notes: notes.trim() || undefined,
        expected_version: confirmationVersion,
      };
      if (reconciliation) {
        await api.reconcileDelivery(applicationId, { ...observed, attempt_id: reconciliation.id });
      } else {
        await api.confirmSubmission(applicationId, { ...observed, ...(confirmationPlanId && packet ? {
          handoff_plan_id: confirmationPlanId,
          resume_markdown: packet.resume_markdown,
          cover_letter_markdown: packet.cover_letter_markdown,
        } : { record_without_materials: true }) });
      }
      setConfirmSuccess(true);
      if (onSubmissionConfirmed) {
        onSubmissionConfirmed();
      }
    } catch (err: unknown) {
      const staleHandoff = err instanceof ApiError && err.status === 409 && [
        'CONCURRENCY_CONFLICT', 'FACT_VERIFICATION_INVALID', 'HANDOFF_REVIEW_REQUIRED', 'HANDOFF_MATERIALS_CHANGED',
      ].includes(err.message);
      setConfirmError(staleHandoff
        ? 'The application or its evidence changed. Close and reopen Handoff to review the current materials.'
        : err instanceof Error ? err.message : 'Failed to record application confirmation.');
    } finally {
      setIsConfirming(false);
    }
  };

  const handleDownloadJson = () => {
    if (!packet) return;
    const blob = new Blob([JSON.stringify(packet, null, 2)], { type: 'application/json' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `handoff-packet-${packet.employer_handle}-${Date.now()}.json`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const gmailPlanId = expectedPlanId
    ? (rejectedGmailPlanId ? null : packet?.handoff_plan_id)
    : (packet?.gmail_dispatch_plan_id ?? packet?.handoff_plan_id);
  const leverPlanId = expectedPlanId
    ? (rejectedLeverPlanId ? null : packet?.handoff_plan_id)
    : (packet?.lever_dispatch_plan_id ?? packet?.handoff_plan_id);

  return (
    <dialog
      id="manual-handoff-modal"
      className="intake-dialog"
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(event) => {
        event.preventDefault();
        if (!isConfirming && !dispatchPending) onClose();
      }}
      style={{
        backgroundColor: 'var(--color-bg-card, #ffffff)',
        border: 0,
        padding: 0,
        borderRadius: '8px',
        color: 'inherit',
        maxWidth: '750px',
        maxHeight: 'min(90vh, calc(100dvh - 32px))',
        display: 'flex',
        flexDirection: 'column',
        boxShadow: '0 10px 25px rgba(0,0,0,0.2)',
        overflow: 'hidden',
      }}
    >
        {/* Header */}
        <div style={{ padding: '16px 20px', borderBottom: '1px solid var(--color-border, #e2e8f0)', display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
          <div>
            <h2 id={titleId} style={{ margin: 0, fontSize: '17px', fontWeight: 600 }}>
              {reconciliationOnly ? 'Reconcile application submission' : '📦 Manual Application Handoff Packet'}
            </h2>
            <span style={{ fontSize: '12px', color: 'var(--color-text-secondary, #64748b)' }}>
              {packet ? `${packet.job_title} at ${packet.employer_handle}` : isLoading
                ? reconciliationOnly ? 'Loading tracking record…' : 'Loading handoff materials…'
                : null}
            </span>
          </div>
          <button
            type="button"
            id="close-handoff-modal-btn"
            ref={closeRef}
            aria-label="Close handoff"
            onClick={onClose}
            disabled={isConfirming || dispatchPending}
            style={{ background: 'none', border: 'none', fontSize: '18px', cursor: 'pointer', color: '#64748b' }}
          >
            ✕
          </button>
        </div>

        {/* Content Body */}
        <div style={{ padding: '20px', overflowY: 'auto', flex: 1 }}>
          {delivery && (delivery.attempts.length > 0 || delivery.related_hold) && <DeliveryHistory delivery={delivery} />}
          {reconciliationOnly && delivery?.attempts.some(row => row.channel === 'GMAIL_DRAFT' && row.can_attest) && (
            <p><a href="https://mail.google.com/mail/u/0/#drafts" target="_blank" rel="noreferrer">Open Gmail Drafts</a></p>
          )}
          {isLoading && (
            <div role="status" style={{ textAlign: 'center', padding: '40px', color: '#64748b' }}>
              {reconciliationOnly ? 'Checking the current application version…' : 'Preparing application materials and checking eligibility…'}
            </div>
          )}

          {loadError && (
            <div role="alert" style={{ padding: '14px', backgroundColor: '#fee2e2', color: '#991b1b', borderRadius: '6px', fontSize: '13px' }}>
              ⚠️ {loadError}
            </div>
          )}

          {handoffUnavailable && (
            <p role="alert">{dispatchChanged
              ? 'A delivery record appeared. Close Handoff and refresh the application outcome.'
              : 'The approved packet has changed or no longer passes current checks. Close Handoff and validate it again.'}</p>
          )}

          {packet && !handoffUnavailable && (
            <div>
              {showMaterials && <div>
              {/* Destination URL & Status Banner */}
              <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', flexWrap: 'wrap', gap: '10px', marginBottom: '16px', backgroundColor: '#f8fafc', padding: '12px', borderRadius: '6px', border: '1px solid #e2e8f0' }}>
                <div>
                  <span style={{ fontSize: '11px', color: '#64748b', display: 'block' }}>Job reference</span>
                  {packet.destination_url ? (
                    <a
                      href={packet.destination_url}
                      target="_blank"
                      rel="noopener noreferrer"
                      style={{ fontSize: '13px', fontWeight: 600, color: '#0284c7', textDecoration: 'underline' }}
                    >
                      {packet.destination_url} ↗
                    </a>
                  ) : (
                    <span style={{ fontSize: '13px', color: '#334155' }}>No valid reference URL available</span>
                  )}
                </div>
                <div style={{ display: 'flex', gap: '8px' }}>
                  <span
                    className="badge"
                    style={{
                      fontSize: '11px',
                      padding: '4px 8px',
                      backgroundColor: packet.review_required ? '#fef3c7' : '#dcfce7',
                      color: packet.review_required ? '#92400e' : '#166534',
                      fontWeight: 600,
                    }}
                  >
                    {packet.material_status}
                  </span>
                  <button
                    type="button"
                    onClick={handleDownloadJson}
                    className="btn-secondary"
                    style={{ fontSize: '11px', padding: '4px 8px' }}
                  >
                    💾 Download JSON
                  </button>
                </div>
              </div>

              {/* Unresolved Gates Warnings */}
              {packet.unresolved_gates && packet.unresolved_gates.length > 0 ? (
                <div style={{ padding: '12px', backgroundColor: '#fffbeb', border: '1px solid #fef3c7', borderRadius: '6px', marginBottom: '16px', fontSize: '12px', color: '#92400e' }}>
                  <strong>⚠️ Unresolved Submission Gates:</strong>
                  <ul style={{ margin: '4px 0 0 0', paddingLeft: '20px' }}>
                    {packet.unresolved_gates.map((g, idx) => (
                      <li key={idx}>{g.replace(/_/g, ' ')}</li>
                    ))}
                  </ul>
                </div>
              ) : (
                <div style={{ padding: '10px', backgroundColor: '#f0fdf4', border: '1px solid #bbf7d0', borderRadius: '6px', marginBottom: '16px', fontSize: '12px', color: '#166534' }}>
                  ✓ Current eligibility and candidate approval verified.
                </div>
              )}
              {packet.instructions && <p>{packet.instructions}</p>}
              {packet.application_route && <ApplicationChannel route={packet.application_route} />}
              {copyError && <p role="alert">{copyError}</p>}

              {/* Materials Tabs Header */}
              <div style={{ display: 'flex', borderBottom: '1px solid #e2e8f0', marginBottom: '12px' }}>
                <button
                  type="button"
                  onClick={() => setActiveTab('resume')}
                  style={{
                    padding: '8px 16px',
                    fontSize: '13px',
                    fontWeight: activeTab === 'resume' ? 600 : 400,
                    border: 'none',
                    borderBottom: activeTab === 'resume' ? '2px solid #0284c7' : 'none',
                    background: 'none',
                    cursor: 'pointer',
                    color: activeTab === 'resume' ? '#0284c7' : '#64748b',
                  }}
                >
                  Tailored Resume
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab('cover_letter')}
                  style={{
                    padding: '8px 16px',
                    fontSize: '13px',
                    fontWeight: activeTab === 'cover_letter' ? 600 : 400,
                    border: 'none',
                    borderBottom: activeTab === 'cover_letter' ? '2px solid #0284c7' : 'none',
                    background: 'none',
                    cursor: 'pointer',
                    color: activeTab === 'cover_letter' ? '#0284c7' : '#64748b',
                  }}
                >
                  Tailored Cover Letter
                </button>
                <button
                  type="button"
                  onClick={() => setActiveTab('answers')}
                  style={{
                    padding: '8px 16px',
                    fontSize: '13px',
                    fontWeight: activeTab === 'answers' ? 600 : 400,
                    border: 'none',
                    borderBottom: activeTab === 'answers' ? '2px solid #0284c7' : 'none',
                    background: 'none',
                    cursor: 'pointer',
                    color: activeTab === 'answers' ? '#0284c7' : '#64748b',
                  }}
                >
                  Answer Bank ({packet.answers?.length || 0})
                </button>
              </div>

              {/* Tab 1: Resume */}
              {activeTab === 'resume' && (
                <div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '8px' }}>
                    <button
                      type="button"
                      id="copy-resume-btn"
                      className="btn-secondary"
                      onClick={() => handleCopy(packet.resume_markdown || 'No resume available', 'resume')}
                      style={{ fontSize: '11px', padding: '4px 10px' }}
                    >
                      {copiedKey === 'resume' ? '✓ Copied!' : '📋 Copy Resume Markdown'}
                    </button>
                  </div>
                  <pre
                    style={{
                      maxHeight: '220px',
                      overflowY: 'auto',
                      backgroundColor: '#f8fafc',
                      padding: '12px',
                      borderRadius: '6px',
                      fontSize: '12px',
                      lineHeight: '1.5',
                      border: '1px solid #e2e8f0',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                      margin: 0,
                    }}
                  >
                    {packet.resume_markdown || 'No tailored resume generated yet.'}
                  </pre>
                </div>
              )}

              {/* Tab 2: Cover Letter */}
              {activeTab === 'cover_letter' && (
                <div>
                  <div style={{ display: 'flex', justifyContent: 'flex-end', marginBottom: '8px' }}>
                    <button
                      type="button"
                      id="copy-cover-letter-btn"
                      className="btn-secondary"
                      onClick={() => handleCopy(packet.cover_letter_markdown || 'No cover letter available', 'cover_letter')}
                      style={{ fontSize: '11px', padding: '4px 10px' }}
                    >
                      {copiedKey === 'cover_letter' ? '✓ Copied!' : '📋 Copy Cover Letter'}
                    </button>
                  </div>
                  <pre
                    style={{
                      maxHeight: '220px',
                      overflowY: 'auto',
                      backgroundColor: '#f8fafc',
                      padding: '12px',
                      borderRadius: '6px',
                      fontSize: '12px',
                      lineHeight: '1.5',
                      border: '1px solid #e2e8f0',
                      whiteSpace: 'pre-wrap',
                      wordBreak: 'break-word',
                      margin: 0,
                    }}
                  >
                    {packet.cover_letter_markdown || 'No tailored cover letter generated.'}
                  </pre>
                </div>
              )}

              {/* Tab 3: Answers */}
              {activeTab === 'answers' && (
                <div style={{ maxHeight: '240px', overflowY: 'auto' }}>
                  {(!packet.answers || packet.answers.length === 0) ? (
                    <div style={{ textAlign: 'center', padding: '20px', color: '#64748b', fontSize: '13px' }}>
                      No consented answers attached to this application.
                    </div>
                  ) : (
                    packet.answers.map((ans, idx) => (
                      <div
                        key={idx}
                        style={{
                          marginBottom: '10px',
                          padding: '10px',
                          backgroundColor: '#f8fafc',
                          borderRadius: '6px',
                          border: '1px solid #e2e8f0',
                        }}
                      >
                        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start', marginBottom: '4px' }}>
                          <span style={{ fontSize: '12px', fontWeight: 600 }}>Q: {ans.question}</span>
                          <button
                            type="button"
                            className="btn-secondary"
                            onClick={() => handleCopy(ans.answer, `ans_${idx}`)}
                            style={{ fontSize: '10px', padding: '2px 6px' }}
                          >
                            {copiedKey === `ans_${idx}` ? '✓ Copied' : 'Copy'}
                          </button>
                        </div>
                        <div style={{ fontSize: '12px', color: '#334155' }}>A: {ans.answer}</div>
                      </div>
                    ))
                  )}
                </div>
              )}

              </div>}

              {!reconciliationOnly && !delivery?.related_hold && !confirmSuccess && packet.handoff_plan_id
                && (packet.material_status === 'VERIFIED_APPROVED' || delivery?.attempts.some(row => row.channel === 'GMAIL_DRAFT')) && (
                <GmailDraftPanel key={packet.handoff_plan_id} planId={packet.handoff_plan_id}
                  publishedRecipient={packet.application_route?.recipient}
                  disabled={isConfirming || Boolean(dispatchChannel)} onChanged={onDispatchSettled} />
              )}
              {!reconciliationOnly && !reconciliation && !confirmSuccess && packet.handoff_plan_id
                && packet.application_route?.channel === 'CHROME_ASSISTED' &&
                <CandidateExtensionHandoff key={packet.handoff_plan_id} planId={packet.handoff_plan_id}
                  onProgressSaved={() => { setQuestionRefresh(value => value + 1); void finishDispatch(); }}
                  disabled={isConfirming || Boolean(dispatchChannel)} />}
              {dispatchChannel && <p role="status">Close Handoff and refresh the delivery outcome before using another application channel.</p>}
              {!reconciliationOnly && !reconciliation && !delivery?.related_hold && (!expectedPlanId || !confirmSuccess) && gmailPlanId && (!dispatchChannel || dispatchChannel === 'GMAIL') && (
                <GmailApplicationPanel key={`gmail:${gmailPlanId}`} planId={gmailPlanId}
                  disabled={Boolean(expectedPlanId && isConfirming)}
                  onDispatchStarted={expectedPlanId ? () => startDispatch('GMAIL') : undefined}
                  onDispatchSettled={expectedPlanId ? finishDispatch : undefined}
                  onExistingDelivery={expectedPlanId ? () => observeDispatch('GMAIL') : undefined} />
              )}
              {!reconciliationOnly && !reconciliation && !delivery?.related_hold && !confirmSuccess && leverPlanId && (!dispatchChannel || dispatchChannel === 'LEVER') && (
                <LeverApplicationPanel
                  key={`lever:${leverPlanId}`}
                  planId={leverPlanId}
                  disabled={isConfirming}
                  onDispatchStarted={expectedPlanId ? () => startDispatch('LEVER') : undefined}
                  onDispatchSettled={expectedPlanId ? finishDispatch : undefined}
                  onExistingDelivery={expectedPlanId ? () => observeDispatch('LEVER') : undefined}
                  onConfirmed={() => {
                    setLeverConfirmed(true);
                    if (!expectedPlanId) onSubmissionConfirmed?.();
                  }}
                />
              )}
              {!reconciliationOnly && !reconciliation && !delivery?.related_hold && !confirmSuccess && packet.browser_dispatch_plan_id && (!dispatchChannel || dispatchChannel === 'BROWSER') && (
                <BrowserApplicationPanel key={packet.browser_dispatch_plan_id} planId={packet.browser_dispatch_plan_id}
                  controlled={packet.browser_delivery_controlled ?? undefined}
                  disabled={isConfirming} onStarted={() => startDispatch('BROWSER')} onSettled={finishDispatch}
                  onReviewed={() => setQuestionRefresh(value => value + 1)}
                  onConfirmed={() => { if (!expectedPlanId) onSubmissionConfirmed?.(); }} />
              )}
              {!reconciliationOnly && !confirmSuccess && packet.handoff_plan_id &&
                (packet.browser_dispatch_plan_id || packet.application_route?.channel === 'CHROME_ASSISTED') && (
                  <BrowserQuestionPanel key={packet.handoff_plan_id} planId={packet.handoff_plan_id} refresh={questionRefresh} />
                )}
            </div>
          )}

          {reconciliationOnly && history && !canRecord && <p role="status">This application is closed to new confirmations.</p>}
          {(reconciliationOnly ? history !== null : packet !== null && !handoffUnavailable) && (
              <div
                hidden={!canRecord}
                style={{ marginTop: '20px', borderTop: '1px solid #e2e8f0', paddingTop: '16px' }}
              >
                <h3 style={{ fontSize: '14px', fontWeight: 600, marginBottom: '6px' }}>
                  {confirmationPlanId ? 'Confirm Manual Application Submission' : 'Record a Past Submission'}
                </h3>
                <p style={{ fontSize: '12px', color: '#64748b', margin: '0 0 12px 0' }}>
                  {confirmationPlanId
                    ? 'Confirm that you already submitted these materials on the employer’s portal.'
                    : reconciliationOnly
                      ? 'Record a submission you verified independently. This records your confirmation without attaching submitted materials.'
                      : 'Record the date and any notes for a submission you already made.'}
                </p>

                {confirmSuccess ? (
                  <div role="status" style={{ padding: '12px', backgroundColor: '#dcfce7', color: '#166534', borderRadius: '6px', fontSize: '13px' }}>
                    ✅ Manual submission recorded. The application status is <strong>APPLIED</strong>.
                  </div>
                ) : (
                  <form onSubmit={handleConfirmSubmission}>
                    {confirmError && (
                      <div role="alert" style={{ padding: '8px', backgroundColor: '#fee2e2', color: '#991b1b', borderRadius: '4px', fontSize: '12px', marginBottom: '8px' }}>
                        ⚠️ {confirmError}
                      </div>
                    )}
                    <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: '12px', marginBottom: '12px' }}>
                      <div>
                        <label htmlFor={submittedAtId} style={{ display: 'block', fontSize: '11px', fontWeight: 600, marginBottom: '4px' }}>
                          Submission Timestamp
                        </label>
                        <input
                          id={submittedAtId}
                          type="datetime-local"
                          required
                          max={currentLocalMinute()}
                          value={appliedAt}
                          onChange={(e) => setAppliedAt(e.target.value)}
                          className="form-control"
                          style={{ width: '100%', padding: '6px', fontSize: '12px', borderRadius: '4px', border: '1px solid #cbd5e1' }}
                        />
                      </div>
                      <div>
                        <label htmlFor={confirmationNotesId} style={{ display: 'block', fontSize: '11px', fontWeight: 600, marginBottom: '4px' }}>
                          Confirmation Notes
                        </label>
                        <input
                          id={confirmationNotesId}
                          type="text"
                          value={notes}
                          onChange={(e) => setNotes(e.target.value)}
                          placeholder="e.g. Applied via Greenhouse portal with referral"
                          className="form-control"
                          style={{ width: '100%', padding: '6px', fontSize: '12px', borderRadius: '4px', border: '1px solid #cbd5e1' }}
                        />
                      </div>
                    </div>

                    <div style={{ display: 'flex', justifyContent: 'flex-end', gap: '10px' }}>
                      <button
                        type="button"
                        className="btn-secondary"
                        onClick={onClose}
                        disabled={isConfirming}
                        style={{ padding: '8px 16px', fontSize: '12px' }}
                      >
                        Close
                      </button>
                      <button
                        type="submit"
                        id="confirm-manual-submission-btn"
                        className="btn-primary"
                        disabled={isConfirming}
                        style={{ padding: '8px 16px', fontSize: '12px', fontWeight: 600 }}
                      >
                        {isConfirming ? 'Recording…' : confirmationPlanId ? 'Confirm Manual Submission' : 'Record Past Submission'}
                      </button>
                    </div>
                  </form>
                )}
              </div>
          )}
        </div>
    </dialog>
  );
};
