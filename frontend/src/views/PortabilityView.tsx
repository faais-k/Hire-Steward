import React, { useState } from 'react';
import { api, ApiError } from '../api/client';
import type { ImportPreviewResponse } from '../types';

const MAX_BACKUP_BYTES = 50 * 1024 * 1024;
const BACKUP_SIZE_ERROR = 'Choose a JSON backup of 50 MB or less.';

export const PortabilityView: React.FC = () => {
  const [exportedJson, setExportedJson] = useState<string>('');
  const [importJson, setImportJson] = useState<string>('');
  const [previewData, setPreviewData] = useState<ImportPreviewResponse | null>(null);
  const [commitResult, setCommitResult] = useState<string | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [importError, setImportError] = useState<string | null>(null);
  const [isExporting, setIsExporting] = useState(false);
  const [isReadingBackup, setIsReadingBackup] = useState(false);
  const [isPreviewing, setIsPreviewing] = useState(false);
  const [isCommitting, setIsCommitting] = useState(false);
  const importBusy = isReadingBackup || isPreviewing || isCommitting;

  const updateImportJson = (value: string) => {
    setImportJson(value);
    setPreviewData(null);
    setImportError(null);
    setCommitResult(null);
  };

  const handleBackupFile = async (event: React.ChangeEvent<HTMLInputElement>) => {
    const field = event.currentTarget;
    const file = field.files?.[0];
    if (!file) return;
    field.value = '';
    updateImportJson('');
    if (file.size > MAX_BACKUP_BYTES) {
      setImportError(BACKUP_SIZE_ERROR);
      return;
    }
    setIsReadingBackup(true);
    try {
      updateImportJson(await file.text());
    } catch {
      setImportError('The backup file could not be read.');
    } finally {
      setIsReadingBackup(false);
    }
  };

  const handleExport = async () => {
    setExportError(null);
    setExportedJson('');
    setIsExporting(true);
    try {
      const data = await api.exportData();
      setExportedJson(JSON.stringify(data, null, 2));
    } catch (error: unknown) {
      setExportError(error instanceof Error ? error.message : 'Export failed.');
    } finally {
      setIsExporting(false);
    }
  };

  const handlePreviewImport = async () => {
    if (!importJson) return;
    setIsPreviewing(true);
    setPreviewData(null);
    setImportError(null);
    setCommitResult(null);
    try {
      const parsed = JSON.parse(importJson);
      const res = await api.previewImport(parsed);
      if (res.is_valid && res.checksum_verified && res.preview_token) {
        setPreviewData(res);
      } else {
        setImportError(res.warnings?.join(' ') || 'The backup could not be verified.');
      }
    } catch (error: unknown) {
      if (error instanceof ApiError && error.status === 413) {
        setImportError(BACKUP_SIZE_ERROR);
      } else {
        setImportError(error instanceof SyntaxError ? 'Enter a valid JSON backup.' :
          error instanceof Error ? error.message : 'Import preview failed.');
      }
    } finally {
      setIsPreviewing(false);
    }
  };

  const handleCommitImport = async () => {
    if (!importJson || !previewData?.preview_token) return;
    setIsCommitting(true);
    setImportError(null);
    setCommitResult(null);
    try {
      const parsed = JSON.parse(importJson);
      const res = await api.commitImport({
        bundle: parsed,
        preview_token: previewData.preview_token,
        overwrite_existing: true,
      });
      setCommitResult(`Import committed successfully. Status: ${res.status}. Reload this tab after saving any open drafts to see the restored records.`);
      setPreviewData(null);
    } catch (error: unknown) {
      setPreviewData(null);
      setImportError(error instanceof Error ? error.message : 'Import commit failed.');
    } finally {
      setIsCommitting(false);
    }
  };

  return (
    <main className="view-container" id="portability-view">
      <div className="section-card">
        <div className="section-header">
          <div>
            <h2 className="section-title">Export workspace data</h2>
            <div className="state-desc">
              Export an unencrypted JSON bundle with a manifest checksum.
            </div>
          </div>
          <button
            type="button"
            className="btn-primary"
            onClick={handleExport}
            disabled={isExporting}
          >
            {isExporting ? 'Preparing export…' : 'Export JSON bundle'}
          </button>
        </div>

        {exportError && <div className="alert alert-danger" role="alert">{exportError}</div>}

        {exportedJson && (
          <div style={{ marginTop: '16px' }}>
            <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: '6px' }}>
              <span style={{ fontSize: '13px', fontWeight: 600 }}>Export Bundle JSON:</span>
              <button
                type="button"
                className="btn-secondary"
                style={{ fontSize: '12px', padding: '3px 8px' }}
                onClick={() => {
                  const blob = new Blob([exportedJson], { type: 'application/json' });
                  const url = URL.createObjectURL(blob);
                  const a = document.createElement('a');
                  a.href = url;
                  a.download = `hire-steward-export-${new Date().toISOString().slice(0, 10)}.json`;
                  a.click();
                  setTimeout(() => URL.revokeObjectURL(url), 1000);
                }}
              >
                Download File
              </button>
            </div>
            <textarea
              aria-label="Export bundle JSON"
              className="form-input form-textarea"
              rows={8}
              readOnly
              value={exportedJson}
              style={{ width: '100%', fontFamily: 'monospace', fontSize: '12px' }}
            />
          </div>
        )}
      </div>

      <div className="section-card" style={{ marginTop: '20px' }}>
        <div className="section-header">
          <div>
            <h3 className="section-title">Import &amp; Restore (Dry-Run Preview Gate)</h3>
            <div className="state-desc">
              Safe restoration with collision detection. A dry-run preview must pass before any database writes.
            </div>
          </div>
        </div>

        <div className="form-group">
          <label className="form-label" htmlFor="backup-import-file">Open workspace JSON file</label>
          <input
            id="backup-import-file"
            className="form-input"
            type="file"
            accept=".json,application/json"
            onChange={handleBackupFile}
            disabled={importBusy}
          />
          {isReadingBackup && <div role="status">Reading backup file…</div>}
          <label className="form-label" htmlFor="backup-import-json">Or paste the JSON bundle</label>
          <textarea
            id="backup-import-json"
            className="form-input form-textarea"
            rows={6}
            value={importJson}
            onChange={(e) => updateImportJson(e.target.value)}
            placeholder="Paste backup JSON bundle here..."
            disabled={importBusy}
            style={{ width: '100%', fontFamily: 'monospace', fontSize: '12px' }}
          />

          <div style={{ marginTop: '12px', display: 'flex', flexWrap: 'wrap', gap: '10px' }}>
            <button
              type="button"
              className="btn-secondary"
              onClick={handlePreviewImport}
              disabled={!importJson || importBusy}
            >
              {isPreviewing ? 'Evaluating Preview...' : '1. Dry-Run Import Preview'}
            </button>

            {previewData && (
              <button
                type="button"
                className="btn-primary"
                onClick={handleCommitImport}
                disabled={isCommitting}
              >
                {isCommitting ? 'Committing...' : '2. Commit Verified Restore'}
              </button>
            )}
          </div>

          {previewData && (
            <div style={{ marginTop: '16px', padding: '12px', background: '#f8fafc', border: '1px solid var(--jp-border)', borderRadius: '6px' }}>
              <div style={{ fontWeight: 600, color: 'var(--jp-info)' }}>
                Preview passed. Review the changes before applying the import.
              </div>
              {!!previewData.warnings?.length && (
                <div className="alert alert-info" role="status">
                  <ul>
                    {previewData.warnings.map((warning) => <li key={warning}>{warning}</li>)}
                  </ul>
                </div>
              )}
              {previewData.collision_counts && (
                <div style={{ fontSize: '12px', marginTop: '6px' }}>
                  Overlapping records: {Object.values(previewData.collision_counts).reduce((sum, count) => sum + count, 0)}. Local evidence rejections and withdrawn answer consent are preserved.
                </div>
              )}
            </div>
          )}

          {importError && <div className="alert alert-danger" role="alert">{importError}</div>}

          {commitResult && (
            <div className="alert alert-success" role="status" style={{ marginTop: '14px' }}>
              {commitResult}
            </div>
          )}
        </div>
      </div>
    </main>
  );
};
