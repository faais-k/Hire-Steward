import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { GmailApplicationPanel } from '../components/GmailApplicationPanel';

afterEach(() => { vi.restoreAllMocks(); });

it('requires confirmation of the exact reviewed email and keeps unknown delivery out of Applied', async () => {
  vi.spyOn(api, 'getGmailConnection').mockResolvedValue({ state: 'connected', error: null, send_available: true });
  vi.spyOn(api, 'getGmailDelivery').mockResolvedValue({ delivery: null });
  const preview = {
    recipient: 'hiring@example.test', subject: 'Application for Test Role', body: 'Reviewed letter',
    attachment_name: 'resume.docx', attachment_sha256: 'a'.repeat(64), message_sha256: 'b'.repeat(64),
  };
  const review = vi.spyOn(api, 'reviewGmailApplication').mockResolvedValue(preview);
  const send = vi.spyOn(api, 'sendGmailApplication').mockResolvedValue({
    plan_id: 'plan-01', status: 'CONFIRMATION_UNKNOWN', provider_message_id: null, error_code: 'GMAIL_SEND_OUTCOME_UNKNOWN',
  });
  render(<GmailApplicationPanel planId="plan-01" />);
  fireEvent.change(await screen.findByLabelText('Application email address'), { target: { value: preview.recipient } });
  fireEvent.click(screen.getByRole('button', { name: 'Review application email' }));
  expect(review).toHaveBeenCalledWith('plan-01', preview.recipient);
  expect(send).not.toHaveBeenCalled();
  expect(await screen.findByLabelText('Reviewed message')).toHaveValue(preview.body);
  fireEvent.click(screen.getByRole('button', { name: 'Confirm and send application email' }));
  expect(send).toHaveBeenCalledWith('plan-01', preview);
  expect(await screen.findByRole('status')).toHaveTextContent('Gmail delivery is uncertain');
  expect(screen.queryByRole('button', { name: /send application email/ })).not.toBeInTheDocument();
});
