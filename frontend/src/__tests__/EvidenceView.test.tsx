import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { EvidenceView } from '../views/EvidenceView';

afterEach(() => vi.unstubAllGlobals());

it('reopens the cited workbook cell and exact passage from a saved fact', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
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
