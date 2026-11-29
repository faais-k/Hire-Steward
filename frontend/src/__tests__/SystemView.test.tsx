import { fireEvent, render, screen, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { SystemView } from '../views/SystemView';

describe('SystemView', () => {
  afterEach(() => vi.unstubAllGlobals());

  it('reports unavailable health when status could not be loaded', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) =>
      url.endsWith('/status') ? new Response(null, { status: 503 }) : Response.json({ tasks: [] }),
    ));

    render(<SystemView />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load System Diagnostics.');
    expect(screen.queryByText('Active')).not.toBeInTheDocument();
    expect(screen.queryByText('Local monolith online')).not.toBeInTheDocument();
  });

  it('reports unavailable evidence storage and shows recovery after refreshing', async () => {
    let writable = false;
    vi.stubGlobal('fetch', vi.fn(async (url: string) =>
      url.endsWith('/status') ? Response.json({
        status: writable ? 'healthy' : 'degraded',
        database: { connected: true },
        storage: { path: '/operator/evidence', writable },
      }) : Response.json({ tasks: [] }),
    ));

    render(<SystemView />);

    const storageCard = within(screen.getByText('Evidence Storage').parentElement!);
    expect(await screen.findByText('Connected')).toBeVisible();
    expect(storageCard.getByText('Unavailable')).toBeVisible();
    expect(storageCard.getByText('Check the evidence folder.')).toBeVisible();

    writable = true;
    fireEvent.click(screen.getByRole('button', { name: 'Refresh Diagnostics' }));

    expect(await storageCard.findByText('Writable')).toBeVisible();
    expect(storageCard.queryByText('Check the evidence folder.')).toBeNull();
  });

  it('shows a failed discovery outcome from a settled queue task', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/status')) return Response.json({ status: 'healthy' });
      return Response.json({ total: 1, limit: 50, offset: 0, tasks: [{
        id: 'task-12345', task_type: 'DISCOVERY_POLL', status: 'COMPLETED',
        attempts_count: 1, max_attempts: 3,
        discovery_outcome: { status: 'FAILED', boards_completed: 0, boards_failed: 2, boards_skipped: 0 },
      }] });
    }));

    render(<SystemView />);

    const row = await screen.findByRole('row', { name: /DISCOVERY_POLL/i });
    expect(within(row).getByText('COMPLETED')).toBeVisible();
    expect(within(row).getByText('Discovery failed')).toBeVisible();
    expect(within(row).getByText('0 completed, 2 failed, 0 skipped')).toBeVisible();
    expect(within(row).getByText('1/3')).toBeVisible();
    expect(within(row).queryByRole('button', { name: 'Retry' })).toBeNull();
  });

  it('shows how many boards are scheduled to continue', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/status')) return Response.json({ status: 'healthy' });
      return Response.json({ total: 1, limit: 50, offset: 0, tasks: [{
        id: 'task-12345', task_type: 'DISCOVERY_POLL', status: 'COMPLETED',
        attempts_count: 1, max_attempts: 3,
        discovery_outcome: { status: 'DEFERRED', boards_deferred: 2 },
      }] });
    }));

    render(<SystemView />);

    const row = await screen.findByRole('row', { name: /DISCOVERY_POLL/i });
    expect(within(row).getByText('Discovery deferred')).toBeVisible();
    expect(within(row).getByText('2 scheduled to continue')).toBeVisible();
  });

  it('reports when the task list cannot be loaded', async () => {
    vi.stubGlobal('fetch', vi.fn(async (url: string) => {
      if (url.endsWith('/status')) return Response.json({ status: 'healthy' });
      return new Response(null, { status: 503 });
    }));

    render(<SystemView />);

    expect(await screen.findByRole('alert')).toHaveTextContent('Could not load background tasks.');
    expect(screen.getByText('Healthy')).toBeVisible();
  });
});
