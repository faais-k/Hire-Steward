import React, { useState, useEffect } from 'react';
import { api } from '../api/client';
import type { CandidateFact, FactProvenance, ParsedDocumentResult } from '../types';
import { DocumentFactForm } from '../components/DocumentFactForm';

interface EvidenceViewProps {
  onFactsUpdated: (count: number) => void;
}

export const EvidenceView: React.FC<EvidenceViewProps> = ({ onFactsUpdated }) => {
  const [facts, setFacts] = useState<CandidateFact[]>([]);
  const [lastUploadedDoc, setLastUploadedDoc] = useState<ParsedDocumentResult | null>(null);
  const [isUploading, setIsUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [listError, setListError] = useState('');
  const [loading, setLoading] = useState(true);
  const [actionError, setActionError] = useState('');
  const [sources, setSources] = useState<Record<string, FactProvenance[]>>({});
  const [busy, setBusy] = useState<string | null>(null);

  const loadFacts = async () => {
    setLoading(true);
    try {
      const data = await api.getFacts();
      setFacts(data);
      onFactsUpdated(data.length);
      setListError('');
    } catch {
      setListError('Could not load the current facts. Refresh to try again.');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadFacts();
  }, []);

  const handleFileUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    e.currentTarget.value = '';
    setLastUploadedDoc(null);
    if (file.size > 10 * 1024 * 1024) {
      setUploadError('Choose a document of 10 MiB or less.');
      return;
    }

    setIsUploading(true);
    setUploadError(null);
    try {
      const buffer = await file.arrayBuffer();
      const bytes = new Uint8Array(buffer);
      const res = await api.parseDocument(bytes, file.name);
      setLastUploadedDoc(res);
      await loadFacts();
    } catch (err: unknown) {
      setUploadError(err instanceof Error ? err.message : 'Upload failed');
    } finally {
      setIsUploading(false);
    }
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
      setActionError(err instanceof Error ? err.message : 'Could not complete the fact action.');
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
              All claims, skills, and qualifications must be grounded in immutable source documents (PDF, DOCX, MD, TXT, CSV, XLSX).
            </div>
          </div>
          <div>
            <label className="btn-primary evidence-upload">
              <input
                type="file"
                accept=".pdf,.docx,.txt,.md,.csv,.xlsx"
                onChange={handleFileUpload}
                disabled={isUploading}
              />
              {isUploading ? 'Parsing Document...' : 'Upload Evidence Document'}
            </label>
          </div>
        </div>

        {uploadError && (
          <div role="alert" className="alert alert-danger" style={{ marginTop: '12px' }}>
            {uploadError}
          </div>
        )}

        {lastUploadedDoc && (
          <div style={{ marginTop: '16px', padding: '12px', background: '#f8fafc', border: '1px solid var(--jp-border)', borderRadius: '6px' }}>
            <div style={{ fontWeight: 600, color: 'var(--jp-success)' }}>
              {lastUploadedDoc.document_version_id ? 'Document saved' : 'Document parsed without persistent storage'}: {lastUploadedDoc.filename}
            </div>
            <div style={{ fontSize: '12px', color: 'var(--jp-text-muted)', marginTop: '4px' }}>
              SHA-256: <code>{lastUploadedDoc.original_sha256}</code> | Version: <code>{lastUploadedDoc.document_version_id}</code>
            </div>
            <DocumentFactForm key={lastUploadedDoc.document_version_id} document={lastUploadedDoc} onSaved={loadFacts} />
          </div>
        )}
      </div>

      <div className="section-card" style={{ marginTop: '20px' }}>
        <div className="section-header">
          <h3 className="section-title">Verified &amp; Pending Candidate Facts ({facts.length})</h3>
          <button type="button" className="btn-secondary" onClick={loadFacts} disabled={loading}>
            Refresh
          </button>
        </div>

        {actionError && <p role="alert">{actionError}</p>}
        {listError ? <p role="alert">{listError}</p> : loading ? <p role="status">Loading facts…</p> : facts.length === 0 ? (
          <div className="state-box" style={{ margin: '40px 0' }}>
            <div className="state-title">No Candidate Facts Recorded</div>
            <div className="state-desc">Upload a document, then choose a source passage to add a fact.</div>
          </div>
        ) : (
          <table className="data-table" style={{ width: '100%', borderCollapse: 'collapse' }}>
            <thead>
              <tr style={{ borderBottom: '1px solid var(--jp-border)', textAlign: 'left' }}>
                <th style={{ padding: '10px 12px' }}>Type</th>
                <th style={{ padding: '10px 12px' }}>Extracted Fact Content</th>
                <th style={{ padding: '10px 12px' }}>Status</th>
                <th style={{ padding: '10px 12px' }}>Actions</th>
              </tr>
            </thead>
            <tbody>
              {facts.map((f) => (
                <tr key={f.fact_id} style={{ borderBottom: '1px solid var(--jp-border)' }}>
                  <td style={{ padding: '10px 12px', fontWeight: 600, fontSize: '13px' }}>
                    {f.fact_type}
                  </td>
                  <td style={{ padding: '10px 12px', fontSize: '13px' }}>
                    <div>{JSON.stringify(f.value)}</div>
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
        )}
      </div>
    </main>
  );
};
