import React, { useState, useEffect } from 'react';
import { api } from '../api/client';
import type { SystemStatus, BackgroundTask } from '../types';

const discoveryLabels = {
  COMPLETED: 'Discovery completed',
  DEFERRED: 'Discovery deferred',
  FAILED: 'Discovery failed',
  PARTIAL: 'Discovery partially completed',
  SKIPPED: 'Discovery skipped',
};

function DiscoveryOutcome({ outcome }: { outcome: BackgroundTask['discovery_outcome'] }) {
  if (!outcome) return <div className="state-desc">Discovery outcome unavailable</div>;

  const counts = [
    [outcome.boards_completed, 'completed'],
    [outcome.boards_failed, 'failed'],
    [outcome.boards_skipped, 'skipped'],
    [outcome.boards_deferred, 'scheduled to continue'],
    [outcome.jobs_ingested, 'jobs discovered'],
    [outcome.jobs_updated, 'jobs updated'],
  ].filter(([count]) => count !== undefined).map(([count, label]) => `${count} ${label}`);

  return (
    <div>
      <span className={outcome.status === 'FAILED' ? 'badge badge-danger' : 'badge badge-info'}>
        {discoveryLabels[outcome.status]}
      </span>
      {counts.length > 0 && <div className="state-desc">{counts.join(', ')}</div>}
    </div>
  );
}

