import { useState } from 'react';
import { ApiError, api } from '../api/client';
import type { EvidenceDocument, EvidenceSuggestionSelection, ParsedDocumentResult } from '../types';

const MAX_DOCUMENTS = 6;
const MAX_SUGGESTIONS_PER_DOCUMENT = 8;
const MAX_SELECTED_SUGGESTIONS = 12;

type Suggestion = {
  id: string;
  selection: EvidenceSuggestionSelection;
  documentName: string;
  heading: string | null;
  category: string;
  excerpt: string;
};

function collectSuggestions(name: string, preview: ParsedDocumentResult): Suggestion[] {
  const { document_id, document_version_id, original_sha256 } = preview;
  if (!document_id || !document_version_id) return [];
  const bytes = new TextEncoder().encode(preview.raw_text);
  const decoder = new TextDecoder('utf-8', { fatal: true, ignoreBOM: true });
  const suggestions = new Map<string, Suggestion>();
  const cells = preview.metadata?.provenance_cells;
  for (const section of preview.sections ?? []) {
    if (!section.suggested_fact_type) continue;
    const spans = cells ? cells.filter((cell) => cell.byte_start >= section.byte_start && cell.byte_end <= section.byte_end) : [section];
    for (const { byte_start, byte_end } of spans) {
      if (byte_start < 0 || byte_end > bytes.length || byte_end <= byte_start || byte_end - byte_start > 4096) continue;
      const excerpt = decoder.decode(bytes.subarray(byte_start, byte_end));
      if (!excerpt.trim()) continue;
      const id = `${document_version_id}/${byte_start}/${byte_end}`;
      suggestions.set(id, {
        id, documentName: name, category: section.suggested_fact_type, heading: section.heading, excerpt,
        selection: { document_id, document_version_id, original_sha256, byte_start, byte_end },
      });
      if (suggestions.size >= MAX_SUGGESTIONS_PER_DOCUMENT) return [...suggestions.values()];
    }
  }
  return [...suggestions.values()];
}

export function BulkEvidenceReview({ documents, disabled, onSaved }: {
  documents: EvidenceDocument[];
  disabled: boolean;
  onSaved: () => Promise<void>;
}) {
  const [included, setIncluded] = useState<string[]>([]);
  const [selected, setSelected] = useState<string[]>([]);
  const [suggestions, setSuggestions] = useState<Suggestion[]>([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [status, setStatus] = useState('');
  const active = documents.filter((document) => document.state === 'ACTIVE');

  async function loadSuggestions() {
    setBusy(true);
    setSuggestions([]);
    setSelected([]);
    setError('');
    setStatus('');
    const results: Suggestion[] = [];
    const unavailable: string[] = [];
    try {
      for (const document of active.filter((item) => included.includes(item.document_id))) {
        try {
          const version = (await api.getEvidenceDocumentVersions(document.document_id)).at(-1);
          if (!version || version.document_id !== document.document_id || version.extraction_status !== 'EXTRACTED') {
            throw new Error('No extracted version');
          }
          const preview = await api.getEvidenceDocumentPreview(document.document_id, version.document_version_id);
          if (preview.document_id !== document.document_id || preview.document_version_id !== version.document_version_id ||
              preview.original_sha256 !== version.blob_hash) {
            throw new Error('Mismatched version identity');
          }
          results.push(...collectSuggestions(document.display_name, preview));
        } catch {
          unavailable.push(document.display_name);
        }
      }
      setSuggestions(results);
      if (unavailable.length) setError(`Could not verify the saved preview for ${unavailable.join(', ')}.`);
      if (!results.length && unavailable.length === 0) setStatus('No fact suggestions were found in these versions. Review a source to choose a passage manually.');
    } finally {
      setBusy(false);
    }
  }

  async function saveSelected() {
    const pending = suggestions.filter((item) => selected.includes(item.id));
    if (!pending.length) return;
    setBusy(true);
    setStatus('');
    setError('');
    try {
      const { facts } = await api.saveEvidenceSuggestions(pending.map((item) => item.selection));
      setSuggestions(suggestions.filter((item) => !selected.includes(item.id)));
      setSelected([]);
      setStatus(`Saved ${facts.length} ${facts.length === 1 ? 'fact' : 'facts'} for review.`);
      await onSaved();
    } catch (err) {
      setError(err instanceof ApiError && err.message === 'EVIDENCE_SUGGESTION_CONFLICT'
        ? 'An existing fact conflicts with this passage. Review the fact and its sources before retrying.'
        : err instanceof ApiError && (err.status === 404 || err.status === 409)
        ? 'A source has changed. Review the saved previews again.'
        : 'Could not save the selected facts. You can retry this selection.');
    } finally {
      setBusy(false);
    }
  }

  if (!active.length) return null;
  return <section className="evidence-import-review" aria-labelledby="bulk-evidence-heading">
    <h3 id="bulk-evidence-heading">Bulk fact review</h3>
    <p className="state-desc">Choose up to six documents. Review up to eight suggested passages from each latest saved version.</p>
    <fieldset className="evidence-review-group" disabled={disabled || busy}>
      <legend>Saved documents to review</legend>
      {active.map((document) => <label className="evidence-review-option" key={document.document_id}>
        <input type="checkbox" aria-label={`Include ${document.display_name}`} checked={included.includes(document.document_id)}
          disabled={!included.includes(document.document_id) && included.length >= MAX_DOCUMENTS}
          onChange={(event) => {
            const id = document.document_id;
            setIncluded(event.target.checked ? [...included, id] : included.filter((item) => item !== id));
            setSuggestions([]);
            setSelected([]);
            setStatus('');
            setError('');
          }} />
        <span>{document.display_name}</span>
      </label>)}
    </fieldset>
    <div className="evidence-import-actions">
      <button type="button" className="btn-secondary" disabled={disabled || busy || !active.some((doc) => included.includes(doc.document_id))}
        onClick={loadSuggestions}>Review fact suggestions</button>
    </div>
    {busy && <p role="status">Processing evidence review…</p>}
    {error && <p role="alert">{error}</p>}
    {status && <p role="status">{status}</p>}
    {suggestions.length > 0 && <>
      <fieldset className="evidence-review-group" disabled={disabled || busy}>
        <legend>Suggested passages</legend>
        {suggestions.map(({ id, documentName, category, heading, excerpt }) => <label className="evidence-review-option" key={id}>
          <input type="checkbox" checked={selected.includes(id)} disabled={!selected.includes(id) && selected.length >= MAX_SELECTED_SUGGESTIONS}
            onChange={(event) => setSelected(event.target.checked ? [...selected, id] : selected.filter((item) => item !== id))} />
          <span><strong>{documentName} · {category}{heading && ` · ${heading}`}</strong><span className="evidence-suggestion-excerpt">{excerpt}</span></span>
        </label>)}
      </fieldset>
      <div className="evidence-import-actions">
        <button type="button" className="btn-primary" disabled={disabled || busy || !selected.length} onClick={saveSelected}>Save selected facts</button>
        <p className="state-desc">{selected.length} of {MAX_SELECTED_SUGGESTIONS} selected. New facts await verification.</p>
      </div>
    </>}
  </section>;
}
