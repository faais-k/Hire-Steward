import { useRef, useState } from 'react';
import type { ChangeEvent } from 'react';
import { api, ApiError } from '../api/client';
import type { EvidenceSourceClassification, ParsedDocumentResult } from '../types';

const MAX_FILES = 12;
const MAX_FOLDER_ENTRIES = 5_000;
const MIB = 1024 * 1024;
const EXTENSIONS = '.pdf,.docx,.txt,.md,.csv,.xlsx,.tex';

type Classification = EvidenceSourceClassification | 'RESTRICTED' | '';
type Phase = 'selecting' | 'checking' | 'checked' | 'importing' | 'done';

function importFailureMessage(error: unknown): string {
  if (error instanceof ApiError) {
    if (error.message === 'EMPTY_DOCUMENT' || error.message === 'EMPTY_DOCUMENT_BODY') {
      return 'This file has no readable content. Choose a document with text or cell data.';
    }
    if (error.message.endsWith('(OCR_REQUIRED)')) {
      return 'This PDF has no text layer. Run OCR on the PDF, then select the exported file.';
    }
    if (error.message === 'EVIDENCE_ALREADY_IMPORTED') {
      return 'Already in the Evidence Library. Check the selection again to review the saved source.';
    }
  }
  return 'Could not save this file. Select it again to retry.';
}
export type EvidenceVersionReference = { documentId: string; versionId: string; originalSha256: string };
type Row = {
  id: number;
  name: string;
  size: number;
  file?: File;
  classification: Classification;
  blocked?: string;
  digest?: string;
  bytes?: Uint8Array;
  status?: string;
  source?: EvidenceVersionReference;
};

export const evidenceSourceLabels = { PERSONAL: 'Personal', PUBLIC: 'Public' } satisfies Record<EvidenceSourceClassification, string>;

function classificationForUpload(value: Classification): value is EvidenceSourceClassification {
  return value === 'PERSONAL' || value === 'PUBLIC';
}

function fileRestriction(file: File): string | undefined {
  const filename = file.name.normalize('NFKC').toLowerCase();
  if (filename.replace(/[^a-z0-9]/g, '').includes('swarmlens') ||
      /(?:^|[^a-z])(?:confidential|proprietary|credential[s]?|password[s]?)(?:[^a-z]|$)/.test(filename)) {
    return 'Restricted filename. File excluded.';
  }
  if (!EXTENSIONS.split(',').includes(filename.slice(filename.lastIndexOf('.'))) || !filename.includes('.')) {
    return 'Unsupported file type.';
  }
  if (file.size === 0 || file.size > 10 * MIB) return 'Choose a nonempty file of 10 MiB or less.';
}

function allowedProjectFile(file: File): boolean {
  const path = file.webkitRelativePath.normalize('NFKC');
  const parts = path.split('/');
  return parts.length > 1 && parts.length <= 9 && !fileRestriction(file) && parts.every(part => (
    part.length > 0 && !part.startsWith('.') && !part.includes('\\') && !part.includes(':')
    && !/(?:swarm[\W_]*lens|work[\W_]*reports|company|confidential|credential|password|secret|proprietary)/i.test(part)
    && !/^(?:node_modules|venv|vendor|dist|build|coverage|cache|__pycache__|generated|backups?|test-results)$/i.test(part)
  ));
}

async function savedDigests() {
  const saved = new Map<string, EvidenceVersionReference | undefined>();
  for (const document of await api.getEvidenceDocuments()) {
    if (document.state !== 'ACTIVE') continue;
    for (const version of await api.getEvidenceDocumentVersions(document.document_id)) {
      if (!/^[a-f0-9]{64}$/.test(version.blob_hash)) throw new Error('Missing saved digest');
      const source = version.extraction_status === 'EXTRACTED'
        ? { documentId: version.document_id, versionId: version.document_version_id, originalSha256: version.blob_hash }
        : undefined;
      if (!saved.get(version.blob_hash)) saved.set(version.blob_hash, source);
    }
  }
  return saved;
}

