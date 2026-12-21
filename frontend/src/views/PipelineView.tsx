import React, { useState } from 'react';
import { api, ApiError } from '../api/client';
import type { TrackedApplication, TrackedApplicationDetail } from '../types';
import { ManualHandoffModal } from '../components/ManualHandoffModal';
import { DeliveryHistory } from '../components/DeliveryHistory';

interface PipelineViewProps {
  applications: TrackedApplication[];
  onTransitionStatus: (appId: string, targetStatus: string) => Promise<void>;
  onRefresh: () => Promise<void>;
  onSelectJobForPrep?: (jobId: string) => void;
  candidateMode?: boolean;
}

interface ApplicationSelection {
  summary: TrackedApplication;
  detail?: TrackedApplicationDetail;
  unavailable?: boolean;
}

const STAGES = [
  'SAVED',
  'PREPARING',
  'READY_FOR_REVIEW',
  'APPLIED',
  'INTERVIEWING',
  'OFFER_RECEIVED',
  'REJECTED',
  'WITHDRAWN',
  'ARCHIVED',
];

const INACTIVE_FOLLOW_UP_STAGES = new Set(['REJECTED', 'WITHDRAWN', 'ARCHIVED']);

const VALID_TRANSITIONS: Record<string, string[]> = {
  SAVED: ['PREPARING', 'READY_FOR_REVIEW', 'ARCHIVED'],
  PREPARING: ['READY_FOR_REVIEW', 'SAVED', 'ARCHIVED'],
  READY_FOR_REVIEW: ['PREPARING', 'SAVED', 'ARCHIVED'],
  APPLIED: ['INTERVIEWING', 'REJECTED', 'WITHDRAWN', 'ARCHIVED'],
  INTERVIEWING: ['OFFER_RECEIVED', 'REJECTED', 'WITHDRAWN', 'ARCHIVED'],
  OFFER_RECEIVED: ['WITHDRAWN', 'ARCHIVED'],
  REJECTED: ['ARCHIVED'],
  WITHDRAWN: ['ARCHIVED'],
  ARCHIVED: ['SAVED'],
};

function toLocalInputValue(value: string | null): string {
  if (!value) return '';
  const date = new Date(value);
  const local = new Date(date.getTime() - date.getTimezoneOffset() * 60_000);
  return local.toISOString().slice(0, 16);
}

function followUpReminder(application: TrackedApplication, now: Date): string | null {
  if (!application.follow_up_deadline || INACTIVE_FOLLOW_UP_STAGES.has(application.status)) return null;
  const deadline = new Date(application.follow_up_deadline);
  if (deadline < now) return 'Follow-up overdue';
  if (deadline.toDateString() === now.toDateString()) return 'Follow-up due today';
  return null;
}

