import { useMemo, useRef, useState } from 'react';
import { api } from '../api/client';
import type { ParsedDocumentResult } from '../types';

export function DocumentFactForm({ document, onSaved }: {
  document: ParsedDocumentResult;
  onSaved: () => Promise<void>;
}) {
  const sections = document.sections ?? [];
  const [index, setIndex] = useState(0);
  const [cellIndex, setCellIndex] = useState(0);
  const section = sections[index];
  const [category, setCategory] = useState(section?.suggested_fact_type ?? '');
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState('');
  const [saved, setSaved] = useState('');
  const editor = useRef<HTMLTextAreaElement>(null);
  const tabular = document.metadata?.format === 'csv' || document.metadata?.format === 'xlsx';
  const cells = useMemo(() => document.metadata?.provenance_cells?.filter((cell) =>
    section && cell.byte_start >= section.byte_start && cell.byte_end <= section.byte_end && cell.byte_end > cell.byte_start
  ) ?? [], [document.metadata, section]);
  const cell = cells[cellIndex];
  const span = tabular ? cell : section;
  const bytes = useMemo(() => new TextEncoder().encode(document.raw_text), [document.raw_text]);
  const source = useMemo(() => span
    ? new TextDecoder().decode(bytes.subarray(span.byte_start, span.byte_end))
    : '', [span, bytes]);

  async function save() {
    if (!editor.current || !section || !span || !category || !document.document_version_id || saving) return;
    const { selectionStart, selectionEnd } = editor.current;
    const selected = !tabular && selectionEnd > selectionStart;
    const excerpt = selected ? source.slice(selectionStart, selectionEnd) : source;
    const length = new TextEncoder().encode(excerpt).length;
    setSaved('');
    if (!excerpt.trim() || length > 4096) {
      setError(tabular ? 'Choose a nonempty cell of up to 4,096 UTF-8 bytes.' : 'Select a passage of up to 4,096 UTF-8 bytes from this section.');
      return;
    }
    const start = span.byte_start + (selected ? new TextEncoder().encode(source.slice(0, selectionStart)).length : 0);
    setSaving(true);
    setError('');
    try {
      await api.mapFact({
        document_version_id: document.document_version_id,
        section_heading: section.heading,
        section_text: excerpt,
        excerpt,
        fact_type: category,
        byte_start: start,
        byte_end: start + length,
      });
      setSaved('Fact added for review.');
      await onSaved();
    } catch (err) {
      setError(err instanceof Error ? err.message : 'Could not save this passage.');
    } finally {
      setSaving(false);
    }
  }

  if (!section || !document.document_version_id) return null;
  return <fieldset className="document-fact-form" disabled={saving}>
    <legend>Add a fact from this document</legend>
    <label className="form-group">Source section
      <select className="form-input" value={index} onChange={(event) => {
        const next = Number(event.target.value);
        setIndex(next);
        setCellIndex(0);
        setCategory(sections[next]?.suggested_fact_type ?? '');
        setSaved('');
        setError('');
      }}>
        {sections.map((item, i) => {
          const region = document.metadata?.pdf_text_blocks?.[i];
          const title = item.heading || `Passage ${i + 1}`;
          return <option key={i} value={i}>{region ? `Page ${region.page} · ${title}` : title}</option>;
        })}
      </select>
    </label>
    {tabular && <label className="form-group">Source cell
      <select className="form-input" value={cellIndex} onChange={(event) => {
        setCellIndex(Number(event.target.value));
        setSaved('');
        setError('');
      }}>
        {cells.length === 0 && <option value={0}>No mappable cells in this section</option>}
        {cells.map((entry, i) => <option key={entry.coordinate} value={i}>
          {entry.sheet ? entry.sheet + '!' : ''}{entry.coordinate} — {entry.value.slice(0, 60)}
        </option>)}
      </select>
    </label>}
    <label className="form-group">Source passage
      <textarea key={index} ref={editor} className="form-input" rows={3} value={source} readOnly />
    </label>
    {!tabular && <p className="state-desc">Select the exact words to cite, or use the whole passage.</p>}
    <label className="form-group">Fact type
      <select className="form-input" value={category} onChange={(e) => setCategory(e.target.value)}>
        <option value="">Choose a type</option>
        {['Skill', 'Education', 'Employment', 'Project', 'Certification'].map((type) =>
          <option key={type} value={type.toUpperCase()}>{type}</option>)}
      </select>
    </label>
    <button type="button" className="btn-secondary" disabled={!span || !category || saving} onClick={save}>
      {saving ? 'Adding fact…' : 'Add fact for review'}
    </button>
    {error && <p role="alert">{error}</p>}
    {saved && <p role="status">{saved}</p>}
  </fieldset>;
}
