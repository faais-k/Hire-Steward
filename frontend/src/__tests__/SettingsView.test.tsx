import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { SettingsView } from '../views/SettingsView';

describe('Settings persistence feedback', () => {
  beforeEach(() => { vi.spyOn(api, 'getDeliveryConnections').mockResolvedValue([]); });
  afterEach(() => { vi.restoreAllMocks(); });

  it('keeps the daily cap unlimited and submits both monthly floors together', async () => {
    const saved = {
      application_cooldown_days: 14, daily_submission_cap: null, daily_application_cap: null,
      remote_compensation_floor_inr_monthly: '25000.00', onsite_hybrid_compensation_floor_inr_monthly: '30000.00',
    };
    const load = vi.spyOn(api, 'getSettings').mockResolvedValue(saved);
    const save = vi.spyOn(api, 'updateSettings').mockResolvedValue(saved);
    try {
      render(<SettingsView />);
      const floor = await screen.findByRole('textbox', { name: 'Remote minimum (INR/month)' });
      expect(floor).toHaveValue('25000.00');
      expect(screen.getByRole('spinbutton', { name: 'Daily Submission Cap' })).toHaveValue(null);
      fireEvent.change(floor, { target: { value: '26000.00' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Policy Changes' }));
      expect(await screen.findByText('All policy and search settings saved successfully.')).toBeVisible();
      expect(save).toHaveBeenCalledWith(expect.objectContaining({
        daily_application_cap: null, remote_compensation_floor_inr_monthly: '26000.00',
        onsite_hybrid_compensation_floor_inr_monthly: '30000.00',
      }));
      expect(save.mock.calls[0][0]).not.toHaveProperty('minimum_compensation');
    } finally {
      load.mockRestore();
      save.mockRestore();
    }
  });

  it('shows loading and retry, then preserves the saved empty targeting scope', async () => {
    const saved = {
      target_roles: [], target_locations: [], workplace_arrangements: [],
      application_cooldown_days: 730, same_company_cooldown_days: 730, daily_submission_cap: 5,
    };
    const load = vi.spyOn(api, 'getSettings')
      .mockRejectedValueOnce(new Error('Unavailable'))
      .mockResolvedValueOnce(saved);
    const save = vi.spyOn(api, 'updateSettings').mockResolvedValue({ ...saved, same_company_cooldown_days: 30 });
    try {
      render(<SettingsView />);
      expect(screen.getByText('Loading saved settings…')).toBeVisible();
      expect(screen.queryByRole('button', { name: 'Saved' })).not.toBeInTheDocument();
      expect(await screen.findByRole('alert')).toHaveTextContent('Could not load saved settings.');
      fireEvent.click(screen.getByRole('button', { name: 'Retry' }));

      const cooldown = await screen.findByRole('spinbutton', { name: 'Employer Application Cooldown (Days)' });
      expect(cooldown).toHaveValue(730);
      expect(screen.queryByRole('button', { name: /Remove AI Engineer/i })).not.toBeInTheDocument();
      fireEvent.change(cooldown, { target: { value: '30' } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Policy Changes' }));
      expect(await screen.findByText('All policy and search settings saved successfully.')).toBeVisible();
      expect(save).toHaveBeenCalledWith(expect.objectContaining({
        target_roles: [], target_locations: [], workplace_arrangements: [], same_company_cooldown_days: 30,
      }));
    } finally {
      load.mockRestore();
      save.mockRestore();
    }
  });
});
