import { useEffect, useRef, useState, type FormEvent } from 'react';
import { api, ApiError, type EvidenceSource } from '../api/client';

const errors: Record<string, string> = {
  EVIDENCE_ROOT_UNAVAILABLE_OR_RESTRICTED: 'Choose an accessible local folder or repository outside restricted paths.',
  EVIDENCE_SOURCE_ALREADY_REGISTERED: 'This source is already registered.',
  GITHUB_REPOSITORY_INVALID: 'Enter a GitHub repository as owner/name.',
  GITHUB_FILE_SELECTION_INVALID: 'Enter one to five exact GitHub paths for supported text or code files.',
  GITHUB_PRIVATE_AUTHORIZATION_REQUIRED: 'Configure repository-scoped GitHub Contents read access before syncing a private repository.',
  GITHUB_VISIBILITY_NOT_AUTHORIZED: 'The repository visibility differs from the authorized source type.',
  GITHUB_RATE_LIMITED: 'GitHub rate limited this source. Wait before trying again.',
  EVIDENCE_SOURCE_REVOKED: 'This source was removed. Register it again to resume reading.',
  EVIDENCE_FORMAT_NOT_ALLOWED: 'Choose supported file extensions for this source type.',
  EVIDENCE_STORAGE_UNAVAILABLE: 'Evidence storage is unavailable. Check System Health.',
  EVIDENCE_SOURCE_UNAVAILABLE: 'The registered folder or repository is unavailable.',
  EVIDENCE_SCAN_INCOMPLETE: 'The scan reached a limit or could not read all files.',
  EVIDENCE_CREDENTIAL_MARKER: 'File skipped because it appears to contain a credential.',
  EVIDENCE_FILE_CHANGED_DURING_READ: 'A file changed during reading. The next scan will check it again.',
};

function actionError(error: unknown) {
  return error instanceof ApiError && errors[error.message] || 'The evidence source action failed. Try again from this workspace.';
}

