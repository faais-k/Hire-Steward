import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { EvidenceImportPanel } from '../components/EvidenceImportPanel';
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
      filename: 'resume.md', version_number: version, blob_hash: String(version).repeat(64),
    })));
    const version = path.match(/\/versions\/(v\d)\/preview$/)?.[1];
    if (version) {
      const passage = version === 'v1' ? 'SQLite' : 'FastAPI';
      return Response.json({
        document_id: 'd', document_version_id: version, filename: 'resume.md', raw_text: passage,
        original_sha256: version.slice(1).repeat(64),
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

function selectedFile(name: string, content: string) {
  const file = new File([content], name);
  const read = vi.fn(async () => new TextEncoder().encode(content).buffer);
  Object.defineProperty(file, 'arrayBuffer', { value: read });
  return { file, read };
}

const fixtureDigests: Readonly<Record<string, string>> = {
  'Synthetic project evidence': '8d704abc98822cf19bd00be43d447f82b0d5ad925a1a03f6d6b2b00eee9f97b3',
  'Already in the library': '35ecdfbf6be6bc365b6d83d1607851a7a6876e1c35134abd9eb815e33e938366',
  Broken: 'cab6a859fda3243ec15a665bdaa8c94bc9e0e6cc0e662c318813d3dc86cf9b0b',
  Notes: '8a7525b1492fb84833f5c4a69b30f4bfbb134f9b666b61a2c1872d63d234c085',
  Project: '985959785319747668373cc6dee294b11db782b03cdd90a2851fbdc0637c6b7b',
};

function supplyFixtureDigests() {
  vi.stubGlobal('crypto', { subtle: { digest: async (_algorithm: string, body: ArrayBuffer) => {
    const hex = fixtureDigests[new TextDecoder().decode(body)];
    if (!hex) throw new Error('Unexpected contents passed to the digest API');
    return Uint8Array.from(hex.match(/.{2}/g) ?? [], (pair) => parseInt(pair, 16)).buffer;
  } } });
}

it('checks consent, privacy and byte duplicates before importing only eligible files', async () => {
  supplyFixtureDigests();
  const original = selectedFile('project.md', 'Synthetic project evidence');
  const identical = selectedFile('renamed.md', 'Synthetic project evidence');
  const saved = selectedFile('saved.txt', 'Already in the library');
  const company = selectedFile('report.txt', 'Company source');
  const sensitive = selectedFile('SWARM-lens-report.txt', 'Restricted project');
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/facts')) return Response.json([]);
    if (path.endsWith('/documents')) return Response.json([
      { document_id: 'previous', display_name: 'prior.txt', state: 'ACTIVE' },
    ]);
    if (path.endsWith('/documents/previous/versions')) return Response.json([{
      document_id: 'previous', document_version_id: 'old', extraction_status: 'EXTRACTED',
      blob_hash: fixtureDigests['Already in the library'],
      filename: 'prior.txt', version_number: 1,
    }]);
    if (path.endsWith('/parse-document') && init?.method === 'POST') {
      return Response.json({
        document_id: 'new', document_version_id: 'v1', filename: 'project.md',
        original_sha256: fixtureDigests['Synthetic project evidence'],
        raw_text: 'Synthetic project evidence', metadata: { declared_source_classification: 'PERSONAL' },
        sections: [{ heading: 'Project', suggested_fact_type: 'PROJECT', byte_start: 0, byte_end: 26 }],
      });
    }
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetch);
  render(<EvidenceView onFactsUpdated={() => {}} />);

  fireEvent.change(screen.getByLabelText('Select evidence files'), {
    target: { files: [original.file, identical.file, saved.file, company.file, sensitive.file] },
  });
  const check = screen.getByRole('button', { name: 'Check selected files' });
  expect(check).toBeDisabled();
  expect(original.read).not.toHaveBeenCalled();
  expect(screen.queryByLabelText('Source classification for SWARM-lens-report.txt')).not.toBeInTheDocument();
  for (const filename of ['project.md', 'renamed.md', 'saved.txt']) {
    fireEvent.change(screen.getByLabelText(`Source classification for ${filename}`), { target: { value: 'PERSONAL' } });
  }
  fireEvent.change(screen.getByLabelText('Source classification for report.txt'), { target: { value: 'RESTRICTED' } });
  fireEvent.click(check);
  expect(await screen.findByText('Already in the Evidence Library')).toBeVisible();
  expect(screen.getByText('Same bytes as another selection')).toBeVisible();
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/parse-document'))).toBe(false);
  expect(company.read).not.toHaveBeenCalled();
  expect(sensitive.read).not.toHaveBeenCalled();

  fireEvent.click(screen.getByRole('button', { name: 'Import 1 file' }));

  expect(await screen.findByDisplayValue('Synthetic project evidence')).toBeVisible();
  const uploads = fetch.mock.calls.filter(([path]) => path.endsWith('/parse-document'));
  expect(uploads).toHaveLength(1);
  expect(new Headers(uploads[0][1]?.headers).get('x-evidence-source-classification')).toBe('PERSONAL');
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/map-fact'))).toBe(false);
});

it('keeps the exact source for each successful file when another import fails', async () => {
  supplyFixtureDigests();
  let projectDigest = fixtureDigests.Notes;
  const selected = [selectedFile('broken.txt', 'Broken'), selectedFile('notes.txt', 'Notes'), selectedFile('project.txt', 'Project')];
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/facts') || path.endsWith('/documents')) return Response.json([]);
    if (path.endsWith('/parse-document')) {
      const name = new Headers(init?.headers).get('x-filename');
      if (name === 'broken.txt') return Response.json({ detail: 'PARSE_ERROR' }, { status: 422 });
      const content = name === 'notes.txt' ? 'Notes' : 'Project';
      return Response.json({
        document_id: `d-${name}`, document_version_id: `v-${name}`, filename: name,
        original_sha256: fixtureDigests[content], raw_text: content,
        sections: [{ heading: 'Project', suggested_fact_type: 'PROJECT', byte_start: 0, byte_end: content.length }],
      });
    }
    if (path.endsWith('/documents/d-project.txt/versions/v-project.txt/preview')) {
      return Response.json({
        document_id: 'd-project.txt', document_version_id: 'v-project.txt', filename: 'project.txt', raw_text: 'Exact follow-up source',
        original_sha256: projectDigest,
        sections: [{ heading: 'Project', suggested_fact_type: 'PROJECT', byte_start: 0, byte_end: 22 }],
      });
    }
    if (path.endsWith('/map-fact')) return Response.json({ fact_id: 'new', verification_state: 'UNREVIEWED' });
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetch);
  render(<EvidenceView onFactsUpdated={() => {}} />);

  fireEvent.change(screen.getByLabelText('Select evidence files'), { target: { files: selected.map(({ file }) => file) } });
  for (const { file } of selected) {
    fireEvent.change(screen.getByLabelText(`Source classification for ${file.name}`), { target: { value: 'PUBLIC' } });
  }
  fireEvent.click(screen.getByRole('button', { name: 'Check selected files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Import 3 files' }));
  expect(await screen.findByText('Could not save this file. Select it again to retry.')).toBeVisible();
  const batch = screen.getByRole('region', { name: 'Review selected files' });
  fireEvent.click(within(batch).getByRole('button', { name: 'Review source project.txt' }));
  expect(await screen.findByText('The saved version no longer matches this file. Refresh the Evidence Library before reviewing it.')).toBeVisible();
  expect(screen.queryByDisplayValue('Exact follow-up source')).not.toBeInTheDocument();
  projectDigest = fixtureDigests.Project;
  fireEvent.click(within(batch).getByRole('button', { name: 'Review source project.txt' }));
  expect(await screen.findByDisplayValue('Exact follow-up source')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Add fact for review' }));
  await waitFor(() => expect(fetch.mock.calls.some(([path, init]) => path.endsWith('/map-fact') &&
    JSON.parse(String(init?.body)).document_version_id === 'v-project.txt')).toBe(true));
});

it.each([
  ['EMPTY_DOCUMENT', 'This file has no readable content. Choose a document with text or cell data.'],
  ['PARSE_ERROR: No supported PDF page text was found. (OCR_REQUIRED)', 'This PDF has no text layer. Run OCR on the PDF, then select the exported file.'],
])('explains the %s import failure without treating it as saved', async (detail, message) => {
  supplyFixtureDigests();
  const { file } = selectedFile('resume.pdf', 'Broken');
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/parse-document')
    ? Response.json({ detail }, { status: 422 })
    : Response.json([])));
  const imported = vi.fn();
  render(<EvidenceImportPanel disabled={false} onBusyChange={() => {}} onReview={() => {}} onImported={imported} />);
  fireEvent.change(screen.getByLabelText('Select evidence files'), { target: { files: [file] } });
  fireEvent.change(screen.getByLabelText('Source classification for resume.pdf'), { target: { value: 'PERSONAL' } });
  fireEvent.click(screen.getByRole('button', { name: 'Check selected files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Import 1 file' }));
  expect(await screen.findByText(message)).toBeVisible();
  expect(imported).not.toHaveBeenCalled();
});

