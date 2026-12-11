import React, { useEffect, useRef, useState } from 'react';
import { api } from '../api/client';
import { SourceCapabilityList } from '../components/SourceCapabilityList';
import type { SourceAction, SourceConnectorConfig, SourceSubscription } from '../types';

const actionLabels: Record<SourceAction, string> = {
  PUBLIC_READ: 'Public posting discovery',
  PUBLIC_FORM_PREVIEW: 'Application question preview',
  AUTHORIZED_API_SUBMIT: 'Assisted submission with an employer credential and packet approval',
  MANUAL_ONLY: 'Manual application handoff',
  UNSUPPORTED: 'No external actions',
};

const PUBLIC_SOURCES = new Set(['greenhouse', 'lever', 'ashby']);
const SOURCE_ERRORS: Record<string, string> = {
  CIRCUIT_BREAKER_TRIPPED: 'This board is paused after discovery failures.',
  LIVE_DISCOVERY_DISABLED: 'Live discovery is disabled in the workspace configuration.',
  MANUAL_ACTION_REQUIRED: 'The provider blocked automated access. The source has been paused.',
  RATE_LIMIT_EXCEEDED: 'Discovery is rate-limited. Try again later.',
  SOURCE_POLL_INTERVAL_ACTIVE: 'This board was recently synced. Wait for the configured polling interval.',
  SOURCE_BOARD_NOT_ALLOWED: 'This employer board is outside the operator’s live discovery allowlist.',
  SOURCE_SYNC_IN_PROGRESS: 'Another sync for this source is already running.',
  SOURCE_OPERATION_REVOKED: 'Permission was revoked for this operation.',
  SOURCE_OPERATION_EXPIRED: 'This operation’s permission has expired.',
  SOURCE_OPERATION_NOT_ALLOWED: 'The recorded permission does not match this operation.',
  SOURCE_TERMS_REVIEW_STALE: 'Review the source terms before syncing again.',
  SUBSCRIPTION_ALREADY_EXISTS: 'This employer board is already configured.',
};

function sourceError(error: unknown, fallback: string): string {
  return error instanceof Error ? SOURCE_ERRORS[error.message] ?? error.message : fallback;
}