function ApplicationSchedule({ application, onSaved, onRefresh }: {
  application: TrackedApplicationDetail;
  onSaved: (application: TrackedApplicationDetail) => void;
  onRefresh: PipelineViewProps['onRefresh'];
}) {
  const originalDeadline = toLocalInputValue(application.follow_up_deadline);
  const originalInterview = toLocalInputValue(application.next_interview_at);
  const originalNotes = application.notes ?? '';
  const [deadline, setDeadline] = useState(originalDeadline);
  const [interview, setInterview] = useState(originalInterview);
  const [notes, setNotes] = useState(originalNotes);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const deadlineChanged = deadline !== originalDeadline;
  const interviewChanged = interview !== originalInterview;
  const notesChanged = notes !== originalNotes;
  const hasChanges = deadlineChanged || interviewChanged || notesChanged;

  const save = async (event: React.FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    if (saving || !hasChanges) return;
    setError('');
    setStatus('');
    setSaving(true);
    try {
      const data: Parameters<typeof api.updateApplicationDetails>[1] = {
        expected_version: application.version,
      };
      if (deadlineChanged) data.follow_up_deadline = deadline ? new Date(deadline).toISOString() : null;
      if (interviewChanged) data.next_interview_at = interview ? new Date(interview).toISOString() : null;
      if (notesChanged) data.notes = notes;
      const saved = await api.updateApplicationDetails(application.id, data);
      onSaved(saved);
      setDeadline(toLocalInputValue(saved.follow_up_deadline));
      setInterview(toLocalInputValue(saved.next_interview_at));
      setNotes(saved.notes ?? '');
      setStatus(notesChanged ? 'Application details saved.' : 'Schedule saved.');
      await onRefresh().catch(() => setError('The pipeline list could not be refreshed.'));
    } catch (failure) {
      setError(failure instanceof ApiError && failure.status === 409
        ? 'This application changed. Refresh the pipeline, then close and reopen the schedule.'
        : 'The application details could not be saved. Try again.');
    } finally {
      setSaving(false);
    }
  };

  return (
    <form onSubmit={save} style={{ padding: '10px 0' }}>
      <div className="state-desc">Times use {Intl.DateTimeFormat().resolvedOptions().timeZone}.</div>
      <div style={{ display: 'flex', alignItems: 'end', flexWrap: 'wrap', gap: '12px' }}>
        <label>
          Follow-up deadline
          <input className="form-input" type="datetime-local" value={deadline} disabled={saving} onChange={(event) => {
            setDeadline(event.target.value);
            setStatus('');
          }} />
        </label>
        <label>
          Next interview
          <input className="form-input" type="datetime-local" value={interview} disabled={saving} onChange={(event) => {
            setInterview(event.target.value);
            setStatus('');
          }} />
        </label>
      </div>
      <label style={{ display: 'block', margin: '12px 0' }}>
        Private notes
        <textarea
          className="form-input"
          rows={3}
          maxLength={10000}
          value={notes}
          disabled={saving}
          style={{ display: 'block', width: '100%' }}
          onChange={(event) => {
            setNotes(event.target.value);
            setStatus('');
          }}
        />
      </label>
      <button type="submit" className="btn-primary" disabled={saving || !hasChanges}>
        {saving ? 'Saving schedule…' : 'Save schedule'}
      </button>
      {error && <div role="alert">{error}</div>}
      {status && <div role="status">{status}</div>}
    </form>
  );
}

