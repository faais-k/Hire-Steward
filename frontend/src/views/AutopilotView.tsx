import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api } from '../api/client';
import type { CampaignCandidate, CampaignDraft, CampaignStatus } from '../types';
import { ManualHandoffModal } from '../components/ManualHandoffModal';
import { ApplicationChannel } from '../components/ApplicationChannel';

type PacketValidation = NonNullable<CampaignStatus['packet_validation']>;

const STAGE_LABELS: Record<CampaignCandidate['stage'], string> = {
  DISCOVERED: 'Awaiting match', MATCHED: 'Awaiting policy checks', POLICY_CHECKED: 'Preparing draft',
  READY_FOR_REVIEW: 'Draft ready for review', REVIEW_REQUIRED: 'Needs attention',
  BLOCKED: 'Blocked by policy', STALE: 'Posting changed', STOPPED: 'Stopped',
};

const DELIVERY_LABELS: Record<NonNullable<CampaignCandidate['delivery_state']>, string> = {
  EXECUTING: 'Approved delivery in progress',
  RECONCILE: 'Delivery outcome needs review',
  TRACKING: 'Application in Pipeline',
  ACTION_NEEDED: 'Needs Action',
  STOPPED: 'Autopilot stopped for this opportunity.',
};

const ERRORS: Record<string, string> = {
  CAMPAIGN_SETTINGS_CHANGED: 'Settings changed in another session. Refresh before saving again.',
  CAMPAIGN_DISABLED: 'Enable local Autopilot before queuing a scan.',
  CAMPAIGN_DRAFT_NOT_FOUND: 'There is no draft to review for this opportunity.',
  CAMPAIGN_DRAFT_STALE: 'The posting or evidence has changed. Use Preparation to work from current information.',
};

const CANDIDATE_REASONS: Record<string, string> = {
  OUTSIDE_TARGET_ROLES: 'The job title and team do not match your target roles. Check your role preferences in Settings.',
  BROADENED_ROLES_DISABLED: 'The job falls in an excluded role category. Check your targeting preferences in Settings.',
  OUTSIDE_TARGET_WORKPLACE: 'The job’s workplace arrangement is outside your preferences.',
  OUTSIDE_TARGET_LOCATIONS: 'The job’s location is outside your preferences.',
  WORKPLACE_UNKNOWN: 'The posting does not establish its workplace arrangement.',
  LOCATION_UNKNOWN: 'The posting does not establish its work location.',
  SPONSORSHIP_UNKNOWN: 'The posting does not establish whether the employer offers the required sponsorship.',
  UNPAID_INDICATOR: 'The posting contains explicit unpaid-work wording.',
  QUALIFICATION_CONTRADICTED: 'A mandatory qualification conflicts with the current assessment.',
  QUALIFICATION_EVIDENCE_INCOMPLETE: 'Review missing evidence for the job’s qualifications.',
  AI_NATIVE_TOOL_CALL_MISSING: 'The selected Ollama model returned no native evidence call. Check the model in AI settings.',
  AI_NATIVE_TOOLS_PROVIDER_FAILED: 'Ollama could not complete local evidence retrieval. Check the selected model and connection.',
  AI_VERIFIED_EVIDENCE_REQUIRED: 'The draft needs verified evidence that matches this job.',
};

const PACKET_ACTIONS: Record<string, string> = {
  CAMPAIGN_PACKET_NOT_FROZEN: 'Freeze the campaign draft as a packet in Preparation.',
  USER_REVIEW_REQUIRED: 'Review the exact frozen packet in Preparation.',
  CANDIDATE_PLAN_APPROVAL_REQUIRED: 'Approve the exact reviewed packet in Preparation.',
  APPLICATION_NOT_OPEN_FOR_SUBMISSION: 'The tracked application is closed.',
  FACT_VERIFICATION_INVALID: 'Check the cited facts and active evidence before reviewing a fresh packet.',
  CAMPAIGN_DRAFT_STALE: ERRORS.CAMPAIGN_DRAFT_STALE,
  GMAIL_DRAFT_NEEDS_ACTION: 'Review the Gmail draft and record the actual outcome.',
  GMAIL_DRAFT_REVIEW_REQUIRED: 'Open Handoff to review and approve the Gmail draft.',
  GMAIL_CONNECTION_REQUIRED: 'Open Handoff for the published application address. Connect an approved Gmail draft account in Settings to create a draft.',
  CAMPAIGN_DELIVERY_STOPPED: 'The campaign stopped or changed. Review a fresh packet before delivery.',
  JOB_POSTING_CONTENT_DRIFT: ERRORS.CAMPAIGN_DRAFT_STALE,
  BROWSER_SCREENING_ANSWER_REQUIRED: 'Open Handoff to review the employer’s screening questions.',
  BROWSER_FORM_REVIEW_REQUIRED: 'Open Handoff and inspect the current employer form.',
  CHROME_REQUIRED_FIELDS: 'Complete the unanswered employer fields and review the attachments.',
  CHROME_FORM_CHANGED: 'Pair again to inspect the current form, or finish manually on the employer site.',
  CHROME_REVIEW_AND_COMPLETE: 'Review the prepared fields and finish the application in Chrome.',
};