export function EvidenceSourcesPanel({ active, onEvidenceChanged }: {
  active: boolean;
  onEvidenceChanged: () => void;
}) {
  const [sources, setSources] = useState<EvidenceSource[]>();
  const [root, setRoot] = useState('');
  const [kind, setKind] = useState('FOLDER');
  const github = kind.startsWith('GITHUB_');
  const [extensions, setExtensions] = useState('');
  const [approved, setApproved] = useState(false);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);
  const [removing, setRemoving] = useState<string>();
  const completed = useRef<string>();
  const changed = useRef(onEvidenceChanged);
  changed.current = onEvidenceChanged;

  useEffect(() => {
    if (!active) return;
    const controller = new AbortController();
    async function refresh() {
      try {
        const current = await api.getEvidenceSources(controller.signal);
        if (controller.signal.aborted) return;
        setSources(current);
        const signature = current.map(item => [item.id, item.active, item.history[0]?.finished_at].join('/')).join('|');
        if (completed.current !== undefined && signature !== completed.current) changed.current();
        completed.current = signature;
      } catch {
        if (!controller.signal.aborted) setError('Could not load registered evidence sources.');
      }
    }
    void refresh();
    const timer = window.setInterval(() => { void refresh(); }, 5000);
    return () => {
      controller.abort();
      window.clearInterval(timer);
    };
  }, [active]);

  async function handle(operation: () => Promise<EvidenceSource>) {
    setError('');
    setBusy(true);
    try {
      const item = await operation();
      setSources(current => [...(current ?? []).filter(source => source.id !== item.id), item]);
      changed.current();
      return true;
    } catch (failure) {
      setError(actionError(failure));
      return false;
    } finally {
      setBusy(false);
    }
  }

  async function register(event: FormEvent) {
    event.preventDefault();
    if (!approved || !root.trim()) return;
    const selected = extensions.split(',').map(value => value.trim()).filter(Boolean);
    const fileTypes = github ? [] : selected.map(value => value.toLowerCase());
    if (await handle(() => api.registerEvidenceSource(root.trim(), kind, fileTypes, github ? selected : []))) {
      setRoot('');
      setApproved(false);
    }
  }

  return <section className="evidence-import-review" aria-labelledby="registered-evidence-heading">
    <h3 id="registered-evidence-heading">Synced evidence</h3>
    <form className="candidate-discovery-form" onSubmit={register}>
      <label htmlFor="registered-evidence-kind">Source type</label>
      <select id="registered-evidence-kind" className="form-input" value={kind}
        onChange={event => { setKind(event.target.value); setExtensions(''); setRoot(''); setApproved(false); }}>
        <option value="FOLDER">Evidence folder</option>
        <option value="LOCAL_GIT">Local Git repository</option>
        <option value="GITHUB_PUBLIC">Public GitHub repository</option>
        <option value="GITHUB_PRIVATE">Private GitHub repository</option>
      </select>
      <label htmlFor="registered-evidence-root">{github ? 'GitHub owner/name' : 'Absolute local folder path'}</label>
      <input id="registered-evidence-root" className="form-input" required value={root} maxLength={1024}
        onChange={event => { setRoot(event.target.value); setApproved(false); }} />
      <label htmlFor="registered-evidence-formats">{github ? 'Exact repository file paths' : 'File extensions (optional)'}</label>
      <input id="registered-evidence-formats" className="form-input" value={extensions} required={github}
        placeholder={github ? 'README.md, pyproject.toml' : '.md, .pdf, .tex'}
        onChange={event => { setExtensions(event.target.value); setApproved(false); }} />
      <label><input type="checkbox" checked={approved} onChange={event => setApproved(event.target.checked)} />{' '}
        {github ? 'Allow Hire-Steward to read these repository files and check for revisions. Keep imported evidence on this computer.'
          : 'Allow Hire-Steward to read eligible files under this folder and check for changes on this computer.'}</label>
      <button type="submit" className="btn-primary" disabled={busy || !approved || !root.trim()}>Register source</button>
    </form>
    {error && <p role="alert">{error}</p>}
    {!sources && !error && <p role="status">Loading registered sources…</p>}
    {sources?.length === 0 && <p>No registered sources.</p>}
    {sources?.map(source => <article key={source.id} className="section-card">
      <h4>{source.label}</h4>
      <p>{source.root}</p>
      {!!source.selected_paths.length && <p>{source.selected_paths.join(', ')}</p>}
      <p role="status">{source.active ? (
        source.task_status === 'PENDING' ? 'Queued' : source.task_status === 'RUNNING' ? 'Synchronizing'
          : source.task_status === 'FAILED' ? 'Sync failed' : source.history[0]?.state ?? 'Waiting for first scan'
      ) : 'Removed'} · {source.file_count} files</p>
      {source.active && <div className="evidence-import-actions">
        <button type="button" className="btn-secondary" disabled={busy}
          onClick={() => { void handle(() => api.syncEvidenceSource(source.id)); }}>Sync now</button>
        <button type="button" className="btn-secondary" disabled={busy}
          onClick={() => { void handle(() => api.syncEvidenceSource(source.id, true)); }}>Reconcile all files</button>
        {removing === source.id ? <>
          <p>Removing this source retires its documents and returns unsupported facts to review.</p>
          <button type="button" className="btn-secondary" disabled={busy} onClick={async () => {
            if (await handle(() => api.removeEvidenceSource(source.id))) setRemoving(undefined);
          }}>Confirm removal</button>
          <button type="button" className="btn-secondary" onClick={() => setRemoving(undefined)}>Cancel</button>
        </> : <button type="button" className="btn-secondary" onClick={() => setRemoving(source.id)}>Remove source</button>}
      </div>}
      {!!source.file_errors.length && <ul>{source.file_errors.map(item => (
        <li key={item.relative_path}>{item.relative_path} · {errors[item.error_code] ?? item.error_code}</li>
      ))}</ul>}
      {!!source.history.length && <details><summary>Sync history</summary>
        <ul>{source.history.map(run => <li key={run.finished_at}>
          <time dateTime={run.finished_at}>{new Date(run.finished_at).toLocaleString()}</time>{' · '}
          {run.imported} imported, {run.removed} removed, {run.unchanged} unchanged, {run.errors} errors
          {run.error_code && <p>{errors[run.error_code] ?? run.error_code}</p>}
          {run.revision && <p>Observed Git HEAD <code>{run.revision}</code></p>}
        </li>)}</ul>
      </details>}
    </article>)}
  </section>;
}