export const SourcesView: React.FC<{ onDiscoveryChanged?: () => Promise<void> }> = ({ onDiscoveryChanged }) => {
  const [sources, setSources] = useState<SourceConnectorConfig[]>([]);
  const [selectedSource, setSelectedSource] = useState<string | null>(null);
  const [boards, setBoards] = useState<SourceSubscription[]>([]);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [feedback, setFeedback] = useState<{ text: string; error: boolean } | null>(null);
  const [employerHandle, setEmployerHandle] = useState('');
  const [employerName, setEmployerName] = useState('');
  const [rateLimit, setRateLimit] = useState(10);
  const [termsReference, setTermsReference] = useState('');
  const [recordReview, setRecordReview] = useState(false);
  const [sourceEnabled, setSourceEnabled] = useState(false);
  const configurationHeading = useRef<HTMLHeadingElement>(null);
  const connector = sources.find((source) => source.source_name === selectedSource);

  const loadSources = async () => {
    setLoading(true);
    try {
      setSources(await api.getSources());
    } catch (error) {
      setFeedback({ text: sourceError(error, 'Could not load the source registry.'), error: true });
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { void loadSources(); }, []);
  useEffect(() => { configurationHeading.current?.focus(); }, [selectedSource]);

  const runAction = async (action: () => Promise<void>, fallback: string) => {
    setBusy(true);
    setFeedback(null);
    try {
      await action();
    } catch (error) {
      setFeedback({ text: sourceError(error, fallback), error: true });
    } finally {
      setBusy(false);
    }
  };

  const configure = (source: SourceConnectorConfig) => {
    setSelectedSource(source.source_name);
    setRateLimit(source.rate_limit_requests_per_minute);
    setTermsReference(source.terms_review_reference ?? '');
    setRecordReview(false);
    setSourceEnabled(source.is_enabled);
    setEmployerHandle('');
    setEmployerName('');
    setBoards([]);
    void runAction(async () => {
      setBoards(await api.getSourceSubscriptions(source.source_name));
    }, 'Could not load employer boards.');
  };

  const saveSource = (event: React.FormEvent) => {
    event.preventDefault();
    if (!connector) return;
    void runAction(async () => {
      const updated = await api.updateSource(connector.source_name, {
        is_enabled: sourceEnabled,
        rate_limit_requests_per_minute: rateLimit,
        ...(recordReview ? {
          capability_status: 'VERIFIED_READ_ONLY',
          terms_review_reference: termsReference.trim(),
          terms_reviewed_at: new Date().toISOString(),
        } : {}),
      });
      setSources((existing) => existing.map((source) => source.source_name === updated.source_name ? updated : source));
      setBoards(await api.getSourceSubscriptions(connector.source_name));
      setRecordReview(false);
      setFeedback({ text: 'Source settings saved.', error: false });
    }, 'Could not save source settings.');
  };

  const addBoard = (event: React.FormEvent) => {
    event.preventDefault();
    if (!connector) return;
    void runAction(async () => {
      const board = await api.createSourceSubscription(
        connector.source_name, employerHandle.trim(), employerName.trim() || undefined,
      );
      setBoards((existing) => [...existing, board].sort((a, b) => a.employer_handle.localeCompare(b.employer_handle)));
      setEmployerHandle('');
      setEmployerName('');
      setFeedback({ text: 'Employer board added.', error: false });
    }, 'Could not add the employer board.');
  };

  const toggleBoard = (board: SourceSubscription) => {
    void runAction(async () => {
      const updated = await api.updateSourceSubscription(board.source_name, board.id, !board.is_enabled);
      setBoards((existing) => existing.map((item) => item.id === updated.id ? updated : item));
    }, 'Could not update the employer board.');
  };

  const syncBoard = (board: SourceSubscription) => {
    void runAction(async () => {
      try {
        const result = await api.syncSource(board.source_name, board.id);
        const details = result.jobs_seen ? ` ${result.jobs_ingested} new, ${result.jobs_updated} updated.` : '';
        setFeedback({ text: result.message + details, error: false });
        await onDiscoveryChanged?.();
      } finally {
        await Promise.all([
          loadSources(),
          api.getSourceSubscriptions(board.source_name).then(setBoards).catch(() => undefined),
        ]);
      }
    }, 'Could not sync the employer board.');
  };

  return (
    <main className="view-container" id="sources-view">
      <section className="section-card">
        <div className="section-header">
          <h1 className="section-title">Source Registry</h1>
          <button type="button" className="btn-secondary" onClick={loadSources} disabled={loading || busy}>
            {loading ? 'Loading sources…' : 'Refresh status'}
          </button>
        </div>
        {feedback && <div className="alert" role={feedback.error ? 'alert' : 'status'}>{feedback.text}</div>}
        {!loading && !feedback && sources.length === 0 && <p>No sources are available.</p>}
        {sources.map((source) => (
          <div className="section-card" key={source.source_name}>
            <h2>{source.display_name}</h2>
            <p>{source.notes}</p>
            {source.capabilities?.length ? <SourceCapabilityList items={source.capabilities} /> : !!source.supported_actions?.length && (
              <ul aria-label="Supported actions">
                {source.supported_actions.map(action => <li key={action}>{actionLabels[action]}</li>)}
              </ul>
            )}
            {PUBLIC_SOURCES.has(source.source_name) && (
              <>
                <p>{source.capability_status.replaceAll('_', ' ')} · {source.live_fetching_enabled ? 'Live sync available' : 'Live sync unavailable'}</p>
                <button
                  type="button"
                  id={`configure-source-${source.source_name}-btn`}
                  className="btn-secondary"
                  onClick={() => configure(source)}
                  disabled={loading || busy}
                >
                  Configure
                </button>
              </>
            )}
          </div>
        ))}
      </section>

      {connector && (
        <section className="section-card" aria-label={`Configure ${connector.display_name}`}>
          <h2 ref={configurationHeading} tabIndex={-1}>Configure {connector.display_name}</h2>
          <form onSubmit={saveSource}>
            <fieldset disabled={busy}>
              <legend>Source settings</legend>
              <label>Requests per minute
                <input type="number" min={1} max={120} required value={rateLimit} onChange={(event) => setRateLimit(Number(event.target.value))} />
              </label>
              <label>
                <input type="checkbox" checked={sourceEnabled} onChange={(event) => setSourceEnabled(event.target.checked)} />
                Enable this source
              </label>
              <label>
                <input type="checkbox" checked={recordReview} onChange={(event) => setRecordReview(event.target.checked)} />
                I reviewed the terms and confirmed public, read-only polling is permitted.
              </label>
              {recordReview && (
                <label>Terms review reference
                  <input required maxLength={256} value={termsReference} onChange={(event) => setTermsReference(event.target.value)} />
                </label>
              )}
              <button type="submit" className="btn-primary">Save source settings</button>
            </fieldset>
          </form>
          <p>
            {connector.terms_reviewed_at
              ? `Last terms review: ${new Date(connector.terms_reviewed_at).toLocaleDateString()} · ${connector.terms_review_reference}`
              : 'Terms review has not been recorded.'}
          </p>

          <h3>Employer boards</h3>
          <form onSubmit={addBoard}>
            <fieldset disabled={busy}>
              <legend>Add a public employer board</legend>
              <label>Employer board handle
                <input required pattern="[A-Za-z0-9][A-Za-z0-9_\-]{0,127}" maxLength={128} value={employerHandle} onChange={(event) => setEmployerHandle(event.target.value)} />
              </label>
              <label>Employer name (optional)
                <input maxLength={128} value={employerName} onChange={(event) => setEmployerName(event.target.value)} />
              </label>
              <button type="submit" className="btn-secondary">Add board</button>
            </fieldset>
          </form>
          {boards.length === 0 && !busy && <p>No employer boards configured.</p>}
          {boards.length > 0 && (
            <ul>
              {boards.map((board) => (
                <li key={board.id}>
                  <strong>{board.display_name ?? board.employer_handle}</strong>
                  {board.display_name && <span> ({board.employer_handle})</span>}
                  <p>
                    {board.circuit_breaker_reason ? 'Paused after discovery failure' : board.is_enabled ? 'Enabled' : 'Disabled'}
                    {board.last_successful_run_at && ` · Last synced ${new Date(board.last_successful_run_at).toLocaleString()}`}
                  </p>
                  {connector.live_fetching_enabled && !board.live_board_allowed && <p>Live sync requires operator permission for this board.</p>}
                  {!!board.capabilities?.length && <SourceCapabilityList items={board.capabilities} />}
                  <button type="button" className="btn-secondary" disabled={busy} onClick={() => toggleBoard(board)}>
                    {board.is_enabled ? 'Disable board' : 'Enable board'}
                  </button>
                  <button
                    type="button"
                    className="btn-primary"
                    disabled={busy || !board.is_enabled || !connector.live_fetching_enabled || !board.live_board_allowed || Boolean(board.circuit_breaker_reason)
                      || Boolean(board.capabilities?.some(item => item.operation === 'DISCOVER_LIST' && item.state !== 'AVAILABLE'))}
                    onClick={() => syncBoard(board)}
                  >
                    Sync board
                  </button>
                </li>
              ))}
            </ul>
          )}
        </section>
      )}
    </main>
  );
};
