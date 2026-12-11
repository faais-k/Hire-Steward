import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { SourceConnectorConfig, SourceSubscription } from '../types';
import { SourcesView } from '../views/SourcesView';

vi.mock('../api/client', () => ({
  api: {
    getSources: vi.fn(),
    getSourceSubscriptions: vi.fn(),
    createSourceSubscription: vi.fn(),
    syncSource: vi.fn(),
  },
}));

const connector: SourceConnectorConfig = {
  source_name: 'greenhouse',
  display_name: 'Greenhouse Job Board API',
  capability_status: 'NEEDS_REVIEW',
  is_enabled: false,
  is_read_only: true,
  rate_limit_requests_per_minute: 10,
  min_poll_interval_seconds: 43200,
  terms_reviewed_at: null,
  terms_review_reference: null,
  live_fetching_enabled: false,
  supported_actions: ['PUBLIC_READ', 'PUBLIC_FORM_PREVIEW', 'MANUAL_ONLY'],
};
const board: SourceSubscription = {
  id: 'test-board',
  source_name: 'greenhouse',
  employer_handle: 'example-company',
  display_name: null,
  is_enabled: true,
  live_board_allowed: true,
  last_successful_run_at: null,
  circuit_breaker_reason: null,
};

describe('Sources view', () => {
  beforeEach(() => vi.resetAllMocks());

  it('uses persisted source status and suppresses sync when unavailable', async () => {
    vi.mocked(api.getSources).mockResolvedValue([connector]);
    vi.mocked(api.getSourceSubscriptions).mockResolvedValue([board]);
    render(<SourcesView />);
    fireEvent.click(await screen.findByRole('button', { name: 'Configure' }));
    expect(await screen.findByText('example-company')).toBeVisible();
    expect(screen.getByText('Application question preview')).toBeVisible();
    expect(screen.getByText('Manual application handoff')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Sync board' })).toBeDisabled();
    expect(api.syncSource).not.toHaveBeenCalled();
    expect(screen.queryByText('Lever Postings API v0')).toBeNull();
  });

  it('adds a board and sends its persisted identity on sync', async () => {
    vi.mocked(api.getSources).mockResolvedValue([{ ...connector, is_enabled: true, live_fetching_enabled: true }]);
    vi.mocked(api.getSourceSubscriptions).mockResolvedValueOnce([]).mockResolvedValue([board]);
    vi.mocked(api.createSourceSubscription).mockResolvedValue(board);
    vi.mocked(api.syncSource).mockResolvedValue({
      status: 'COMPLETED', source_name: 'greenhouse', display_name: connector.display_name, message: 'Board synchronized.',
      subscription_id: board.id, run_id: 'test-run', jobs_ingested: 1, jobs_updated: 0, jobs_seen: 1, pages_processed: 1,
    });
    const onDiscoveryChanged = vi.fn().mockResolvedValue(undefined);
    render(<SourcesView onDiscoveryChanged={onDiscoveryChanged} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Configure' }));
    fireEvent.change(await screen.findByLabelText('Employer board handle'), { target: { value: board.employer_handle } });
    fireEvent.click(screen.getByRole('button', { name: 'Add board' }));
    fireEvent.click(await screen.findByRole('button', { name: 'Sync board' }));
    await waitFor(() => expect(api.syncSource).toHaveBeenCalledWith(connector.source_name, board.id));
    expect(await screen.findByText('Board synchronized. 1 new, 0 updated.')).toBeVisible();
    expect(onDiscoveryChanged).toHaveBeenCalledOnce();
  });

  it('withholds sync for a board outside the operator allowlist', async () => {
    vi.mocked(api.getSources).mockResolvedValue([{ ...connector, is_enabled: true, live_fetching_enabled: true }]);
    vi.mocked(api.getSourceSubscriptions).mockResolvedValue([{ ...board, live_board_allowed: false }]);
    render(<SourcesView />);
    fireEvent.click(await screen.findByRole('button', { name: 'Configure' }));
    expect(await screen.findByText(/requires operator permission/)).toBeVisible();
    expect(screen.getByRole('button', { name: 'Sync board' })).toBeDisabled();
  });

  it('explains exact operation revocation independently of the board switch', async () => {
    vi.mocked(api.getSources).mockResolvedValue([{ ...connector, is_enabled: true, live_fetching_enabled: true }]);
    vi.mocked(api.getSourceSubscriptions).mockResolvedValue([{
      ...board, capabilities: [{ operation: 'DISCOVER_LIST', principal: 'LOCAL_OPERATOR', channel: 'PUBLIC_API',
        tier: 4, state: 'DISABLED', reason: 'SOURCE_OPERATION_REVOKED', tenant: board.employer_handle }],
    }]);
    render(<SourcesView />);
    fireEvent.click(await screen.findByRole('button', { name: 'Configure' }));
    expect(await screen.findByText('Permission was revoked for this operation.')).toBeVisible();
    expect(screen.getByRole('button', { name: 'Sync board' })).toBeDisabled();
    expect(api.syncSource).not.toHaveBeenCalled();
  });
});
