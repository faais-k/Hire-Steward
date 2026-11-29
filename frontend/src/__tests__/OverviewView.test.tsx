import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { OverviewView } from '../views/OverviewView';

const overview = <OverviewView
  onNavigate={vi.fn()}
  opportunitiesCount={0}
  pipelineCount={0}
  factsCount={0}
  profileScore={0}
/>;

function json(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), { status });
}

function stubDashboardFetch(getBudget: () => Promise<Response>) {
  vi.stubGlobal('fetch', vi.fn((endpoint: string) => {
    if (endpoint === '/api/v1/ai/status') return getBudget();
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
});