export function EvidenceImportPanel({ disabled, onBusyChange, onImported, onReview }: {
  disabled: boolean;
  onBusyChange: (busy: boolean) => void;
  onImported: (first: ParsedDocumentResult) => Promise<void>;
  onReview: (source: EvidenceVersionReference) => void;
}) {
  const [rows, setRows] = useState<Row[]>([]);
  const [projectFiles, setProjectFiles] = useState<File[]>([]);
  const [projectSelection, setProjectSelection] = useState<string[]>([]);
  const [phase, setPhase] = useState<Phase>('selecting');
  const [error, setError] = useState('');
  const operation = useRef(false);
  const busy = phase === 'checking' || phase === 'importing';
  const hasEligible = rows.some((row) => !row.blocked && classificationForUpload(row.classification));
  const unclassified = rows.some((row) => !row.blocked && !row.classification);
  const readyCount = rows.filter((row) => row.bytes).length;

  function startSelection(selected: File[]) {
    if (operation.current || !selected.length) return;
    setError('');
    setPhase('selecting');
    if (selected.length > MAX_FILES) {
      setRows([]);
      setError(`Select up to ${MAX_FILES} files at a time.`);
      return;
    }
    setRows(selected.map((file, id) => {
      const blocked = fileRestriction(file);
      return { id, name: file.name, size: file.size, file: blocked ? undefined : file, classification: '', blocked };
    }));
  }

  function selectFiles(event: ChangeEvent<HTMLInputElement>) {
    const selected = Array.from(event.currentTarget.files ?? []);
    event.currentTarget.value = '';
    setProjectFiles([]);
    setProjectSelection([]);
    startSelection(selected);
  }

  function selectProject(event: ChangeEvent<HTMLInputElement>) {
    const chosen = event.currentTarget.files;
    const files = chosen && chosen.length <= MAX_FOLDER_ENTRIES ? Array.from(chosen).filter(allowedProjectFile) : [];
    event.currentTarget.value = '';
    setProjectFiles(files.slice(0, 300));
    setProjectSelection([]);
    setError(!files.length ? 'Choose a smaller personal project with supported, permitted files.'
      : files.length > 300 ? 'Showing the first 300 eligible files. Choose a smaller subfolder to find other files.' : '');
  }

  async function checkFiles() {
    if (operation.current || phase !== 'selecting' || unclassified || !hasEligible) return;
    const importBytes = rows.filter((row) => classificationForUpload(row.classification)).reduce((sum, row) => sum + row.size, 0);
    if (importBytes > 32 * MIB) {
      setError('Choose up to 32 MiB of files to import in one batch.');
      return;
    }
    operation.current = true;
    onBusyChange(true);
    setError('');
    setPhase('checking');
    try {
      if (!globalThis.crypto?.subtle) throw new Error('Digest API unavailable');
      const saved = await savedDigests();
      const selected = new Set<string>();
      const reviewed: Row[] = [];
      for (const row of rows) {
        if (!row.file || !classificationForUpload(row.classification)) {
          reviewed.push(row);
          continue;
        }
        try {
          const buffer = await row.file.arrayBuffer();
          if (buffer.byteLength !== row.size) throw new Error('File size changed');
          const hash = await globalThis.crypto.subtle.digest('SHA-256', buffer);
          const digest = Array.from(new Uint8Array(hash), (byte) => byte.toString(16).padStart(2, '0')).join('');
          if (saved.has(digest)) {
            reviewed.push({ ...row, digest, status: 'Already in the Evidence Library', source: saved.get(digest) });
          } else if (selected.has(digest)) {
            reviewed.push({ ...row, digest, status: 'Same bytes as another selection' });
          } else {
            selected.add(digest);
            reviewed.push({ ...row, digest, bytes: new Uint8Array(buffer), status: 'Ready to import' });
          }
        } catch {
          reviewed.push({ ...row, status: 'Could not check this file. Select it again to retry.' });
        }
      }
      setRows(reviewed);
      setPhase('checked');
    } catch {
      setError('Could not check files against the Evidence Library. Try the check again.');
      setPhase('selecting');
    } finally {
      operation.current = false;
      onBusyChange(false);
    }
  }

  async function importFiles() {
    if (operation.current || phase !== 'checked' || !readyCount) return;
    operation.current = true;
    onBusyChange(true);
    setPhase('importing');
    const finished: Row[] = [];
    let first: ParsedDocumentResult | undefined;
    try {
      for (const row of rows) {
        const result: Row = { ...row, file: undefined, bytes: undefined };
        if (row.bytes && classificationForUpload(row.classification)) {
          try {
            const saved = await api.parseDocument(row.bytes, row.name, row.classification);
            if (!saved.document_id || !saved.document_version_id || saved.original_sha256 !== row.digest) {
              throw new Error('Saved version could not be confirmed');
            }
            result.source = {
              documentId: saved.document_id, versionId: saved.document_version_id, originalSha256: saved.original_sha256,
            };
            result.status = 'Saved';
            first ??= saved;
          } catch (error) {
            result.status = importFailureMessage(error);
          }
        }
        finished.push(result);
      }
      if (first) {
        try {
          await onImported(first);
        } catch {
          setError('Files were saved but the library could not refresh. Review a saved source below.');
        }
      }
    } finally {
      setRows(finished);
      setPhase('done');
      operation.current = false;
      onBusyChange(false);
    }
  }

  return <div className="evidence-intake">
    <label className="btn-primary evidence-file-picker">
      <input type="file" accept={EXTENSIONS} multiple disabled={disabled || busy} onChange={selectFiles} />
      Select evidence files
    </label>
    <label className="btn-secondary evidence-file-picker">
      <input type="file" ref={node => node?.setAttribute('webkitdirectory', '')} multiple disabled={disabled || busy} onChange={selectProject} />
      Preview a personal project folder
    </label>
    {error && <p role="alert" className="evidence-intake-error">{error}</p>}
    {projectFiles.length > 0 && <fieldset className="evidence-review-group" disabled={disabled || busy}>
      <legend>Select up to {MAX_FILES} project files</legend>
      <ul className="evidence-import-rows" style={{ maxHeight: '15rem', overflow: 'auto' }}>
        {projectFiles.map(file => <li key={file.webkitRelativePath}><label className="evidence-review-option">
          <input type="checkbox" checked={projectSelection.includes(file.webkitRelativePath)}
            disabled={projectSelection.length >= MAX_FILES && !projectSelection.includes(file.webkitRelativePath)}
            onChange={event => setProjectSelection(current => event.target.checked
              ? [...current, file.webkitRelativePath] : current.filter(path => path !== file.webkitRelativePath))} />
          <span>{file.webkitRelativePath}</span>
        </label></li>)}
      </ul>
      <button type="button" className="btn-secondary" disabled={!projectSelection.length} onClick={() => {
        startSelection(projectFiles.filter(file => projectSelection.includes(file.webkitRelativePath)));
        setProjectFiles([]);
        setProjectSelection([]);
      }}>Review selected project files</button>
    </fieldset>}
    {rows.length > 0 && <section className="evidence-import-review" aria-labelledby="evidence-import-heading" aria-busy={busy}>
      <h3 id="evidence-import-heading">Review selected files</h3>
      {phase === 'selecting' && <p className="state-desc">Keep company, confidential and uncertain sources out of the library.</p>}
      <ul className="evidence-import-rows">
        {rows.map((row) => <li key={row.id} className="evidence-import-row">
          <div className="evidence-import-file">
            <span>{row.name}</span>
            <small>{new Intl.NumberFormat().format(row.size)} bytes</small>
            {row.digest && <code aria-label="SHA-256">{row.digest}</code>}
          </div>
          {!row.blocked && phase === 'selecting' && <label className="evidence-import-classification">
            <span>Source classification</span>
            <select aria-label={`Source classification for ${row.name}`} value={row.classification} className="form-input"
              disabled={disabled || busy} onChange={(event) => {
                const classification = event.target.value as Classification;
                setRows((current) => current.map((item) => item.id === row.id ? { ...item, classification } : item));
              }}>
              <option value="">Choose classification</option>
              <option value="PERSONAL">Personal, permitted to use</option>
              <option value="PUBLIC">Public, permitted to use</option>
              <option value="RESTRICTED">Restricted or unsure, exclude</option>
            </select>
          </label>}
          <div className="evidence-import-result">
            {phase !== 'selecting' && classificationForUpload(row.classification) && <small>{evidenceSourceLabels[row.classification]}</small>}
            <span>{row.blocked ?? (row.classification === 'RESTRICTED' ? 'Excluded by you' : row.status)}</span>
            {row.source && <button className="btn-secondary" type="button" disabled={disabled || busy}
              aria-label={`Review source ${row.name}`} onClick={() => row.source && onReview(row.source)}>Review source</button>}
          </div>
        </li>)}
      </ul>
      <div className="evidence-import-actions">
        {phase === 'selecting' && <button type="button" className="btn-secondary" disabled={disabled || unclassified || !hasEligible}
          onClick={() => void checkFiles()}>Check selected files</button>}
        {phase === 'checking' && <p role="status">Checking file digests…</p>}
        {phase === 'checked' && readyCount > 0 && <button type="button" className="btn-primary" disabled={disabled}
          onClick={() => void importFiles()}>Import {readyCount} {readyCount === 1 ? 'file' : 'files'}</button>}
        {phase === 'importing' && <p role="status">Saving selected files…</p>}
        {!busy && <button className="btn-secondary" type="button" onClick={() => { setRows([]); setError(''); setPhase('selecting'); }}>
          {phase === 'done' ? 'Clear import results' : 'Clear selection'}
        </button>}
      </div>
    </section>}
  </div>;
}