export const SystemView: React.FC = () => {
  const [status, setStatus] = useState<SystemStatus | null>(null);
  const [tasks, setTasks] = useState<BackgroundTask[]>([]);
  const [loading, setLoading] = useState(false);
  const [statusLoadFailed, setStatusLoadFailed] = useState(false);
  const [taskLoadFailed, setTaskLoadFailed] = useState(false);
  const [actionMsg, setActionMsg] = useState<string | null>(null);

  const loadSystemInfo = async () => {
    setLoading(true);
    const [sys, taskList] = await Promise.allSettled([api.getSystemStatus(), api.getTasks()]);
    setStatus(sys.status === 'fulfilled' ? sys.value : null);
    setStatusLoadFailed(sys.status === 'rejected');
    setTasks(taskList.status === 'fulfilled' ? taskList.value : []);
    setTaskLoadFailed(taskList.status === 'rejected');
    setLoading(false);
  };

  useEffect(() => {
    loadSystemInfo();
  }, []);

  const handlePauseWorker = async () => {
    try {
      await api.pauseWorker();
      setActionMsg('Background worker paused.');
      await loadSystemInfo();
    } catch {
      setActionMsg('Failed to pause worker.');
    }
  };

  const handleResumeWorker = async () => {
    try {
      await api.resumeWorker();
      setActionMsg('Background worker resumed.');
      await loadSystemInfo();
    } catch {
      setActionMsg('Failed to resume worker.');
    }
  };

  const handleRetryTask = async (taskId: string) => {
    try {
      await api.retryTask(taskId);
      setActionMsg(`Task ${taskId} scheduled for retry.`);
      await loadSystemInfo();
    } catch {
      setActionMsg(`Failed to retry task ${taskId}.`);
    }
  };

  const handleCancelTask = async (taskId: string) => {
    try {
      await api.cancelTask(taskId);
      setActionMsg(`Task ${taskId} cancelled.`);
      await loadSystemInfo();
    } catch {
      setActionMsg(`Failed to cancel task ${taskId}.`);
    }
  };

  const unavailable = loading ? 'Checking…' : 'Unavailable';
  return (
    <main className="view-container" id="system-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">System Diagnostics &amp; Operational Health</h2>
            <div className="state-desc">
              Loopback enforcement verification, database connection pool telemetry, and background worker status.
            </div>
          </div>
          <button type="button" className="btn-secondary" onClick={loadSystemInfo} disabled={loading}>
            {loading ? 'Checking...' : 'Refresh Diagnostics'}
          </button>
        </div>

        {statusLoadFailed && <p role="alert">Could not load System Diagnostics.</p>}
        {actionMsg && (
          <div className="alert alert-info" role="status" style={{ marginTop: '12px' }}>
            {actionMsg}
          </div>
        )}

        <div className="dashboard-kpi-grid" style={{ marginTop: '16px' }}>
          <div className="kpi-card">
            <span className="kpi-label">System Health</span>
            <span className="kpi-val">
              {status?.status === 'healthy' || status?.status === 'ok' ? 'Healthy' : status?.status || unavailable}
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Database</span>
            <span className="kpi-val" style={{ color: status?.database && (status.database.connected ? 'var(--jp-success)' : 'var(--jp-danger)') }}>
              {status?.database ? (status.database.connected ? 'Connected' : 'Offline') : unavailable}
            </span>
            {status?.database?.version && <span className="kpi-sub">{status.database.version}</span>}
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Evidence Storage</span>
            <span className="kpi-val" style={{ color: status?.storage && (status.storage.writable ? 'var(--jp-success)' : 'var(--jp-warning)') }}>
              {status?.storage ? (status.storage.writable ? 'Writable' : 'Unavailable') : unavailable}
            </span>
            {status?.storage?.writable === false && <span className="kpi-sub">Check the evidence folder.</span>}
            <span className="kpi-sub" style={{ fontSize: '11px', overflow: 'hidden', textOverflow: 'ellipsis' }}>
              {status?.storage?.path?.slice(-25)}
            </span>
          </div>

          <div className="kpi-card">
            <span className="kpi-label">Loopback Enforced</span>
            <span className="kpi-val" style={{ color: typeof status?.loopback_enforced === 'boolean'
              ? (status.loopback_enforced ? 'var(--jp-success)' : 'var(--jp-danger)') : undefined }}>
              {typeof status?.loopback_enforced === 'boolean' ? (status.loopback_enforced ? '127.0.0.1' : 'Unrestricted') : unavailable}
            </span>
          </div>
        </div>
      </div>

      <div className="section-card" style={{ marginTop: '20px' }}>
        <div className="section-header">
          <div>
            <h3 className="section-title">Background Worker &amp; Local Scheduler</h3>
            <div className="state-desc">
              Durable queue with lease fencing, zombie reaping, and atomic claiming.
            </div>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            {status?.worker?.controllable && status.worker.status === 'PAUSED' && (
              <button type="button" className="btn-primary" onClick={handleResumeWorker}>
                Resume Worker
              </button>
            )}
            {status?.worker?.controllable && status.worker.status === 'ACTIVE' && (
              <button type="button" className="btn-secondary" onClick={handlePauseWorker}>
                Pause Worker
              </button>
            )}
          </div>
        </div>

        <div className="system-service-grid">
          <div style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px' }}>
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>Worker Status</div>
            <div style={{ fontWeight: 700, fontSize: '16px', marginTop: '4px' }}>
              <span className={`badge ${status?.worker?.status === 'ACTIVE' ? 'badge-success' : 'badge-warning'}`}>
                {status?.worker?.status || 'UNAVAILABLE'}
              </span>
            </div>
          </div>
          <div style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px' }}>
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>Scheduler Timezone</div>
            <div style={{ fontWeight: 700, fontSize: '16px', marginTop: '4px' }}>
              {status?.scheduler?.timezone || unavailable}
            </div>
          </div>
          <div style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px' }}>
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>Queue Pending</div>
            <div style={{ fontWeight: 700, fontSize: '16px', marginTop: '4px' }}>
              {status?.queue?.counts_available ? `${status.queue.pending} tasks` : unavailable}
            </div>
          </div>
          <div style={{ border: '1px solid var(--jp-border)', padding: '12px', borderRadius: '6px' }}>
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)' }}>Queue Failed</div>
            <div style={{ fontWeight: 700, fontSize: '16px', marginTop: '4px' }}>
              {status?.queue?.counts_available ? `${status.queue.failed} tasks` : unavailable}
            </div>
          </div>
        </div>

        {status?.redis && (
          <p className="state-desc">
            Queue dispatch: {status.worker?.status === 'PAUSED' ? 'Paused'
              : status.database?.connected && status.worker?.status === 'ACTIVE'
                ? (status.redis.connected ? 'Redis connected' : 'Database polling')
                : 'Unavailable'}
            {status.redis.error ? ' (invalid Redis configuration)' : ''}
          </p>
        )}

        {taskLoadFailed && <p role="alert">Could not load background tasks.</p>}
        {tasks.length > 0 && (
          <div style={{ marginTop: '20px' }}>
            <h4 style={{ fontSize: '14px', marginBottom: '8px' }}>Active &amp; Recent Background Tasks</h4>
            <div className="table-scroll" role="region" aria-label="Background task details" tabIndex={0}>
            <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
              <thead>
                <tr style={{ borderBottom: '1px solid var(--jp-border)', textAlign: 'left' }}>
                  <th style={{ padding: '8px 10px' }}>Task ID</th>
                  <th style={{ padding: '8px 10px' }}>Type</th>
                  <th style={{ padding: '8px 10px' }}>Queue Status</th>
                  <th style={{ padding: '8px 10px' }}>Attempts</th>
                  <th style={{ padding: '8px 10px' }}>Actions</th>
                </tr>
              </thead>
              <tbody>
                {tasks.map((t) => (
                  <tr key={t.id} style={{ borderBottom: '1px solid var(--jp-border)' }}>
                    <td style={{ padding: '8px 10px', fontFamily: 'monospace', fontSize: '12px' }}>{t.id.slice(0, 8)}</td>
                    <td style={{ padding: '8px 10px', fontSize: '13px' }}>{t.task_type}</td>
                    <td style={{ padding: '8px 10px' }}>
                      <span className={`badge ${t.status === 'COMPLETED' && t.task_type !== 'DISCOVERY_POLL' ? 'badge-success' : t.status === 'FAILED' ? 'badge-danger' : 'badge-info'}`}>
                        {t.status}
                      </span>
                      {t.task_type === 'DISCOVERY_POLL' && t.status === 'COMPLETED' && (
                        <DiscoveryOutcome outcome={t.discovery_outcome} />
                      )}
                    </td>
                    <td style={{ padding: '8px 10px', fontSize: '12px' }}>{t.attempts_count}/{t.max_attempts}</td>
                    <td style={{ padding: '8px 10px' }}>
                      <div style={{ display: 'flex', gap: '6px' }}>
                        {t.status === 'FAILED' && (
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ fontSize: '11px', padding: '2px 6px' }}
                            onClick={() => handleRetryTask(t.id)}
                          >
                            Retry
                          </button>
                        )}
                        {t.status === 'PENDING' && (
                          <button
                            type="button"
                            className="btn-secondary"
                            style={{ fontSize: '11px', padding: '2px 6px', color: 'var(--jp-danger)' }}
                            onClick={() => handleCancelTask(t.id)}
                          >
                            Cancel
                          </button>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            </div>
          </div>
        )}
      </div>
    </main>
  );
};
