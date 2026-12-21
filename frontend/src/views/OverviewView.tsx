import React, { useEffect, useState } from 'react';
import { api } from '../api/client';
import type { ActivityEvent, AiStatus, CampaignStatus, JobPosting, SystemStatus, TrackedApplication, UserSettings } from '../types';
import { ActivityItem } from '../components/ActivityItem';

interface OverviewViewProps {
  active: boolean;
  onNavigate: (view: string) => void;
  opportunitiesCount: number;
  pipelineCount: number;
  factsCount: number;
  verifiedFactsCount: number;
  profileScore: number;
  candidateMode?: boolean;
  jobs?: JobPosting[];
  applications?: TrackedApplication[];
  setup?: React.ReactNode;
}

export const OverviewView: React.FC<OverviewViewProps> = ({
  active,
  onNavigate,
  opportunitiesCount,
  pipelineCount,
  factsCount,
  verifiedFactsCount,
  profileScore,
  candidateMode = false,
  jobs = [],
  applications = [],
  setup,
}) => {
  const [activities, setActivities] = useState<ActivityEvent[]>([]);
  const [loading, setLoading] = useState(false);
  const [activityUnavailable, setActivityUnavailable] = useState(false);
  const [aiStatus, setAiStatus] = useState<AiStatus | null>();
  const [system, setSystem] = useState<SystemStatus | null>();
  const [campaign, setCampaign] = useState<CampaignStatus | null>();
  const [settings, setSettings] = useState<UserSettings | null>();

  const loadActivities = async () => {
    setLoading(true);
    setActivityUnavailable(false);
    try {
      const data = await api.getActivity(10);
      setActivities(data);
    } catch {
      setActivityUnavailable(true);
    } finally {
      setLoading(false);
    }
  };

  const loadAiStatus = async () => {
    setAiStatus(undefined);
    try {
      setAiStatus(await api.getAiStatus());
    } catch {
      setAiStatus(null);
    }
  };

  const refresh = () => {
    void loadActivities();
    void loadAiStatus();
    setSystem(undefined);
    api.getSystemStatus().then(setSystem).catch(() => setSystem(null));
    if (candidateMode) {
      api.getCampaign().then(setCampaign).catch(() => setCampaign(null));
      api.getSettings().then(setSettings).catch(() => setSettings(null));
    }
  };

  useEffect(() => {
    if (active) refresh();
  }, [active, candidateMode]);

  const remaining = aiStatus?.remaining_budget_usd;
  const cap = aiStatus?.budget_cap_usd;
  const mode = aiStatus?.active_mode ?? aiStatus?.provider_mode;
  const budgetLoading = aiStatus === undefined;
  const budgetText = typeof remaining === 'number' && Number.isFinite(remaining)
    ? `$${remaining.toFixed(2)}`
    : budgetLoading ? 'Loading budget…' : 'Budget unavailable';
  const needsAction = applications.filter(application => application.action_required || application.status === 'READY_FOR_REVIEW').length;
  const recordedApplications = applications.filter(application => application.applied_at).length;
  const suggestedJobs = jobs.filter(job => job.match_tier === 'STRONG_MATCH').slice(0, 4);
  const agentState = campaign ? campaign.paused ? 'Paused' : campaign.enabled ? 'Preparation enabled' : 'Stopped'
    : campaign === null ? 'Unavailable' : 'Checking…';

  return (
    <main className="view-container" id="overview-view">
      {candidateMode && <section className="workspace-brief" aria-labelledby="workspace-brief-heading">
        <div className="workspace-brief-heading">
          <div><h2 id="workspace-brief-heading">Your application desk</h2>
            <p>Review promising roles, prepare grounded materials and handle pending decisions.</p></div>
          <button type="button" className="btn-primary" onClick={() => onNavigate('opportunities')}>Find Jobs</button>
        </div>
        <dl className="workspace-brief-metrics">
          <div><dt>Job agent</dt><dd>{agentState}</dd></div>
          <div><dt>Needs action</dt><dd>{needsAction}</dd></div>
          <div><dt>Recorded applications</dt><dd>{recordedApplications}</dd></div>
          <div><dt>Daily limit</dt><dd>{settings ? settings.daily_application_cap ?? 'Unset' : '—'}</dd></div>
        </dl>
      </section>}
      {profileScore < 100 || !verifiedFactsCount ? setup : undefined}
      <div className="dashboard-kpi-grid">
        <div className="kpi-card">
          <span className="kpi-label">Saved postings</span>
          <span className="kpi-val" id="dash-opportunities-count">{opportunitiesCount}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Tracked Applications</span>
          <span className="kpi-val" id="dash-pipeline-count">{pipelineCount}</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Candidate Facts</span>
          <span className="kpi-val" id="dash-facts-count">{factsCount}</span>
          <span className="kpi-sub">All review states</span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">Profile field coverage</span>
          <span className="kpi-val" id="dash-profile-pct">{profileScore}%</span>
          <span className="kpi-sub" id="dash-profile-health-label">
            {profileScore >= 100 ? 'All scored fields filled' : 'Profile fields to review'}
          </span>
        </div>
        <div className="kpi-card">
          <span className="kpi-label">AI Budget Left</span>
          <span className="kpi-val" id="dash-ai-budget" aria-live="polite">{budgetText}</span>
          {typeof cap === 'number' && Number.isFinite(cap) && (
            <span className="kpi-sub">
              Cap: ${cap.toFixed(2)}{mode && ` · Configured mode: ${mode}`}
            </span>
          )}
        </div>
      </div>

      <div className="overview-decisions">
        <section className="section-card onboarding-ledger" aria-labelledby="onboarding-title">
          <div>
            <h2 className="section-title" id="onboarding-title">Your next decisions</h2>
            <p className="state-desc">Keep your profile current, verify evidence, and review opportunities before preparing an application.</p>
          </div>
          <ul className="onboarding-steps">
            <li><div><strong>Profile fields</strong><span>{profileScore}% field coverage</span></div>
              <button type="button" className="btn-secondary" onClick={() => onNavigate('profile')}>Review profile</button></li>
            <li><div><strong>Candidate evidence</strong><span>{verifiedFactsCount} candidate-verified of {factsCount} facts</span></div>
              <button type="button" className="btn-secondary" id="qa-upload-resume" onClick={() => onNavigate('evidence')}>Review evidence</button></li>
            <li><div><strong>Opportunities</strong><span>{opportunitiesCount === 0
              ? 'Add a saved posting to start'
              : `${opportunitiesCount} saved ${opportunitiesCount === 1 ? 'posting' : 'postings'}`}</span></div>
              <button type="button" className="btn-secondary" id="qa-explore-jobs" onClick={() => onNavigate('opportunities')}>Review opportunities</button></li>
          </ul>
        </section>
        <section className="section-card overview-services" aria-labelledby="overview-services-title">
          <h2 className="section-title" id="overview-services-title">Agent activity</h2>
          {system === undefined ? <p role="status">Checking local services…</p> : system === null ? (
            <p role="status">Local service status is unavailable.</p>
          ) : (
            <dl className="overview-service-list">
              <div><dt>Worker</dt><dd>{system.worker?.status?.toLowerCase().replaceAll('_', ' ') ?? 'Unavailable'}</dd></div>
              <div><dt>Scheduler</dt><dd>{system.scheduler?.status?.toLowerCase().replaceAll('_', ' ') ?? 'Unavailable'}</dd></div>
              <div><dt>Pending tasks</dt><dd className="num">{system.queue?.counts_available ? system.queue.pending : 'Unavailable'}</dd></div>
            </dl>
          )}
          <button type="button" className="btn-secondary" onClick={() => onNavigate('system')}>Open system health</button>
        </section>
      </div>

      {candidateMode && <section className="section-card" aria-labelledby="overview-matches">
        <div className="section-header"><h2 className="section-title" id="overview-matches">Strong matches</h2>
          <button className="btn-secondary" type="button" onClick={() => onNavigate('opportunities')}>Explore jobs</button></div>
        {suggestedJobs.length ? <ul className="onboarding-steps">
          {suggestedJobs.map(job => <li key={job.id}><div><strong>{job.title}</strong><span>{job.employer_name}</span></div>
            <span>{job.location ?? 'Location unspecified'}</span></li>)}
        </ul> : <p className="state-desc">No strong matches among the loaded postings. Check your sources and match filters in Find Jobs.</p>}
      </section>}

      <div className="section-card">
        <div className="section-header">
          <h2 className="section-title">Recent Activity Timeline</h2>
          <button
            type="button"
            className="btn-secondary"
            id="dash-refresh-activity"
            title="Refresh activity, AI budget and system status"
            onClick={refresh}
            disabled={loading || budgetLoading || system === undefined}
          >
            {loading || budgetLoading ? 'Refreshing...' : 'Refresh'}
          </button>
        </div>
        <div id="overview-activity-feed" className="activity-feed">
          {activityUnavailable ? (
            <div className="state-desc" role="status">Recent activity is unavailable.</div>
          ) : loading ? (
            <div className="state-desc" role="status">Loading recent activity…</div>
          ) : activities.length === 0 ? (
            <div className="state-desc">No recent activity events recorded yet.</div>
          ) : (
            <ul className="ledger-activity-list">
              {activities.map((event) => <ActivityItem key={`${event.type}:${event.id}`} event={event} />)}
            </ul>
          )}
        </div>
        <div className="overview-actions">
          <button type="button" className="btn-secondary" id="qa-view-pipeline" onClick={() => onNavigate('pipeline')}>Open pipeline</button>
          <button type="button" className="btn-secondary" id="qa-backup-data" onClick={() => onNavigate('portability')}>Export workspace</button>
        </div>
      </div>
    </main>
  );
};
