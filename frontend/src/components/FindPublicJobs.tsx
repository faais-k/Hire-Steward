import { useEffect, useState, type FormEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { JobPosting, PublicBoard } from '../types';

const reasons: Record<string, string> = {
  POSTING_LINK_UNSUPPORTED: 'This link is outside the supported Greenhouse, Lever and Ashby posting formats. Paste the job description to save it for review.',
  LIVE_DISCOVERY_DISABLED: 'Public discovery is off in this workspace. Paste the job description to keep working.',
  POSTING_BOARD_SETUP_REQUIRED: 'Approve this employer’s public board before importing the posting.',
  SOURCE_BOARD_NOT_ALLOWED: 'This exact board is outside the workspace’s read permission.',
  SOURCE_REVIEW_REQUIRED: 'Review the provider’s public board terms before importing.',
  SOURCE_OPERATION_REVOKED: 'The board’s discovery permission was revoked. Review it in Advanced Tools.',
  SOURCE_POLL_INTERVAL_ACTIVE: 'This board was synced recently. The requested posting is unavailable in its last verified results.',
  POSTING_LINK_NOT_ACTIVE: 'The permitted board no longer lists this posting as active.',
  POSTING_LINK_UNVERIFIED: 'Hire-Steward could not verify a current observation for this posting.',
  BOARD_DISABLED: 'Enable this board before importing jobs from it.',
};

function message(error: unknown) {
  return error instanceof ApiError ? reasons[error.message] ?? 'The public board could not be read. Check its permission and current availability.'
    : 'Could not reach the local workspace. Check that it is running and try again.';
}

export function FindPublicJobs({ onImported, onSynced, onPasteDescription, onSources }: {
  onImported: (posting: JobPosting) => void;
  onSynced: () => Promise<void>;
  onPasteDescription: () => void;
  onSources: () => void;
}) {
  const [catalogue, setCatalogue] = useState<PublicBoard[]>();
  const [catalogueError, setCatalogueError] = useState(false);
  const [boardKey, setBoardKey] = useState('');
  const [approved, setApproved] = useState(false);
  const [link, setLink] = useState('');
  const [busy, setBusy] = useState<'link' | 'catalogue'>();
  const [result, setResult] = useState<{ text: string; error: boolean }>();
  const board = catalogue?.find(item => boardKey === item.source + '/' + item.board);

  useEffect(() => {
    api.getPublicBoardCatalogue().then(setCatalogue).catch(() => setCatalogueError(true));
  }, []);

  async function importLink(event: FormEvent) {
    event.preventDefault();
    setResult(undefined);
    setBusy('link');
    try {
      const posting = await api.importPublicPosting(link.trim());
      onImported(posting);
      setResult({ text: 'Opened the current posting and its match assessment.', error: false });
    } catch (error) {
      setResult({ text: message(error), error: true });
    } finally {
      setBusy(undefined);
    }
  }

  async function searchBoard(event: FormEvent) {
    event.preventDefault();
    if (!board || !approved) return;
    setResult(undefined);
    setBusy('catalogue');
    try {
      const existingSources = await api.getSources();
      const source = existingSources.find(item => item.source_name === board.source);
      if (!source?.live_fetching_enabled) {
        await api.updateSource(board.source, {
          is_enabled: true, capability_status: 'VERIFIED_READ_ONLY',
          terms_reviewed_at: new Date().toISOString(), terms_review_reference: board.terms_url,
        });
      }
      const subscriptions = await api.getSourceSubscriptions(board.source);
      let subscription = subscriptions.find(item => item.employer_handle === board.board);
      if (!subscription) {
        subscription = await api.createSourceSubscription(board.source, board.board, board.employer);
      } else if (!subscription.is_enabled) {
        subscription = await api.updateSourceSubscription(board.source, subscription.id, true);
      }
      if (!subscription.live_board_allowed) {
        setResult({ text: reasons.SOURCE_BOARD_NOT_ALLOWED, error: true });
        return;
      }
      const response = await api.syncSource(board.source, subscription.id);
      await onSynced();
      setResult({
        text: response.jobs_seen ? 'Refreshed ' + response.jobs_seen + ' public postings. Use the filters to narrow your results.'
          : 'The board returned no open postings.', error: false,
      });
    } catch (error) {
      setResult({ text: message(error), error: true });
      await onSynced();
    } finally {
      setBusy(undefined);
    }
  }

  return <section className="section-card candidate-discovery" aria-labelledby="find-jobs-heading">
    <h2 id="find-jobs-heading">Find jobs</h2>
    <form onSubmit={importLink} className="candidate-discovery-form">
      <label htmlFor="public-posting-link">Paste job link</label>
      <input id="public-posting-link" className="form-input" type="url" value={link} maxLength={2048}
        placeholder="https://…" required disabled={Boolean(busy)} onChange={event => setLink(event.target.value)} />
      <button type="submit" className="btn-primary" disabled={Boolean(busy) || !link.trim()}>
        {busy === 'link' ? 'Checking public posting…' : 'Import posting'}
      </button>
    </form>
    <div className="candidate-discovery-actions">
      <button type="button" className="btn-secondary" disabled={Boolean(busy)} onClick={onPasteDescription}>Paste job description</button>
      <button type="button" className="btn-secondary" disabled={Boolean(busy)} onClick={onSources}>Manage job sources</button>
    </div>
    {!catalogue && !catalogueError && <p role="status">Loading approved board options…</p>}
    {catalogueError && <p role="status">Could not load board options. You can still paste the job description.</p>}
    {catalogue?.length === 0 && <p className="state-desc">No featured boards are available in this workspace. You can still paste the description or configure a permitted source.</p>}
    {!!catalogue?.length && <form onSubmit={searchBoard} className="candidate-discovery-form">
      <label htmlFor="public-board">Public employer boards</label>
      <select id="public-board" value={boardKey} className="form-input" disabled={Boolean(busy)}
        onChange={event => { setBoardKey(event.target.value); setApproved(false); setResult(undefined); }}>
        <option value="">Select an employer</option>
        {catalogue.map(item => <option key={item.source + '/' + item.board} value={item.source + '/' + item.board}>{item.employer}</option>)}
      </select>
      {board && <>
        <p><a href={board.careers_url} target="_blank" rel="noopener noreferrer">Employer careers</a>{' · '}
          <a href={board.terms_url} target="_blank" rel="noopener noreferrer">Public API and access</a></p>
        <label><input type="checkbox" checked={approved} disabled={Boolean(busy)} onChange={event => setApproved(event.target.checked)} />
          {' '}I reviewed this board and allow Hire-Steward to refresh its public postings on the source schedule.</label>
        <button className="btn-primary" type="submit" disabled={!approved || Boolean(busy)}>
          {busy === 'catalogue' ? 'Fetching public jobs…' : 'Enable and find jobs'}
        </button>
      </>}
    </form>}
    {result && <p role={result.error ? 'alert' : 'status'}>{result.text}</p>}
  </section>;
}