export const PipelineView: React.FC<PipelineViewProps> = ({
  applications,
  onTransitionStatus,
  onRefresh,
  onSelectJobForPrep,
  candidateMode = false,
}) => {
  const [filterStage, setFilterStage] = useState<string>('');
  const [query, setQuery] = useState('');
  const [selection, setSelection] = useState<ApplicationSelection | null>(null);
  const [transitioningId, setTransitioningId] = useState<string | null>(null);
  const [handoffAppId, setHandoffAppId] = useState<string | null>(null);
  const selectedApp = selection?.detail ?? selection?.summary;
  const selectedDetail = selection?.detail;
  const now = new Date();

  const needsActionCount = applications.filter(app => app.action_required || app.status === 'READY_FOR_REVIEW').length;
  const filteredApps = applications.filter((app) => {
    if (query.trim()) {
      const haystack = [app.job_title, app.job?.title, app.employer_name, app.job?.employer_name].filter(Boolean).join(' ');
      if (!haystack.toLowerCase().includes(query.trim().toLowerCase())) return false;
    }
    if (filterStage === 'NEEDS_ACTION') return Boolean(app.action_required) || app.status === 'READY_FOR_REVIEW';
    if (filterStage === 'PREPARATION_ACTION') return app.status === 'READY_FOR_REVIEW' || app.status === 'PREPARING';
    if (filterStage && app.status !== filterStage) return false;
    return true;
  });

  const loadApplication = async (summary: TrackedApplication, previous?: ApplicationSelection) => {
    const pending = { summary };
    setSelection((current) => !previous || current === previous ? pending : current);
    try {
      const detail = await api.getApplication(summary.id);
      setSelection((current) => current === pending ? { summary, detail } : current);
    } catch {
      setSelection((current) => current === pending ? { summary, unavailable: true } : current);
    }
  };

  const handleStatusChange = async (appId: string, newStatus: string) => {
    setTransitioningId(appId);
    try {
      await onTransitionStatus(appId, newStatus);
      await onRefresh();
      if (selection?.summary.id === appId) await loadApplication(selection.summary, selection);
    } finally {
      setTransitioningId(null);
    }
  };

  return (
    <main className="view-container" id="pipeline-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Application Pipeline</h2>
            <div className="state-desc">Review prepared packets, follow up on applications, and reconcile delivery outcomes.</div>
          </div>
          <div className="desk-filters">
            <input type="search" className="form-input" aria-label="Search applications" placeholder="Search title or employer"
              value={query} onChange={event => setQuery(event.target.value)} />
            <select
              className="form-input"
              style={{ width: 'auto', padding: '6px 12px' }}
              value={filterStage}
              onChange={(e) => setFilterStage(e.target.value)}
              aria-label="Filter applications by stage"
            >
              <option value="">All Stages ({applications.length})</option>
              {candidateMode && <option value="NEEDS_ACTION">Needs Action ({needsActionCount})</option>}
              {candidateMode && <option value="PREPARATION_ACTION">Needs preparation or review</option>}
              {STAGES.map((s) => (
                <option key={s} value={s}>
                  {s.replace(/_/g, ' ')} ({applications.filter((a) => a.status === s).length})
                </option>
              ))}
            </select>
            <button type="button" className="btn-secondary" onClick={() => {
              if (selection) void loadApplication(selection.summary);
              void onRefresh();
            }}>
              Refresh
            </button>
          </div>
        </div>

        {applications.length === 0 ? (
          <div className="state-box" style={{ margin: '40px 0' }}>
            <div className="state-title">No Applications Tracked Yet</div>
            <div className="state-desc">
              {candidateMode ? 'In Find Jobs, choose Track Opportunity to save a role, or prepare an application and save the packet.'
                : 'Visit the Opportunities tab and click "Track Opportunity" to add a job to your pipeline.'}
            </div>
          </div>
        ) : (
          filteredApps.length ? <div className="pipeline-table-container" role="region" aria-label="Tracked applications" tabIndex={0}>
            <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--jp-border)', textAlign: 'left' }}>
                  <th style={{ padding: '10px 14px' }}>Job &amp; Employer</th>
                  <th style={{ padding: '10px 14px' }}>Status</th>
                  <th style={{ padding: '10px 14px' }}>Last Updated</th>
                  <th style={{ padding: '10px 14px' }}>Available Actions</th>
                </tr>
              </thead>
              <tbody>
                {filteredApps.map((app) => {
                  const allowed = VALID_TRANSITIONS[app.status] || [];
                  const isTransitioning = transitioningId === app.id;
                  const reminder = followUpReminder(app, now);

                  return (
                    <tr
                      key={app.id}
                      style={{ borderBottom: '1px solid var(--jp-border)', cursor: 'pointer' }}
                      onClick={() => loadApplication(app)}
                    >
                      <td style={{ padding: '12px 14px' }}>
                        <div style={{ fontWeight: 600 }}>{app.job_title || app.job?.title || `Job ${app.job_posting_id.slice(0, 8)}`}</div>
                        <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>
                          {app.employer_name || app.job?.employer_name || 'Direct Employer'}
                        </div>
                        {reminder && <div>{reminder}</div>}
                      </td>
                      <td style={{ padding: '12px 14px' }}>
                        <span className={`badge badge-status badge-${app.status.toLowerCase()}`}>
                          {app.action_required ? 'Needs Action' : app.status.replace(/_/g, ' ')}
                        </span>
                      </td>
                      <td style={{ padding: '12px 14px', fontSize: '13px', color: 'var(--jp-text-muted)' }}>
                        {new Date(app.updated_at).toLocaleDateString()}
                      </td>
                      <td style={{ padding: '12px 14px' }} onClick={(e) => e.stopPropagation()}>
                        <div style={{ display: 'flex', gap: '6px', flexWrap: 'wrap' }}>
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ fontSize: '11px', padding: '4px 8px' }}
                            onClick={() => loadApplication(app)}
                          >
                            Schedule
                          </button>
                          {onSelectJobForPrep && (
                            <button
                              type="button"
                              id={`pipeline-prep-btn-${app.id}`}
                              className="btn-secondary"
                              style={{ fontSize: '11px', padding: '4px 8px' }}
                              onClick={() => onSelectJobForPrep(app.job_posting_id)}
                              title="Prepare application materials for this job"
                            >
                              🛠️ Prep
                            </button>
                          )}
                          <button
                            type="button"
                            id={`pipeline-handoff-btn-${app.id}`}
                            className="btn-secondary"
                            style={{ fontSize: '11px', padding: '4px 8px' }}
                            onClick={() => setHandoffAppId(app.id)}
                            title="Open Manual Handoff Packet"
                          >
                            📦 Handoff
                          </button>
                          {allowed.map((next) => (
                            <button
                              key={next}
                              type="button"
                              className="btn-secondary"
                              style={{ fontSize: '11px', padding: '4px 8px' }}
                              disabled={isTransitioning}
                              onClick={() => handleStatusChange(app.id, next)}
                            >
                              → {next.replace(/_/g, ' ')}
                            </button>
                          ))}
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div> : <p role="status">No applications in this view. Choose another stage to see more.</p>
        )}
      </div>

      {selection && selectedApp && (
        <div className="section-card" style={{ marginTop: '20px' }}>
          <div className="section-header">
            <h3 className="section-title">{selectedApp.job_title || selectedApp.job?.title || `Job ${selectedApp.job_posting_id.slice(0, 8)}`}</h3>
            <button type="button" className="btn-secondary" onClick={() => setSelection(null)}>
              Close
            </button>
          </div>
          {selectedDetail ? (
            <>
              <ApplicationSchedule
                key={selectedDetail.id}
                application={selectedDetail}
                onSaved={(detail) => setSelection((current) => current === selection ? { ...selection, detail } : current)}
                onRefresh={onRefresh}
              />
              {selectedDetail.delivery && <DeliveryHistory delivery={selectedDetail.delivery} />}
              <h4>Application Audit History</h4>
              {selectedDetail.status_history.length === 0 ? (
                <p className="state-desc">No status transitions recorded.</p>
              ) : (
                <ul style={{ listStyle: 'none', padding: 0 }}>
                  {selectedDetail.status_history.map((event, index) => (
                    <li key={index} style={{ padding: '8px 0', borderBottom: '1px solid var(--jp-border)', fontSize: '13px' }}>
                      <span style={{ fontWeight: 600 }}>
                        {event.from_status ? `${event.from_status} → ${event.to_status}` : event.to_status}
                      </span>
                      <time dateTime={event.created_at} style={{ color: 'var(--jp-text-muted)', marginLeft: '12px' }}>
                        {new Date(event.created_at).toLocaleString()}
                      </time>
                      {event.transition_reason && <div className="state-desc">{event.transition_reason}</div>}
                    </li>
                  ))}
                </ul>
              )}
            </>
          ) : selection.unavailable ? (
            <div role="alert">
              Application details could not be loaded.{' '}
              <button type="button" className="btn-secondary" onClick={() => loadApplication(selection.summary)}>Retry</button>
            </div>
          ) : (
            <p role="status">Loading application details…</p>
          )}
        </div>
      )}

      {handoffAppId && (
        <ManualHandoffModal
          applicationId={handoffAppId}
          isOpen={Boolean(handoffAppId)}
          onClose={() => setHandoffAppId(null)}
          onSubmissionConfirmed={() => {
            if (selection?.summary.id === handoffAppId) void loadApplication(selection.summary);
            void onRefresh();
          }}
        />
      )}
    </main>
  );
};