it('keeps a saved batch result reviewable when the library refresh fails', async () => {
  supplyFixtureDigests();
  vi.stubGlobal('fetch', vi.fn(async (path: string) => path.endsWith('/documents') ? Response.json([]) : Response.json({
    document_id: 'd', document_version_id: 'v', filename: 'project.txt', original_sha256: fixtureDigests.Project,
  })));
  const onReview = vi.fn();
  render(<EvidenceImportPanel disabled={false} onBusyChange={() => {}} onReview={onReview}
    onImported={async () => { throw new Error('Synthetic refresh failure'); }} />);

  fireEvent.change(screen.getByLabelText('Select evidence files'), {
    target: { files: [selectedFile('project.txt', 'Project').file] },
  });
  fireEvent.change(screen.getByLabelText('Source classification for project.txt'), { target: { value: 'PERSONAL' } });
  fireEvent.click(screen.getByRole('button', { name: 'Check selected files' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Import 1 file' }));

  expect(await screen.findByRole('alert')).toHaveTextContent('Files were saved but the library could not refresh.');
  fireEvent.click(screen.getByRole('button', { name: 'Review source project.txt' }));
  expect(onReview).toHaveBeenCalledWith({ documentId: 'd', versionId: 'v', originalSha256: fixtureDigests.Project });
});

it('previews an allowlisted GitHub README and only imports after explicit approval', async () => {
  const origin = {
    repository: 'Fixture/Portfolio', commit_sha: '1'.repeat(40), path: 'docs/README.md',
    source_url: `https://github.com/Fixture/Portfolio/blob/${'1'.repeat(40)}/docs/README.md`,
  };
  const preview = {
    document_id: null, document_version_id: null, filename: 'README.md', original_sha256: 'f'.repeat(64),
    metadata: { github_source: origin }, raw_text: 'Synthetic café project',
  };
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/facts') || path.endsWith('/documents')) return Response.json([]);
    if (path.endsWith('/github/repositories')) return Response.json({ repositories: [origin.repository] });
    if (path.endsWith('/github/preview')) return Response.json(preview);
    if (path.endsWith('/github/import') && init?.method === 'POST') return Response.json({ ...preview, document_id: 'd', document_version_id: 'v' });
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetch);
  render(<EvidenceView onFactsUpdated={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Preview README' }));
  expect(await screen.findByDisplayValue(preview.raw_text)).toBeVisible();
  expect(screen.getByRole('link', { name: 'View README at reviewed commit' })).toHaveAttribute('href', origin.source_url);
  const importButton = screen.getByRole('button', { name: 'Import README' });
  expect(importButton).toBeDisabled();
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/github/import'))).toBe(false);
  fireEvent.click(screen.getByRole('checkbox', { name: /permission to use this public README/ }));
  fireEvent.click(importButton);
  expect(await screen.findByText('Document saved: README.md')).toBeVisible();
  const importRequest = fetch.mock.calls.find(([path]) => path.endsWith('/github/import'));
  expect(JSON.parse(String(importRequest?.[1]?.body))).toEqual({
    repository: origin.repository, commit_sha: origin.commit_sha, original_sha256: preview.original_sha256,
    approved: true,
  });
});

it('shows bulk suggestions only from matching saved previews and posts only individually selected passages', async () => {
  const preview = {
    document_id: 'd1', document_version_id: 'v1', filename: 'project.md', original_sha256: '1'.repeat(64),
    raw_text: 'Café site\nPython', sections: [
      { heading: 'Project', suggested_fact_type: 'PROJECT', byte_start: 0, byte_end: 10 },
      { heading: 'Skills', suggested_fact_type: 'SKILL', byte_start: 11, byte_end: 17 },
    ],
  };
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/facts')) return Response.json([]);
    if (path.endsWith('/documents')) return Response.json([1, 2].map((n) => ({
      document_id: `d${n}`, display_name: `Source ${n}`, state: 'ACTIVE',
    })));
    const listing = path.match(/\/documents\/d(\d)\/versions$/)?.[1];
    if (listing) return Response.json([{
      document_id: `d${listing}`, document_version_id: `v${listing}`, filename: 'project.md',
      blob_hash: listing.repeat(64), extraction_status: 'EXTRACTED',
    }]);
    if (path.endsWith('/versions/v1/preview')) return Response.json(preview);
    if (path.endsWith('/versions/v2/preview')) return Response.json({
      ...preview, document_id: 'd2', document_version_id: 'v2', raw_text: 'Mismatched bytes',
    });
    if (path.endsWith('/evidence/review') && init?.method === 'POST') return Response.json({ facts: [{ verification_state: 'UNREVIEWED' }] });
    return new Response(null, { status: 404 });
  });
  vi.stubGlobal('fetch', fetch);
  render(<EvidenceView onFactsUpdated={() => {}} />);

  fireEvent.click(await screen.findByRole('checkbox', { name: 'Include Source 1' }));
  fireEvent.click(screen.getByRole('checkbox', { name: 'Include Source 2' }));
  fireEvent.click(screen.getByRole('button', { name: 'Review fact suggestions' }));
  const chosen = await screen.findByRole('checkbox', { name: /Café site/ });
  expect(screen.getByRole('checkbox', { name: /Python/ })).not.toBeChecked();
  expect(screen.getByText('Could not verify the saved preview for Source 2.')).toBeVisible();
  expect(screen.queryByText('Mismatched bytes')).not.toBeInTheDocument();
  const save = screen.getByRole('button', { name: 'Save selected facts' });
  expect(save).toBeDisabled();
  fireEvent.click(chosen);
  fireEvent.click(save);
  expect(await screen.findByText('Saved 1 fact for review.')).toBeVisible();
  expect(JSON.parse(String(fetch.mock.calls.find(([path]) => path.endsWith('/evidence/review'))?.[1]?.body))).toEqual({
    selections: [{ document_id: 'd1', document_version_id: 'v1', original_sha256: '1'.repeat(64), byte_start: 0, byte_end: 10 }],
  });
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/verify'))).toBe(false);
});