function scanStatus(run: NonNullable<CampaignStatus['latest_run']>) {
  const phase = run.phase === 'APPROVED_BOARD_POLL' ? 'approved-board poll' : 'stored-posting scan';
  const outcome = run.status === 'COMPLETED' && run.outcome && run.outcome !== 'DISCOVERED'
    ? run.outcome : run.status;
  return `Latest ${phase} ${outcome.toLowerCase().replaceAll('_', ' ')}.`;
}

function packetStatus(validation: PacketValidation) {
  if (validation.reason_code === 'CANDIDATE_FORM_INSPECTION_QUEUED') return 'A read-only employer form inspection is queued.';
  if (validation.reason_code === 'CANDIDATE_FORM_REVIEW_REQUIRED') return 'Form inspection finished. Open Handoff to inspect and approve the current form.';
  if (validation.state === 'VALIDATED' && validation.reason_code) return 'The packet passed local checks. Open Handoff to resolve the employer form step.';
  if (validation.state === 'VALIDATED') return 'The exact frozen packet passed current local checks.';
  if (validation.state === 'EXECUTING') return validation.reason_code === 'STANDING_LEVER_QUEUED'
    ? 'Standing Lever delivery is queued. Refresh the validation or open System Health to check the task.'
    : 'Approved browser delivery is queued. Refresh the validation or open System Health to check the task.';
  if (validation.state === 'TRACKING') {
    return validation.application_status
      ? `Application tracked as ${validation.application_status.toLowerCase().replaceAll('_', ' ')}.`
      : 'Application tracked in Pipeline.';
  }
  if (validation.state === 'RECONCILE') return 'Check the delivery outcome before recording a past submission.';
  const { reason_code: reason } = validation;
  const action = reason
    ? PACKET_ACTIONS[reason] ?? `Check the current packet in Preparation (${reason.toLowerCase().replaceAll('_', ' ')}).`
    : 'Check the current packet in Preparation.';
  return `Action needed. ${action}`;
}

function dispatchStatus({ channel, status }: PacketValidation['dispatches'][number]) {
  const provider = { GMAIL: 'Gmail', LEVER: 'Lever', BROWSER: 'Browser' }[channel];
  switch (status) {
    case 'QUEUED': return 'Browser delivery is queued.';
    case 'ACCEPTED': return 'Gmail accepted the message. Employer confirmation has not been recorded.';
    case 'CONFIRMED': return channel === 'BROWSER' ? 'The employer form returned a confirmed receipt.' : 'Lever confirmed the application.';
    case 'REJECTED': return `${provider} rejected the dispatch.`;
    case 'CONFIRMATION_UNKNOWN': return `${provider} delivery is uncertain.`;
  }
}

