import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api, ApiError } from '../api/client';
import { LeverApplicationPanel } from '../components/LeverApplicationPanel';

const preview = {
  site: 'example-site', posting_id: 'posting-01', applicant_name: 'Candidate Example',
  applicant_email: 'candidate@example.test', cover_letter: 'Reviewed cover letter',
  resume_pdf_sha256: 'a'.repeat(64), submission_sha256: 'b'.repeat(64),
};

afterEach(() => vi.restoreAllMocks());

it('hides a plan the operator did not authorize even when the workspace is configured', async () => {
  vi.spyOn(api, 'getLeverDelivery').mockResolvedValue({ configured: true, delivery: null });
  const review = vi.spyOn(api, 'reviewLeverApplication').mockRejectedValue(new ApiError(403, 'LEVER_FORM_NOT_AUTHORIZED'));
  const send = vi.spyOn(api, 'sendLeverApplication');

  render(<LeverApplicationPanel planId="plan-01" />);

  await waitFor(() => expect(review).toHaveBeenCalledWith('plan-01'));
  expect(screen.queryByRole('region', { name: 'Lever application' })).not.toBeInTheDocument();
  expect(send).not.toHaveBeenCalled();
});

it('shows the exact reviewed application and requires separate approval before submitting', async () => {
  vi.spyOn(api, 'getLeverDelivery').mockResolvedValue({ configured: true, delivery: null });
  vi.spyOn(api, 'reviewLeverApplication').mockResolvedValue(preview);
  const send = vi.spyOn(api, 'sendLeverApplication').mockResolvedValue({
    plan_id: 'plan-01', status: 'CONFIRMED', provider_application_id: 'lever-receipt-01', error_code: null,
  });
  const confirmed = vi.fn();

  render(<LeverApplicationPanel planId="plan-01" onConfirmed={confirmed} />);

  expect(await screen.findByLabelText('Cover letter')).toHaveValue(preview.cover_letter);
  for (const value of [preview.site, preview.posting_id, preview.applicant_name, preview.applicant_email, preview.resume_pdf_sha256]) {
    expect(screen.getByText(value)).toBeVisible();
  }
  const submit = screen.getByRole('button', { name: 'Submit application to Lever' });
  expect(submit).toBeDisabled();
  expect(send).not.toHaveBeenCalled();
  fireEvent.click(screen.getByRole('checkbox', { name: 'I reviewed this application and approve submitting it to Lever.' }));
  fireEvent.click(submit);
  expect(send).toHaveBeenCalledOnce();
  expect(send).toHaveBeenCalledWith('plan-01', preview.submission_sha256);
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('lever-receipt-01'));
  expect(confirmed).toHaveBeenCalledOnce();
  expect(screen.queryByRole('button', { name: 'Submit application to Lever' })).not.toBeInTheDocument();
});

it('refreshes the durable delivery record after an uncertain response without submitting again', async () => {
  const delivery = vi.spyOn(api, 'getLeverDelivery').mockResolvedValueOnce({ configured: true, delivery: null });
  delivery.mockResolvedValue({ configured: true, delivery: {
    plan_id: 'plan-01', status: 'CONFIRMATION_UNKNOWN', provider_application_id: null, error_code: 'LEVER_OUTCOME_UNRECORDED',
  } });
  vi.spyOn(api, 'reviewLeverApplication').mockResolvedValue(preview);
  const send = vi.spyOn(api, 'sendLeverApplication').mockRejectedValue(new TypeError('Connection reset'));

  render(<LeverApplicationPanel planId="plan-01" />);

  fireEvent.click(await screen.findByRole('checkbox'));
  fireEvent.click(screen.getByRole('button', { name: 'Submit application to Lever' }));
  expect(await screen.findByRole('alert')).toHaveTextContent('could not confirm');
  fireEvent.click(screen.getByRole('button', { name: 'Refresh Lever delivery' }));
  await waitFor(() => expect(screen.getByRole('status')).toHaveTextContent('Lever delivery is uncertain'));
  expect(delivery).toHaveBeenCalledTimes(2);
  expect(send).toHaveBeenCalledOnce();
  expect(screen.queryByRole('button', { name: 'Submit application to Lever' })).not.toBeInTheDocument();
});
