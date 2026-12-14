import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { StandingLeverPanel } from '../components/StandingLeverPanel';

afterEach(() => vi.restoreAllMocks());

it('requires explicit disclosure consent and uses the current grant revision for pause', async () => {
  const row = {
    id: 'authority', site: 'fixture-site', state: 'ACTIVE' as const, revision: 1,
    daily_cap: 5, minimum_fit: 0.8, used_today: 0, expires_at: '2099-01-01T00:00:00Z',
  };
  const status = vi.spyOn(api, 'getStandingLever').mockResolvedValue({
    enabled: true, configured: true, authorities: [],
  });
  const configure = vi.spyOn(api, 'configureStandingLever').mockImplementation(async () => {
    status.mockResolvedValue({ enabled: true, configured: true, authorities: [row] });
    return row;
  });
  const pause = vi.spyOn(api, 'changeStandingLever').mockImplementation(async () => {
    const paused = { ...row, state: 'PAUSED' as const, revision: 2 };
    status.mockResolvedValue({ enabled: true, configured: true, authorities: [paused] });
    return paused;
  });
  render(<StandingLeverPanel />);
  fireEvent.click(screen.getByText('Standing authorization for Lever'));
  const site = await screen.findByLabelText('Approved Lever site');
  fireEvent.change(site, { target: { value: 'fixture-site' } });
  const button = screen.getByRole('button', { name: 'Save standing authorization' });
  expect(button).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: /authorize these disclosures/i }));
  expect(button).toBeEnabled();
  fireEvent.change(screen.getByLabelText('Daily limit'), { target: { value: '3' } });
  expect(button).toBeDisabled();
  fireEvent.change(screen.getByLabelText('Daily limit'), { target: { value: '5' } });
  fireEvent.click(screen.getByRole('checkbox', { name: /authorize these disclosures/i }));
  fireEvent.click(button);
  fireEvent.click(await screen.findByRole('button', { name: 'Pause authorization' }));
  expect(await screen.findByRole('button', { name: 'Resume authorization' })).toBeVisible();
  expect(configure).toHaveBeenCalledWith({
    site: 'fixture-site', expected_revision: 0, daily_cap: 5, minimum_fit: 0.8, days: 7,
  });
  expect(pause).toHaveBeenCalledWith(row, 'PAUSED');
});