export function AutopilotView({ active, candidateMode = false, onOpenPreparation, onOpenPipeline, onOpenSources, onOpenSettings, onApplicationChanged }: {
  active: boolean;
  candidateMode?: boolean;
  onOpenPreparation: (draft: CampaignDraft) => void;
  onOpenPipeline?: () => void;
  onOpenSources?: () => void;
  onOpenSettings?: () => void;
  onApplicationChanged?: () => void;
}) {
  const [campaign, setCampaign] = useState<CampaignStatus>();
  const [draft, setDraft] = useState<CampaignDraft>();
  const [limit, setLimit] = useState(25);
  const [scheduled, setScheduled] = useState(false);
  const [scheduleHour, setScheduleHour] = useState(23);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [handoff, setHandoff] = useState<PacketValidation>();
  const handoffOpener = useRef<HTMLButtonElement | null>(null);
  const refreshButton = useRef<HTMLButtonElement>(null);
  const requestSequence = useRef(0);

  const refreshCampaign = async (candidateId?: string) => {
    const request = ++requestSequence.current;
    const current = await api.getCampaign(candidateId);
    if (request !== requestSequence.current) return;
    setCampaign(current);
    return current;
  };

  const load = async () => {
    const current = await refreshCampaign(campaign?.packet_validation?.candidate_id);
    if (!current) return;
    setLimit(current.candidate_limit);
    setScheduled(current.scheduled);
    setScheduleHour(current.schedule_hour ?? 23);
  };

  const perform = async (action: () => Promise<void>) => {
    setBusy(true);
    setError('');
    setNotice('');
    try {
      await action();
    } catch (failure) {
      const message = failure instanceof Error ? failure.message : '';
      setError(ERRORS[message] ?? (message || 'The local campaign could not be updated.'));
    } finally {
      setBusy(false);
    }
  };

  useEffect(() => {
    if (!active) {
      setHandoff(undefined);
      return;
    }
    void perform(load);
    return () => { requestSequence.current += 1; };
  }, [active]);

  useEffect(() => {
    if (!active || !campaign || busy || handoff) return;
    const taskIsPending = (state?: string | null) => state === 'PENDING' || state === 'QUEUED' || state === 'RUNNING';
    const needsRefresh = taskIsPending(campaign.latest_run?.status) || campaign.candidates.some(candidate =>
      candidate.delivery_state === 'EXECUTING' || taskIsPending(candidate.task_status));
    if (!needsRefresh) return;
    const timeout = window.setTimeout(() => {
      void refreshCampaign(campaign.packet_validation?.candidate_id).catch(() => {
        setError('Could not refresh campaign progress. Use Refresh results to try again.');
      });
    }, 4000);
    return () => window.clearTimeout(timeout);
  }, [active, busy, campaign, handoff]);

  const openHandoff = (validation: PacketValidation, opener: HTMLButtonElement) => {
    handoffOpener.current = opener;
    void perform(async () => {
      const current = (await refreshCampaign(validation.candidate_id))?.packet_validation;
      if (!current) return;
      if (current.state === validation.state && current.application_id === validation.application_id
        && (current.state === 'RECONCILE' || current.plan_id === validation.plan_id)) {
        setHandoff(current);
      } else {
        setNotice('The application outcome changed. Review the current result.');
      }
    });
  };

  const refreshHandoffOutcome = () => {
    if (!handoff) return;
    void refreshCampaign(handoff.candidate_id).catch(() => {
      setError('The latest application outcome could not be loaded. Refresh results to check it again.');
    });
    onApplicationChanged?.();
  };

  const save = (event: FormEvent) => {
    event.preventDefault();
    if (!campaign) return;
    void perform(async () => {
      const settings = await api.updateCampaign(campaign.revision, { candidate_limit: limit, scheduled, schedule_hour: scheduleHour });
      setCampaign({ ...campaign, ...settings });
      setNotice('Autopilot settings saved.');
    });
  };

  const toggle = () => {
    if (!campaign) return;
    void perform(async () => {
      const settings = await api.updateCampaign(campaign.revision, { enabled: !campaign.enabled });
      setCampaign({ ...campaign, ...settings });
      setScheduled(settings.scheduled);
      setDraft(undefined);
      if (settings.enabled && candidateMode) {
        await api.startCampaign();
        setNotice('Auto Apply started. The worker will discover and prepare eligible opportunities.');
      } else {
        setNotice(settings.enabled ? 'Local Autopilot enabled.' : 'Autopilot stopped. Pending work can no longer advance.');
      }
      await load();
    });
  };

  const pauseOrResume = () => {
    if (!campaign?.enabled) return;
    void perform(async () => {
      const settings = await api.updateCampaign(campaign.revision, { paused: !campaign.paused });
      setCampaign({ ...campaign, ...settings });
      setDraft(undefined);
      setNotice(settings.paused ? 'Autopilot paused. Queued work and earlier campaign delivery approvals are fenced.'
        : 'Autopilot resumed. Queue a fresh scan or wait for the daily schedule.');
      await load();
    });
  };

  return (
    <main className="view-container" id="autopilot-view">
      <section className="section-card campaign-control" aria-labelledby="autopilot-heading">
        <div className="section-header">
          <h1 className="section-title" id="autopilot-heading">{candidateMode ? 'Auto Apply' : 'Autopilot'}</h1>
          {campaign && <span className="campaign-state" role="status">
            {campaign.paused ? 'Paused' : campaign.enabled ? 'Preparation enabled' : 'Stopped'}
          </span>}
        </div>
        <p className="state-desc">Match saved opportunities, check policy and prepare local drafts for review. You choose and confirm how to submit an approved application.</p>
        {campaign?.automatic_packet_freeze && <p>Eligible new applications can arrive with a frozen packet ready for your review.</p>}
        {error && <p role="alert">{error}</p>}
        {notice && <p role="status">{notice}</p>}
        {!campaign && busy && <p role="status">Loading local campaign…</p>}
        <div style={{ display: 'flex', gap: '8px', flexWrap: 'wrap' }}>
          {onOpenSources && <button type="button" className="btn-secondary" onClick={onOpenSources}>Configure sources</button>}
          {onOpenSettings && <button type="button" className="btn-secondary" onClick={onOpenSettings}>Policy and delivery settings</button>}
          <button ref={refreshButton} type="button" className="btn-secondary" disabled={busy} onClick={() => { void perform(load); }}>Refresh results</button>
          {campaign && <>
            <button type="button" className="btn-primary" disabled={busy} onClick={toggle}>
              {campaign.enabled ? 'Stop Autopilot' : candidateMode ? 'Start Auto Apply' : 'Enable local Autopilot'}
            </button>
            {campaign.enabled && <button type="button" className="btn-secondary" disabled={busy}
              onClick={pauseOrResume}>{campaign.paused ? 'Resume Autopilot' : 'Pause Autopilot'}</button>}
            <button type="button" className="btn-secondary" disabled={busy || !campaign.enabled || campaign.paused}
              onClick={() => { void perform(async () => {
                const queued = await api.startCampaign();
                setNotice(queued.created ? 'Scan queued. A running worker will pick it up.' : 'A scan has already been recorded for today.');
                await refreshCampaign(campaign.packet_validation?.candidate_id);
              }); }}>
              Queue today’s scan
            </button>
          </>}
        </div>
        {campaign?.latest_run && <p>{scanStatus(campaign.latest_run)}</p>}
        {campaign && (
          <form onSubmit={save} style={{ marginTop: '16px' }}>
            <fieldset disabled={busy || !campaign.enabled}>
              <legend>Local scan</legend>
              <label htmlFor="campaign-limit">Maximum opportunities per scan</label>
              <input className="form-input" id="campaign-limit" type="number" min="1" max="100" required
                value={Number.isFinite(limit) ? limit : ''} onChange={event => setLimit(event.target.valueAsNumber)} />
              <p><label><input type="checkbox" checked={scheduled} onChange={event => setScheduled(event.target.checked)} /> Schedule a daily scan</label></p>
              {scheduled && <label>Start hour in India time (0–23)
                <input className="form-input" type="number" min="0" max="23" required
                  value={Number.isFinite(scheduleHour) ? scheduleHour : ''} onChange={event => setScheduleHour(event.target.valueAsNumber)} />
              </label>}
              <button className="btn-secondary" type="submit">Save scan settings</button>
            </fieldset>
          </form>
        )}
      </section>

      {campaign && <section className="section-card campaign-results" aria-labelledby="campaign-results-heading">
        <h2 className="section-title" id="campaign-results-heading">Recent opportunities</h2>
        {campaign.candidates.length === 0 ? <p>No opportunities have been processed.</p> : (
          <ul>
            {campaign.candidates.map(candidate => {
              const validation = campaign.packet_validation?.candidate_id === candidate.id ? campaign.packet_validation : null;
              return (
                <li key={candidate.id}>
                  <h3>{candidate.job_title ?? candidate.posting_id}</h3>
                  {candidate.application_route && <ApplicationChannel route={candidate.application_route} />}
                  <p>{candidate.delivery_state ? DELIVERY_LABELS[candidate.delivery_state] : STAGE_LABELS[candidate.stage]}
                    {!candidate.delivery_state && candidate.reason_code
                      ? ` · ${CANDIDATE_REASONS[candidate.reason_code] ?? candidate.reason_code.toLowerCase().replaceAll('_', ' ')}` : ''}</p>
                  {candidate.delivery_state === 'TRACKING' && validation?.state !== 'TRACKING' && onOpenPipeline &&
                    <button type="button" className="btn-secondary" onClick={onOpenPipeline}>Open Pipeline</button>}
                  {candidate.task_status === 'FAILED' && <p>Processing failed. Check background tasks in System Health.</p>}
                  {candidate.stage === 'READY_FOR_REVIEW' && candidate.delivery_state !== 'TRACKING' && <>
                    <button type="button" className="btn-secondary" disabled={busy}
                      onClick={() => { void perform(async () => {
                        setDraft(undefined);
                        setDraft(await api.getCampaignDraft(candidate.id));
                      }); }}>Read local draft</button>
                    <button type="button" className="btn-secondary" disabled={busy}
                      onClick={() => { void perform(async () => {
                        await refreshCampaign(candidate.id);
                      }); }}>Validate frozen packet</button>
                  </>}
                  {validation && <>
                    <p role="status">{packetStatus(validation)}</p>
                    {validation.dispatches.length > 0 && <ul aria-label="Dispatch outcomes">
                      {validation.dispatches.map(dispatch => <li key={`${dispatch.channel}:${dispatch.plan_id}`}>
                        {dispatchStatus(dispatch)} {dispatch.provider_id && <code>{dispatch.provider_id}</code>}
                      </li>)}
                    </ul>}
                    {(validation.state === 'VALIDATED' || (validation.state === 'ACTION_NEEDED' && validation.packet_sha256))
                      && validation.application_id && validation.plan_id &&
                      <button type="button" className="btn-secondary" disabled={busy}
                        onClick={event => openHandoff(validation, event.currentTarget)}>Open approved handoff</button>}
                    {validation.state === 'RECONCILE' && validation.application_id &&
                      <button type="button" className="btn-secondary" disabled={busy}
                        onClick={event => openHandoff(validation, event.currentTarget)}>Reconcile outcome</button>}
                    {validation.state === 'TRACKING' && onOpenPipeline &&
                      <button type="button" className="btn-secondary" onClick={onOpenPipeline}>Open Pipeline</button>}
                  </>}
                </li>
              );
            })}
          </ul>
        )}
      </section>}

      {draft && <section className="section-card" aria-labelledby="campaign-draft-heading">
        <h2 className="section-title" id="campaign-draft-heading">{draft.frozen_packet ? 'Frozen packet' : 'Unreviewed materials'}</h2>
        <p>{draft.frozen_packet
          ? 'Open Preparation to review and separately approve the exact packet.'
          : 'Review the claims and current evidence before preparing a submission packet.'}</p>
        <label htmlFor="campaign-resume">Resume</label>
        <textarea id="campaign-resume" className="form-input" rows={8} readOnly value={draft.resume_markdown} />
        <label htmlFor="campaign-cover">Cover letter</label>
        <textarea id="campaign-cover" className="form-input" rows={7} readOnly value={draft.cover_letter_markdown} />
        <button type="button" className="btn-secondary" onClick={() => onOpenPreparation(draft)}>Open Preparation</button>
      </section>}
      {active && handoff?.application_id && <ManualHandoffModal
        key={`${handoff.application_id}:${handoff.plan_id}:${handoff.state}`}
        applicationId={handoff.application_id}
        expectedPlanId={handoff.state === 'VALIDATED' || handoff.packet_sha256 ? handoff.plan_id ?? undefined : undefined}
        reconciliationOnly={handoff.state === 'RECONCILE'}
        rejectedGmailPlanId={handoff.dispatches.find(dispatch => dispatch.channel === 'GMAIL' && dispatch.status === 'REJECTED')?.plan_id}
        rejectedLeverPlanId={handoff.dispatches.find(dispatch => dispatch.channel === 'LEVER' && dispatch.status === 'REJECTED')?.plan_id}
        isOpen
        openerRef={handoffOpener}
        onClose={() => {
          setHandoff(undefined);
          if (!handoffOpener.current?.isConnected) requestAnimationFrame(() => refreshButton.current?.focus());
          refreshHandoffOutcome();
        }}
        onDispatchSettled={refreshHandoffOutcome}
        onSubmissionConfirmed={refreshHandoffOutcome}
      />}

    </main>
  );
}
