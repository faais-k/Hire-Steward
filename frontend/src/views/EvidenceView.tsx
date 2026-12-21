import React, { useState, useEffect } from 'react';
import { api } from '../api/client';
import type { CandidateFact, EvidenceDocument, EvidenceDocumentVersion, FactProvenance, ParsedDocumentResult } from '../types';
import { DocumentFactForm } from '../components/DocumentFactForm';
import { BulkEvidenceReview } from '../components/BulkEvidenceReview';
import { GitHubEvidencePanel, GitHubSourceLink } from '../components/GitHubEvidencePanel';
import { EvidenceImportPanel, evidenceSourceLabels } from '../components/EvidenceImportPanel';
import { EvidenceSourcesPanel } from '../components/EvidenceSourcesPanel';
import type { EvidenceVersionReference } from '../components/EvidenceImportPanel';
import './EvidenceView.css';

interface EvidenceViewProps {
  onFactsUpdated: (count: number, verifiedCount: number) => void;
  active?: boolean;
}

function factText(fact: CandidateFact): string {
  const value = fact.value.text ?? fact.value.name ?? fact.value.title ?? fact.value.role ?? fact.value.degree;
  return typeof value === 'string' && value.trim() ? value : JSON.stringify(fact.value);
}

export const EvidenceView: React.FC<EvidenceViewProps> = ({ onFactsUpdated, active = false }) => {
  const [facts, setFacts] = useState<CandidateFact[]>([]);
  const [factQuery, setFactQuery] = useState('');
  const [factState, setFactState] = useState('');
  const [documents, setDocuments] = useState<EvidenceDocument[]>([]);
  const [documentsLoading, setDocumentsLoading] = useState(true);
  const [knowledgeBusy, setKnowledgeBusy] = useState(false);
  const [knowledgeResult, setKnowledgeResult] = useState<{ message: string; failed: boolean }>();
  const [documentsError, setDocumentsError] = useState('');
  const [versions, setVersions] = useState<EvidenceDocumentVersion[]>([]);
  const [selectedVersion, setSelectedVersion] = useState('');
  const [preview, setPreview] = useState<ParsedDocumentResult | null>(null);
  const [previewBusy, setPreviewBusy] = useState(false);
  const [previewError, setPreviewError] = useState('');
  const [uploadStatus, setUploadStatus] = useState('');
  const [isUploading, setIsUploading] = useState(false);
  const [githubBusy, setGitHubBusy] = useState(false);
  const [listError, setListError] = useState('');
  const [loading, setLoading] = useState(true);
  const [actionError, setActionError] = useState('');
  const [sources, setSources] = useState<Record<string, FactProvenance[]>>({});
  const [busy, setBusy] = useState<string | null>(null);
  const activeVersion = versions.find((item) => item.document_version_id === selectedVersion);
  const original = activeVersion ?? preview;
  const visibleFacts = facts.filter(fact => (!factState || fact.verification_state === factState)
    && (!factQuery.trim() || JSON.stringify(fact.value).toLowerCase().includes(factQuery.trim().toLowerCase())));

  const downloadKnowledge = async () => {
    setKnowledgeBusy(true);
    setKnowledgeResult(undefined);
    try {
      const snapshot = await api.getCandidateKnowledge();
      const data = new Blob([JSON.stringify(snapshot, null, 2)], { type: 'application/json' });
      const url = URL.createObjectURL(data);
      const link = document.createElement('a');
      link.href = url;
      link.download = `candidate-knowledge-${snapshot.version_sha256.slice(0, 12)}.json`;
      link.click();
      URL.revokeObjectURL(url);
      setKnowledgeResult({
        message: `Exported ${snapshot.verified_facts.length} verified facts. ${snapshot.facts_to_review.length} items need review.`,
        failed: false,
      });
    } catch {
      setKnowledgeResult({ message: 'Could not rebuild the knowledge file. Try again when the workspace is ready.', failed: true });
    } finally {
      setKnowledgeBusy(false);
    }
  };

  const loadFacts = async () => {
    setLoading(true);
    try {
      const data = await api.getFacts();
      setFacts(data);
      onFactsUpdated(data.length, data.filter((fact) => fact.verification_state === 'USER_VERIFIED').length);
      setListError('');
    } catch {
      setListError('Could not load the current facts. Refresh to try again.');
    } finally {
      setLoading(false);
    }
  };

  const loadDocuments = async () => {
    setDocumentsLoading(true);
    setDocumentsError('');
    try {
      setDocuments(await api.getEvidenceDocuments());
    } catch {
      setDocumentsError('Could not load saved documents.');
    } finally {
      setDocumentsLoading(false);
    }
  };

  useEffect(() => {
    loadFacts();
    loadDocuments();
  }, []);

  const openVersion = async ({ documentId, versionId, originalSha256 }: EvidenceVersionReference, extractionStatus = 'EXTRACTED') => {
    setSelectedVersion(versionId);
    setPreview(null);
    setPreviewError('');
    setUploadStatus('');
    if (extractionStatus !== 'EXTRACTED') {
      setPreviewError('This version has no extracted text for review. Download the original or upload a supported copy.');
      return;
    }
    setPreviewBusy(true);
    try {
      const saved = await api.getEvidenceDocumentPreview(documentId, versionId);
      if (saved.document_id !== documentId || saved.document_version_id !== versionId || saved.original_sha256 !== originalSha256) {
        setPreviewError('The saved version no longer matches this file. Refresh the Evidence Library before reviewing it.');
        return;
      }
      setPreview(saved);
    } catch {
      setPreviewError('Could not open the saved passage preview. Check the original file and extraction, then try again.');
    } finally {
      setPreviewBusy(false);
    }
  };

  const openSavedVersion = (version: EvidenceDocumentVersion) => openVersion({
    documentId: version.document_id,
    versionId: version.document_version_id,
    originalSha256: version.blob_hash,
  }, version.extraction_status);

  const openDocument = async (documentId: string) => {
    setVersions([]);
    setSelectedVersion('');
    setPreview(null);
    setPreviewError('');
    setUploadStatus('');
    setPreviewBusy(true);
    try {
      const documentVersions = await api.getEvidenceDocumentVersions(documentId);
      setVersions(documentVersions);
      const latest = documentVersions.at(-1);
      if (latest) await openSavedVersion(latest);
      else setPreviewError('This document has no saved versions.');
    } catch {
      setPreviewError('Could not load document versions. Select the document to try again.');
    } finally {
      setPreviewBusy(false);
    }
  };

  const reviewImportedSource = (source: EvidenceVersionReference) => {
    setVersions([]);
    void openVersion(source);
  };

  const showImportedDocument = async (first: ParsedDocumentResult) => {
    setVersions([]);
    setSelectedVersion('');
    setPreviewError('');
    setPreview(first);
    setUploadStatus(`Document saved: ${first.filename}`);
    await loadDocuments();
  };

  const updateFact = async (factId: string, action: 'verify' | 'reject' | 'sources') => {
    setActionError('');
    setBusy(factId);
    try {
      if (action === 'sources') {
        const items = await api.getFactProvenance(factId);
        setSources((current) => ({ ...current, [factId]: items }));
        return;
      }
      if (action === 'verify') await api.verifyFact(factId);
      else await api.rejectFact(factId);
      await loadFacts();
    } catch (err) {
      const message = err instanceof Error ? err.message : 'Could not complete the fact action.';
      setActionError(message.includes('FACT_SOURCE_REQUIRED')
        ? 'Verification requires an active source. Open a saved document and add a fact from its passage.'
        : message);
    } finally {
      setBusy(null);
    }
  };

  return (
    <main className="view-container" id="evidence-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Evidence Library &amp; Document Ingestion</h2>
            <div className="state-desc">
              Upload a PDF, DOCX, LaTeX, Markdown, text, CSV, or XLSX file. Select a saved passage to add a fact for review.
            </div>
          </div>
        </div>

        <section className="evidence-import-review" aria-label="Candidate knowledge">
          <button className="btn-secondary" type="button" disabled={knowledgeBusy} onClick={() => { void downloadKnowledge(); }}>
            {knowledgeBusy ? 'Building knowledge file…' : 'Download current knowledge'}
          </button>
          <p className="state-desc">The JSON file contains verified facts and consented answers. Keep it private.</p>
          {knowledgeResult && <p role={knowledgeResult.failed ? 'alert' : 'status'}>{knowledgeResult.message}</p>}
        </section>
        <EvidenceSourcesPanel active={active} onEvidenceChanged={() => { void loadDocuments(); void loadFacts(); }} />
        <EvidenceImportPanel disabled={previewBusy || githubBusy} onBusyChange={setIsUploading}
          onImported={showImportedDocument} onReview={reviewImportedSource} />
        <GitHubEvidencePanel disabled={previewBusy || isUploading} onBusyChange={setGitHubBusy} onImported={showImportedDocument} />

        <div className="evidence-source-grid">
          <section aria-labelledby="evidence-documents-heading">
            <h3 id="evidence-documents-heading">Saved documents</h3>
            {documentsLoading ? <p role="status">Loading documents…</p> : documentsError ? (
              <div className="evidence-source-error">
                <p role="alert">{documentsError}</p>
                <button type="button" className="btn-secondary" onClick={loadDocuments}>Retry</button>
              </div>
            ) : documents.length ? (
              <ul className="evidence-document-list">
                {documents.map((file) => (
                  <li key={file.document_id}>
                    <span>{file.display_name}{file.state === 'RETIRED' && <small>Retired</small>}</span>
                    {file.state === 'ACTIVE' && <button
                      type="button" className="btn-secondary"
                      aria-label={`Review ${file.display_name}`}
                      disabled={previewBusy || isUploading || githubBusy} onClick={() => openDocument(file.document_id)}
                    >Review</button>}
                  </li>
                ))}
              </ul>
            ) : <p className="state-desc">No saved documents yet.</p>}
          </section>
          <section aria-labelledby="evidence-preview-heading">
            <h3 id="evidence-preview-heading">Review a source passage</h3>
            {versions.length > 1 && <label className="form-group">Saved version
              <select className="form-input" disabled={previewBusy || isUploading || githubBusy} value={selectedVersion} onChange={(event) => {
                const version = versions.find((item) => item.document_version_id === event.target.value);
                if (version) void openSavedVersion(version);
              }}>
                {versions.map((item) => <option key={item.document_version_id} value={item.document_version_id}>Version {item.version_number} · {item.filename}</option>)}
              </select>
            </label>}
            {previewBusy && <p role="status">Loading source passage…</p>}
            {previewError && <p role="alert">{previewError}</p>}
            {uploadStatus && <p role="status">{uploadStatus}</p>}
            {preview ? <>
              {!uploadStatus && <p className="evidence-preview-name">{preview.filename}</p>}
              {preview.metadata?.declared_source_classification && <p className="state-desc">
                Declared source · {evidenceSourceLabels[preview.metadata.declared_source_classification]}
              </p>}
              {preview.metadata?.registered_source && <p className="state-desc">
                {preview.metadata.registered_source.label} · {preview.metadata.registered_source.relative_path}
                {preview.metadata.registered_source.revision && <> · {preview.metadata.registered_source.kind === 'LOCAL_GIT'
                  ? 'Local HEAD at scan' : 'Pinned commit'} <code>{preview.metadata.registered_source.revision}</code></>}
              </p>}
              {!!preview.metadata?.declared_dependencies?.length && <p className="state-desc">
                Declared dependencies · {preview.metadata.declared_dependencies.join(', ')}
              </p>}
              {preview.metadata?.github_source && <GitHubSourceLink source={preview.metadata.github_source}
                label={`${preview.metadata.github_source.repository} · ${preview.metadata.github_source.path}`} />}
              {preview.document_version_id && preview.sections?.length ? (
                <DocumentFactForm key={preview.document_version_id} document={preview} onSaved={loadFacts} />
              ) : <p className="state-desc">This preview has no saved passages available for fact review.</p>}
            </> : !previewBusy && !previewError && (
              <p className="state-desc">Choose a document to see its source text. Uploads stay separate from reviewed facts.</p>
            )}
            {original?.document_id && original.document_version_id && <a className="evidence-original-link"
              href={`/api/v1/profile/documents/${encodeURIComponent(original.document_id)}/versions/${encodeURIComponent(original.document_version_id)}/original`}
            >Download original</a>}
          </section>
        </div>
        <BulkEvidenceReview documents={documents} disabled={previewBusy || isUploading || githubBusy} onSaved={loadFacts} />
      </div>

      <div className="section-card" style={{ marginTop: '20px' }}>
        <div className="section-header">
          <h3 className="section-title">Candidate facts</h3>
          <button type="button" className="btn-secondary" onClick={loadFacts} disabled={loading}>
            Refresh
          </button>
        </div>
        {!loading && !listError && <p className="evidence-fact-counts">
          {facts.filter((fact) => fact.verification_state === 'USER_VERIFIED').length} verified by you · {facts.filter((fact) => fact.verification_state === 'UNREVIEWED').length} awaiting review · {facts.length} total
        </p>}
        {facts.length > 0 && <div className="desk-filters">
          <input className="form-input" aria-label="Search candidate facts" type="search" placeholder="Search candidate facts"
            value={factQuery} onChange={event => setFactQuery(event.target.value)} />
          <select className="form-input" aria-label="Filter candidate facts by status" value={factState}
            onChange={event => setFactState(event.target.value)}>
            <option value="">All review statuses</option>
            <option value="UNREVIEWED">Awaiting review</option>
            <option value="USER_VERIFIED">Verified</option>
            <option value="DOCUMENT_SUPPORTED">Document supported</option>
            <option value="CONFLICTED">Conflicted</option>
            <option value="REJECTED">Rejected</option>
            <option value="SUPERSEDED">Superseded</option>
          </select>
        </div>}

        {actionError && <p role="alert">{actionError}</p>}
        {listError ? <p role="alert">{listError}</p> : loading ? <p role="status">Loading facts…</p> : facts.length === 0 ? (
          <div className="state-box" style={{ margin: '40px 0' }}>
            <div className="state-title">No candidate facts yet</div>
            <div className="state-desc">Review a document and add a source passage to get started.</div>
          </div>
        ) : visibleFacts.length === 0 ? <p className="state-box" role="status">No facts match these filters.</p> : (
          <div className="table-scroll" role="region" aria-label="Candidate facts" tabIndex={0}>
          <table className="data-table evidence-fact-table">
            <thead>
              <tr style={{ borderBottom: '1px solid var(--jp-border)', textAlign: 'left' }}>
                <th style={{ padding: '10px 12px' }}>Type</th>
                <th style={{ padding: '10px 12px' }}>Extracted Fact Content</th>
                <th style={{ padding: '10px 12px' }}>Status</th>
                <th style={{ padding: '10px 12px' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {visibleFacts.map((f) => (
                <tr key={f.fact_id} style={{ borderBottom: '1px solid var(--jp-border)' }}>
                  <td style={{ padding: '10px 12px', fontWeight: 600, fontSize: '13px' }}>
                    {f.fact_type}
                  </td>
                  <td style={{ padding: '10px 12px', fontSize: '13px' }}>
                    <div className="evidence-fact-value">{factText(f)}</div>
                    {typeof f.value.description === 'string' && <p className="state-desc">{f.value.description}</p>}
                    <button type="button" className="btn-secondary" disabled={busy !== null} onClick={() => updateFact(f.fact_id, 'sources')}>View sources</button>
                    {sources[f.fact_id]?.map((source) => <div key={source.provenance_id}>
                      <p>Document version {source.document_version_id}, bytes {source.byte_start}–{source.byte_end}</p>
                      {source.cells?.length ? <p>{source.cells.map((cell) =>
                        cell.sheet_name ? `${cell.sheet_name}!${cell.cell_reference}` : cell.cell_reference
                      ).join(', ')}</p> : null}
                      {source.snippet && <blockquote style={{ whiteSpace: 'pre-wrap', overflowWrap: 'anywhere' }}>
                        {source.snippet}
                      </blockquote>}
                    </div>)}
                    {sources[f.fact_id]?.length === 0 && <p>No linked document sources.</p>}
                  </td>
                  <td style={{ padding: '10px 12px' }}>
                    <span className={`badge ${f.verification_state === 'USER_VERIFIED' ? 'badge-success' : f.verification_state === 'REJECTED' ? 'badge-danger' : 'badge-warning'}`}>
                      {f.verification_state}
                    </span>
                  </td>
                  <td style={{ padding: '10px 12px' }}>
                    <div style={{ display: 'flex', gap: '6px' }}>
                      {f.verification_state !== 'USER_VERIFIED' && (
                        <button
                          type="button"
                          className="btn-secondary"
                          style={{ fontSize: '11px', padding: '3px 8px' }}
                          disabled={busy !== null}
                          onClick={() => updateFact(f.fact_id, 'verify')}
                        >
                          Verify
                        </button>
                      )}
                      {f.verification_state !== 'REJECTED' && (
                        <button
                          type="button"
                          className="btn-secondary"
                          style={{ fontSize: '11px', padding: '3px 8px', color: 'var(--jp-danger)' }}
                          disabled={busy !== null}
                          onClick={() => updateFact(f.fact_id, 'reject')}
                        >
                          Reject
                        </button>
                      )}
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
          </div>
        )}
      </div>
    </main>
  );
};
