import { cloneElement } from 'react';
import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { OverviewView } from '../views/OverviewView';
import { ActivityView } from '../views/ActivityView';

const overview = <OverviewView
  active
  onNavigate={vi.fn()}
  opportunitiesCount={0}
  pipelineCount={0}
  factsCount={0}
  verifiedFactsCount={0}
  profileScore={0}
/>;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function stubDashboardFetch(
  getBudget: () => Promise<Response>,
  getStatus = () => Promise.resolve(json({ queue: { counts_available: true, pending: 0 } })),
) {
  vi.stubGlobal('fetch', vi.fn((endpoint: string) => {
    if (endpoint === '/api/v1/ai/status') return getBudget();
    if (endpoint === '/api/v1/system/status') return getStatus();
    if (endpoint.startsWith('/api/v1/system/activity')) return Promise.resolve(json([]));
    throw new Error(`Unexpected request ${endpoint}`);
  }));
}

describe('Overview budget', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('displays the reported budget and configured mode after loading, then refreshes them', async () => {
    let finishLoading!: (response: Response) => void;
    const pending = new Promise<Response>((resolve) => { finishLoading = resolve; });
    const getBudget = vi.fn()
      .mockReturnValueOnce(pending)
      .mockResolvedValueOnce(json({
        active_mode: 'OFFLINE_MOCK', budget_cap_usd: 0, remaining_budget_usd: 0,
      }));
    stubDashboardFetch(getBudget);

    render(overview);
    expect(screen.getByText('Loading budget…')).toBeVisible();
    expect(screen.queryByText('$5.00')).toBeNull();

    finishLoading(json({
      active_mode: 'ANTHROPIC', budget_cap_usd: 12, remaining_budget_usd: 10.75,
    }));
    expect(await screen.findByText('$10.75')).toBeVisible();
    expect(screen.getByText('Cap: $12.00 · Configured mode: ANTHROPIC')).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Refresh' }));
    expect(await screen.findByText('$0.00')).toBeVisible();
    expect(screen.getByText('Cap: $0.00 · Configured mode: OFFLINE_MOCK')).toBeVisible();
  });

  it('shows unavailable when the budget request fails', async () => {
    stubDashboardFetch(() => Promise.resolve(json({ detail: 'Unavailable' }, 503)));

    render(overview);

    expect(await screen.findByText('Budget unavailable')).toBeVisible();
    expect(screen.queryByText('$5.00')).toBeNull();
    expect(screen.queryByText(/Configured mode:/)).toBeNull();
  });

  it('refreshes worker status on return and distinguishes unavailable queue counts', async () => {
    const getStatus = vi.fn()
      .mockResolvedValueOnce(json({ worker: { status: 'ACTIVE' }, queue: { counts_available: true, pending: 4 } }))
      .mockResolvedValueOnce(json({ worker: { status: 'PAUSED' }, queue: { counts_available: false, pending: 0 } }));
    stubDashboardFetch(() => Promise.resolve(json({})), getStatus);
    const { rerender } = render(overview);
    const services = within(screen.getByRole('region', { name: 'Agent activity' }));
    expect(await services.findByText('active')).toBeVisible();
    expect(services.getByText('4')).toBeVisible();

    rerender(cloneElement(overview, { active: false }));
    rerender(overview);
    expect(await services.findByText('paused')).toBeVisible();
    expect(services.queryByText('0')).not.toBeInTheDocument();
  });
});

describe('Activity wire contract', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('uses event titles and timestamps from the system API in both views', async () => {
    const events = [
      { id: 1, type: 'APPLICATION_STATUS_CHANGE', title: 'Application reviewed', detail: 'Local review recorded.', timestamp: '2026-12-01T01:30:00Z' },
      { id: 'a2', type: 'DOCUMENT_INGESTED', title: 'Document saved', detail: '', timestamp: null },
    ];
    vi.stubGlobal('fetch', vi.fn((endpoint: string) => Promise.resolve(json(
      endpoint.startsWith('/api/v1/system/activity') ? events : {},
    ))));
    const { container, unmount } = render(overview);
    expect(await screen.findByText('Application reviewed')).toBeVisible();
    expect(screen.getByText('Time unavailable')).toBeVisible();
    expect(container.querySelector('time')).toHaveAttribute('datetime', '2026-12-01T01:30:00.000Z');
    unmount();

    render(<ActivityView />);
    expect(await screen.findByText('Local review recorded.')).toBeVisible();
    fireEvent.change(screen.getByRole('combobox', { name: 'Filter activity by event type' }), {
      target: { value: 'DOCUMENT_INGESTED' },
    });
    expect(screen.queryByText('Application reviewed')).not.toBeInTheDocument();
    expect(screen.getByText('Document saved')).toBeVisible();
  });

  it('distinguishes a failed request from an empty activity feed', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(json({ detail: 'Unavailable' }, 503)));
    render(<ActivityView />);
    expect(await screen.findByRole('alert')).toHaveTextContent('Activity is unavailable.');
    expect(screen.queryByText('No activity yet')).not.toBeInTheDocument();
  });
});
