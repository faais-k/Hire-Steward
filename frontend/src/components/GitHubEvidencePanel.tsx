import { useEffect, useState } from 'react';
import { ApiError, api } from '../api/client';
import type { GitHubEvidenceSource, ParsedDocumentResult } from '../types';

export function GitHubSourceLink({ source, label }: { source: GitHubEvidenceSource; label: string }) {
  return source.source_url.startsWith('https://github.com/') ? (
    <a className="evidence-original-link" href={source.source_url} target="_blank" rel="noreferrer">{label}</a>
  ) : null;
}

export function GitHubEvidencePanel({ disabled, onBusyChange, onImported }: {
  disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onImported: (document: ParsedDocumentResult) => Promise<void>;
}) {
  const [repositories, setRepositories] = useState<string[]>([]);
  const [repository, setRepository] = useState('');
  const [files, setFiles] = useState<Record<string, string[]>>({});
  const [path, setPath] = useState('');
  const [preview, setPreview] = useState<ParsedDocumentResult>();
  const [approved, setApproved] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const source = preview?.metadata?.github_source;

  useEffect(() => {
    let disposed = false;
    api.getGitHubEvidenceRepositories().then(({ repositories: items, files: allowedFiles }) => {
      if (disposed) return;
      setRepositories(items);
      setFiles(allowedFiles ?? {});
      setRepository(items[0] ?? '');
    }).catch(() => {});
    return () => { disposed = true; };
  }, []);

  async function run(action: 'preview' | 'import') {
    if (disabled || busy || !repository) return;
    const reviewed = preview;
    setError('');
    setBusy(true);
    onBusyChange(true);
    try {
      if (action === 'preview') {
        setPreview(undefined);
        setApproved(false);
        const result = path ? await api.previewGitHubEvidence(repository, path) : await api.previewGitHubEvidence(repository);
        if (result.metadata?.github_source?.repository !== repository || result.document_version_id !== null
            || (path && result.metadata.github_source.path !== path)) {
          throw new Error('Invalid GitHub preview');
        }
        setPreview(result);
      } else if (reviewed && source && approved) {
        const saved = path ? await api.importGitHubEvidence(repository, source.commit_sha, reviewed.original_sha256, path)
          : await api.importGitHubEvidence(repository, source.commit_sha, reviewed.original_sha256);
        const savedSource = saved.metadata?.github_source;
        if (!saved.document_id || !saved.document_version_id || saved.original_sha256 !== reviewed.original_sha256 ||
            savedSource?.repository !== source.repository || savedSource.commit_sha !== source.commit_sha || savedSource.path !== source.path) {
          throw new Error('Invalid saved GitHub source');
        }
        setPreview(undefined);
        setApproved(false);
        await onImported(saved);
      }
    } catch (err) {
      if (err instanceof ApiError && err.message === 'GITHUB_PREVIEW_CHANGED') {
        setPreview(undefined);
        setApproved(false);
        setError(path ? 'The file changed. Preview it again before importing.' : 'The README changed. Preview it again before importing.');
      } else if (err instanceof ApiError && err.message === 'EVIDENCE_ALREADY_IMPORTED') {
        setError('These bytes already exist under another saved source. Review that source in the library.');
      } else {
        setError(action === 'preview' ? 'Could not preview this public file.' : 'Could not import the reviewed file.');
      }
    } finally {
      setBusy(false);
      onBusyChange(false);
    }
  }

  if (!repositories.length) return null;
  return <section className="evidence-import-review evidence-github-panel" aria-labelledby="github-evidence-heading">
    <h3 id="github-evidence-heading">Public GitHub evidence</h3>
    <div className="evidence-import-actions">
      <label className="evidence-import-classification">Repository
        <select className="form-input" disabled={disabled || busy} value={repository} onChange={(event) => {
          setRepository(event.target.value);
          setPath('');
          setApproved(false);
          setPreview(undefined);
          setError('');
        }}>
          {repositories.map((item) => <option key={item} value={item}>{item}</option>)}
        </select>
      </label>
      {files[repository]?.length > 0 && <label className="evidence-import-classification">File
        <select className="form-input" disabled={disabled || busy} value={path} onChange={event => {
          setPath(event.target.value);
          setApproved(false);
          setPreview(undefined);
          setError('');
        }}>
          <option value="">Default README</option>
          {files[repository].map(item => <option key={item}>{item}</option>)}
        </select>
      </label>}
      <button type="button" className="btn-secondary" disabled={disabled || busy} onClick={() => run('preview')}>{path ? 'Preview file' : 'Preview README'}</button>
    </div>
    {busy && <p role="status">Checking GitHub evidence…</p>}
    {error && <p role="alert">{error}</p>}
    {preview && source && <>
      <GitHubSourceLink source={source} label={path ? 'View file at reviewed commit' : 'View README at reviewed commit'} />
      <p className="state-desc">{source.path} · <code>{source.commit_sha}</code></p>
      <label className="evidence-import-classification">{path ? 'File text' : 'README text'}
        <textarea className="form-input" rows={6} value={preview.raw_text} readOnly />
      </label>
      <label className="evidence-review-option">
        <input type="checkbox" checked={approved} disabled={disabled || busy} onChange={(event) => setApproved(event.target.checked)} />
        <span>{path ? 'I reviewed this file and have permission to use it as evidence.' : 'I reviewed this README and have permission to use this public README as evidence.'}</span>
      </label>
      <div className="evidence-import-actions">
        <button type="button" className="btn-primary" disabled={!approved || disabled || busy} onClick={() => run('import')}>{path ? 'Import file' : 'Import README'}</button>
      </div>
    </>}
  </section>;
}
