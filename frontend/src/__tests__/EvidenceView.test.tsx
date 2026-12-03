import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { EvidenceView } from '../views/EvidenceView';

afterEach(() => vi.unstubAllGlobals());

it('reopens the cited workbook cell and exact passage from a saved fact', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.endsWith('/documents')) return Response.json([]);
    if (path.endsWith('/facts')) return Response.json([{
      fact_id: 'f', fact_type: 'SKILL', value: { name: 'Languages' }, verification_state: 'UNREVIEWED',
    }]);
    if (path.endsWith('/facts/f/provenance?include_source=true')) return Response.json([{
      provenance_id: 'p', document_version_id: 'v', byte_start: 50, byte_end: 59, snippet: '日本語',
      cells: [{ sheet_name: 'Work history', row_index: 7, column_index: 2, cell_reference: 'B7' }],
    }]);
    return new Response(null, { status: 404 });
  }));
  render(<EvidenceView onFactsUpdated={() => {}} />);
  fireEvent.click(await screen.findByRole('button', { name: 'View sources' }));
  expect(await screen.findByText('Work history!B7')).toBeVisible();
  expect(screen.getByText('日本語')).toBeVisible();
});

it('opens a saved document and changes versions without uploading another file', async () => {
  const fetch = vi.fn(async (path: string) => {
    if (path.endsWith('/documents')) return Response.json([
      { document_id: 'd', display_name: 'resume.md', state: 'ACTIVE' },
    ]);
    if (path.endsWith('/facts')) return Response.json([]);
    if (path.endsWith('/documents/d/versions')) return Response.json([1, 2].map((version) => ({
      document_id: 'd', document_version_id: `v${version}`, extraction_status: 'EXTRACTED',
      filename: 'resume.md', version_number: version,
    })));
    const version = path.match(/\/versions\/(v\d)\/preview$/)?.[1];
    if (version) {
      const passage = version === 'v1' ? 'SQLite' : 'FastAPI';
      return Response.json({
        document_id: 'd', document_version_id: version, filename: 'resume.md', raw_text: passage,
        sections: [{ heading: 'Skills', suggested_fact_type: 'SKILL', byte_start: 0, byte_end: passage.length }],
      });
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetch);
  render(<EvidenceView onFactsUpdated={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Review resume.md' }));
  expect(await screen.findByDisplayValue('FastAPI')).toBeVisible();
  expect(screen.getByRole('link', { name: 'Download original' })).toHaveAttribute('href', '/api/v1/profile/documents/d/versions/v2/original');
  fireEvent.change(screen.getByLabelText('Saved version'), { target: { value: 'v1' } });
  expect(await screen.findByDisplayValue('SQLite')).toBeVisible();
  expect(fetch.mock.calls.map(([path]) => path)).not.toContain('/api/v1/profile/parse-document');
});
