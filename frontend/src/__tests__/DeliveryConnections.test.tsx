import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { DeliveryConnections } from '../components/DeliveryConnections';
import type { DeliveryConnection } from '../types';

afterEach(() => vi.restoreAllMocks());

const available: DeliveryConnection = {
  provider: 'LEVER', ownership: 'EMPLOYER', operation: 'SUBMIT_APPLICATION', state: 'AVAILABLE', revision: 'a'.repeat(64),
};

it('requires a separate pause confirmation and displays the stored connection state', async () => {
  vi.spyOn(api, 'getDeliveryConnections').mockResolvedValue([available]);
  const update = vi.spyOn(api, 'updateDeliveryConnection').mockResolvedValue({
    ...available, state: 'REVOKED', revision: 'b'.repeat(64),
  });
  render(<DeliveryConnections />);
  fireEvent.click(await screen.findByRole('button', { name: 'Pause Lever delivery' }));
  expect(update).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('button', { name: 'Confirm pause' }));
  expect(await screen.findByText('Delivery paused in this workspace.')).toBeVisible();
  expect(update).toHaveBeenCalledWith(available, false);
  expect(screen.getByRole('button', { name: 'Enable Lever delivery' })).toBeVisible();
});

it('shows a refresh action when access has changed since the panel loaded', async () => {
  vi.spyOn(api, 'getDeliveryConnections')
    .mockResolvedValueOnce([available])
    .mockResolvedValueOnce([{ ...available, state: 'REVOKED', revision: 'b'.repeat(64) }]);
  vi.spyOn(api, 'updateDeliveryConnection').mockRejectedValue(new Error('INTEGRATION_CONNECTION_CHANGED'));
  render(<DeliveryConnections />);
  fireEvent.click(await screen.findByRole('button', { name: 'Pause Lever delivery' }));
  fireEvent.click(screen.getByRole('button', { name: 'Confirm pause' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('Refresh the connection status');
  fireEvent.click(screen.getByRole('button', { name: 'Refresh delivery connections' }));
  expect(await screen.findByRole('button', { name: 'Enable Lever delivery' })).toBeVisible();
});
