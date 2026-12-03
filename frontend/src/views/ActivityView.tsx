import React, { useState, useEffect } from 'react';
import { api } from '../api/client';
import type { ActivityEvent } from '../types';
import { ActivityItem } from '../components/ActivityItem';

export const ActivityView: React.FC = () => {
  const [activities, setActivities] = useState<ActivityEvent[]>([]);
  const [filterType, setFilterType] = useState<string>('');
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState(false);

  const loadActivities = async () => {
    setLoading(true);
    setLoadError(false);
    try {
      const data = await api.getActivity(50);
      setActivities(data);
    } catch {
      setLoadError(true);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadActivities();
  }, []);

  const filtered = filterType ? activities.filter((event) => event.type === filterType) : activities;

  const eventTypes = Array.from(new Set(activities.map((event) => event.type)));

  return (
    <main className="view-container" id="activity-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Recent events</h2>
            <div className="state-desc">
              Review application changes, evidence activity, and completed background tasks.
            </div>
          </div>
          <div style={{ display: 'flex', gap: '8px' }}>
            <select
              className="form-input"
              style={{ width: 'auto', padding: '6px 12px' }}
              value={filterType}
              onChange={(e) => setFilterType(e.target.value)}
              aria-label="Filter activity by event type"
            >
              <option value="">All event types ({activities.length})</option>
              {eventTypes.map((t) => (
                <option key={t} value={t}>
                  {t.toLowerCase().replaceAll('_', ' ')}
                </option>
              ))}
            </select>
            <button type="button" className="btn-secondary" onClick={loadActivities} disabled={loading}>
              {loading ? 'Refreshing...' : 'Refresh'}
            </button>
          </div>
        </div>

        <div>
          {loading ? <p role="status">Loading activity…</p> : loadError ? (
            <p role="alert">Activity is unavailable. Refresh to try again.</p>
          ) : filtered.length === 0 ? (
            <div className="state-box" style={{ margin: '40px 0' }}>
              <div className="state-title">{filterType ? 'No matching events' : 'No activity yet'}</div>
              <div className="state-desc">{filterType ? 'Choose another event type or clear the filter.' : 'Tracked activity will appear here as you work.'}</div>
            </div>
          ) : (
            <ul className="ledger-activity-list">
              {filtered.map((event) => <ActivityItem key={`${event.type}:${event.id}`} event={event} showDetail />)}
            </ul>
          )}
        </div>
      </div>
    </main>
  );
};
