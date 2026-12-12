import { fireEvent, render, screen } from '@testing-library/react';
import { expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { BrowserApplicationPanel } from '../components/BrowserApplicationPanel';

vi.mock('../api/client', () => ({ api: {
  getBrowserDelivery: vi.fn(), reviewBrowserApplication: vi.fn(), sendBrowserApplication: vi.fn(), cancelTask: vi.fn(),
} }));

it('requires exact form approval and distinguishes a queued request from a receipt', async () => {
  const confirm = vi.fn();
  const queued = { id: 'claim', plan_id: 'packet', task_id: 'task', status: 'QUEUED' as const,
    provider_application_id: null, receipt_sha256: null, error_code: null };
  vi.mocked(api.getBrowserDelivery).mockResolvedValueOnce({ configured: true, delivery: null });
  vi.mocked(api.reviewBrowserApplication).mockResolvedValue({ status: 'PREVIEW', review_token: 'exact-review', form_sha256: 'a'.repeat(64),
    destination: 'http://127.0.0.1:51234/apply', employer: 'Test employer', posting_id: 'posting', disclosure: 'Synthetic test use.',
    fields: [{ name: 'name', label: 'Applicant', source: 'Candidate profile' }],
    name: 'Synthetic Applicant', email: 'applicant@example.test', resume_sha256: '1'.repeat(64), cover_letter_sha256: '2'.repeat(64) });
  vi.mocked(api.sendBrowserApplication).mockResolvedValue(queued);
  render(<BrowserApplicationPanel planId="packet" onStarted={vi.fn()} onSettled={vi.fn()} onConfirmed={confirm} disabled={false} />);
  fireEvent.click(screen.getByRole('button', { name: 'Inspect employer form' }));
  const send = await screen.findByRole('button', { name: 'Send to employer test form' });
  expect(send).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: 'I approve submitting this form with the reviewed packet.' }));
  fireEvent.click(send);
  expect(await screen.findByText('Waiting for the local application worker.')).toBeInTheDocument();
  expect(api.sendBrowserApplication).toHaveBeenCalledTimes(1);
  expect(api.sendBrowserApplication).toHaveBeenCalledWith('packet', 'exact-review');
  expect(confirm).not.toHaveBeenCalled();
  vi.mocked(api.getBrowserDelivery).mockResolvedValueOnce({ configured: true, delivery: {
    ...queued, status: 'CONFIRMED', provider_application_id: 'verified-receipt',
  } });
  fireEvent.click(screen.getByRole('button', { name: 'Refresh browser delivery' }));
  expect(await screen.findByText('The employer test form returned receipt verified-receipt')).toBeInTheDocument();
  expect(confirm).toHaveBeenCalledOnce();
});

it('opens only the supplied assistance link and requires a new form approval after reinspecting', async () => {
  const failed = { id: 'claim', plan_id: 'packet', task_id: 'task', status: 'REJECTED' as const,
    provider_application_id: null, receipt_sha256: null, error_code: 'BROWSER_SESSION_EXPIRED', review_available: true };
  vi.mocked(api.getBrowserDelivery).mockResolvedValue({ configured: true, delivery: failed });
  vi.mocked(api.reviewBrowserApplication).mockResolvedValueOnce({ status: 'ACTION_NEEDED', reason: 'BROWSER_SESSION_EXPIRED',
    action_url: 'http://127.0.0.1:51234/apply?step=assistance' });
  render(<BrowserApplicationPanel planId="packet" onStarted={vi.fn()} onSettled={vi.fn()} onConfirmed={vi.fn()} disabled={false} />);
  fireEvent.click(screen.getByRole('button', { name: 'Inspect employer form' }));
  const link = await screen.findByRole('link', { name: 'Open the employer draft to continue' });
  expect(link).toHaveAttribute('href', 'http://127.0.0.1:51234/apply?step=assistance');
  expect(link).toHaveAttribute('rel', 'noopener noreferrer');
  expect(screen.queryByRole('button', { name: 'Send to employer test form' })).not.toBeInTheDocument();
  vi.mocked(api.reviewBrowserApplication).mockResolvedValueOnce({ status: 'PREVIEW', review_token: 'fresh-review', form_sha256: 'b'.repeat(64),
    destination: 'http://127.0.0.1:51234/apply', employer: 'Test employer', posting_id: 'posting', disclosure: 'Updated test use.',
    fields: [], name: 'Synthetic Applicant', email: 'applicant@example.test', resume_sha256: '1'.repeat(64), cover_letter_sha256: '2'.repeat(64) });
  fireEvent.click(screen.getByRole('button', { name: 'Reinspect employer draft' }));
  expect(await screen.findByRole('button', { name: 'Send to employer test form' })).toBeDisabled();
});
