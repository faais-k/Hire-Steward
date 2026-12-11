import { fireEvent, render, screen, waitFor } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { ManualHandoffModal } from '../components/ManualHandoffModal';

vi.mock('../api/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('../api/client')>(),
  api: {
    getApplication: vi.fn(), getApplicationHandoff: vi.fn(), confirmSubmission: vi.fn(),
    getGmailConnection: vi.fn(async () => ({ state: 'not_configured', error: null })),
    getGmailDelivery: vi.fn(async () => ({ delivery: null })),
    reviewGmailApplication: vi.fn(),
    sendGmailApplication: vi.fn(),
    getLeverDelivery: vi.fn(async () => ({ configured: false, delivery: null })),
    reviewLeverApplication: vi.fn(),
    sendLeverApplication: vi.fn(),
  },
}));

describe('ManualHandoffModal', () => {
  afterEach(() => {
    vi.restoreAllMocks();
    vi.resetAllMocks();
  });

  function loadReviewedPacket(handoffPlanId?: string) {
    vi.mocked(api.getApplicationHandoff).mockResolvedValue({
      application_id: 'app-1',
      application_version: 7,
      handoff_plan_id: handoffPlanId,
      job_title: 'Software Engineer',
      employer_handle: 'employer',
      destination_url: 'https://employer.example.test/jobs/1',
      resume_markdown: '# Reviewed resume',
      cover_letter_markdown: '# Reviewed letter',
      answers: [],
      material_status: handoffPlanId ? 'VERIFIED_APPROVED' : 'REVIEWED_PENDING_APPROVAL',
      review_required: !handoffPlanId,
      unresolved_gates: handoffPlanId ? [] : ['CANDIDATE_PLAN_APPROVAL_REQUIRED'],
      instructions: 'Resolve the listed checks before submitting these materials.',
    });
  }

  it('moves focus into the dialog and restores it after keyboard dismissal', async () => {
    function PipelineHandoff() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button type="button" onClick={() => setOpen(true)}>Open handoff</button>
          {open && <ManualHandoffModal applicationId="app-1" isOpen onClose={() => setOpen(false)} />}
        </>
      );
    }

    loadReviewedPacket();
    render(<PipelineHandoff />);
    const opener = screen.getByRole('button', { name: 'Open handoff' });
    opener.focus();
    fireEvent.click(opener);

    const dialog = screen.getByRole('dialog', { name: /Manual Application Handoff Packet/ });
    expect(screen.getByRole('button', { name: 'Close handoff' })).toHaveFocus();
    await screen.findByText('# Reviewed resume');

    // Browsers dispatch cancel to an open native dialog for Escape.
    fireEvent(dialog, new Event('cancel', { cancelable: true }));
    expect(screen.queryByRole('dialog')).not.toBeInTheDocument();
    expect(opener).toHaveFocus();
  });

  it('binds handoff confirmation to the displayed application version and approved plan', async () => {
    loadReviewedPacket('approved-plan-1');
    render(<ManualHandoffModal applicationId="app-1" isOpen onClose={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: /Confirm Manual Submission/i }));

    expect(api.confirmSubmission).toHaveBeenCalledWith('app-1', expect.objectContaining({
      expected_version: 7,
      handoff_plan_id: 'approved-plan-1',
      resume_markdown: '# Reviewed resume',
    }));
    expect(await screen.findByText(/Manual submission recorded/)).toBeVisible();
  });

  it('removes handoff actions when the validated plan changes while the modal is open', async () => {
    loadReviewedPacket('approved-plan-1');
    const { rerender } = render(<ManualHandoffModal applicationId="app-1" expectedPlanId="approved-plan-1"
      isOpen onClose={() => undefined} />);
    expect(await screen.findByRole('link')).toHaveAttribute('href', 'https://employer.example.test/jobs/1');

    rerender(<ManualHandoffModal applicationId="app-1" expectedPlanId="approved-plan-2"
      isOpen onClose={() => undefined} />);
    expect(await screen.findByRole('alert')).toHaveTextContent(/approved packet has changed/i);
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Copy Resume Markdown|Confirm Manual Submission/i })).not.toBeInTheDocument();
    expect(api.confirmSubmission).not.toHaveBeenCalled();
    expect(api.sendGmailApplication).not.toHaveBeenCalled();
    expect(api.sendLeverApplication).not.toHaveBeenCalled();
  });

  it('records reconciliation without opening a portal or sending the current packet', async () => {
    vi.mocked(api.getApplication).mockResolvedValue({
      id: 'app-1', job_posting_id: 'posting-1', status: 'READY_FOR_REVIEW', version: 7,
      notes: null, applied_at: null, follow_up_deadline: null, next_interview_at: null,
      created_at: '2026-12-04T00:00:00Z', updated_at: '2026-12-04T00:00:00Z', status_history: [],
      submitted_resume_snapshot: null, submitted_cover_letter_snapshot: null,
    });
    render(<ManualHandoffModal applicationId="app-1" reconciliationOnly isOpen onClose={() => undefined} />);
    const record = await screen.findByRole('button', { name: 'Record Past Submission' });
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /copy|Download JSON|send|Lever/i })).not.toBeInTheDocument();
    expect(screen.queryByText('# Reviewed resume')).not.toBeInTheDocument();
    expect(api.getApplication).toHaveBeenCalledWith('app-1');
    expect(api.getApplicationHandoff).not.toHaveBeenCalled();
    expect(api.getGmailDelivery).not.toHaveBeenCalled();
    expect(api.getLeverDelivery).not.toHaveBeenCalled();
    expect(api.confirmSubmission).not.toHaveBeenCalled();
    fireEvent.click(record);

    expect(api.confirmSubmission).toHaveBeenCalledWith('app-1', {
      applied_at: expect.any(String), notes: undefined, expected_version: 7, record_without_materials: true,
    });
    expect(await screen.findByText(/Manual submission recorded/)).toBeVisible();
    expect(api.sendGmailApplication).not.toHaveBeenCalled();
    expect(api.sendLeverApplication).not.toHaveBeenCalled();
  });

  it('keeps the Gmail receipt visible and locks the portal after an explicit send', async () => {
    loadReviewedPacket('approved-plan-1');
    vi.mocked(api.getGmailConnection).mockResolvedValue({ state: 'connected', error: null, send_available: true });
    vi.mocked(api.getGmailDelivery).mockResolvedValue({ delivery: null });
    vi.mocked(api.reviewGmailApplication).mockResolvedValue({
      recipient: 'hiring@example.test', subject: 'Application', body: 'Reviewed letter',
      attachment_name: 'resume.pdf', attachment_sha256: 'a'.repeat(64), message_sha256: 'b'.repeat(64),
    });
    vi.mocked(api.sendGmailApplication).mockResolvedValue({
      plan_id: 'approved-plan-1', status: 'ACCEPTED', provider_message_id: 'receipt-1', error_code: null,
    });
    const refresh = vi.fn();
    render(<ManualHandoffModal applicationId="app-1" expectedPlanId="approved-plan-1"
      isOpen onClose={() => undefined} onDispatchSettled={refresh} />);
    fireEvent.change(await screen.findByLabelText('Application email address'), { target: { value: 'hiring@example.test' } });
    fireEvent.click(screen.getByRole('button', { name: 'Review application email' }));
    expect(await screen.findByLabelText('Reviewed message')).toHaveValue('Reviewed letter');
    expect(screen.getByRole('link')).toBeVisible();
    expect(api.sendGmailApplication).not.toHaveBeenCalled();

    fireEvent.click(screen.getByRole('button', { name: 'Confirm and send application email' }));
    expect(screen.queryByRole('link')).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Confirm Manual Submission' })).not.toBeInTheDocument();
    expect(await screen.findByText('receipt-1')).toBeVisible();
    expect(screen.getByText(/Employer confirmation has not been recorded/)).toBeVisible();
    expect(refresh).toHaveBeenCalledOnce();
  });

  it('offers a distinct historical recording action when no handoff is approved', async () => {
    loadReviewedPacket();
    render(<ManualHandoffModal applicationId="app-1" isOpen onClose={() => undefined} />);
    fireEvent.click(await screen.findByRole('button', { name: 'Record Past Submission' }));

    expect(screen.queryByRole('button', { name: 'Confirm Manual Submission' })).toBeNull();
    expect(api.confirmSubmission).toHaveBeenCalledWith('app-1', expect.objectContaining({
      expected_version: 7,
      record_without_materials: true,
    }));
    const [, confirmation] = vi.mocked(api.confirmSubmission).mock.calls[0];
    expect(confirmation).not.toHaveProperty('handoff_plan_id');
    expect(confirmation).not.toHaveProperty('resume_markdown');
    expect(confirmation).not.toHaveProperty('cover_letter_markdown');
    expect(await screen.findByText(/Manual submission recorded/)).toBeVisible();
  });

  it('refreshes the tracker and removes the manual confirmation after Lever confirms', async () => {
    loadReviewedPacket('approved-plan-1');
    vi.mocked(api.getLeverDelivery).mockResolvedValue({ configured: true, delivery: null });
    vi.mocked(api.reviewLeverApplication).mockResolvedValue({
      site: 'example-employer', posting_id: 'posting-1', applicant_name: 'Candidate Example',
      applicant_email: 'candidate@example.test', cover_letter: '# Reviewed letter',
      resume_pdf_sha256: 'a'.repeat(64), submission_sha256: 'b'.repeat(64),
    });
    vi.mocked(api.sendLeverApplication).mockResolvedValue({
      plan_id: 'approved-plan-1', status: 'CONFIRMED', provider_application_id: 'receipt-1', error_code: null,
    });
    const refresh = vi.fn();
    render(<ManualHandoffModal applicationId="app-1" isOpen onClose={() => undefined} onSubmissionConfirmed={refresh} />);

    fireEvent.click(await screen.findByRole('checkbox', { name: /approve submitting it to Lever/ }));
    fireEvent.click(screen.getByRole('button', { name: 'Submit application to Lever' }));
    expect(await screen.findByText('receipt-1')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Confirm Manual Submission' })).not.toBeInTheDocument();
    expect(refresh).toHaveBeenCalledOnce();
    expect(api.confirmSubmission).not.toHaveBeenCalled();
  });

  it('reopens an uncertain Lever delivery without exposing a new submission action', async () => {
    loadReviewedPacket();
    const packet = await api.getApplicationHandoff('app-1');
    vi.mocked(api.getApplicationHandoff).mockResolvedValue({
      ...packet, lever_dispatch_plan_id: 'archived-plan', unresolved_gates: ['ACTIVE_IN_FLIGHT_SUBMISSION'],
    });
    vi.mocked(api.getLeverDelivery).mockResolvedValue({ configured: true, delivery: {
      plan_id: 'archived-plan', status: 'CONFIRMATION_UNKNOWN', provider_application_id: null,
      error_code: 'LEVER_OUTCOME_UNRECORDED',
    } });
    render(<ManualHandoffModal applicationId="app-1" isOpen onClose={() => undefined} />);

    const refresh = await screen.findByRole('button', { name: 'Refresh Lever delivery' });
    fireEvent.click(refresh);
    await waitFor(() => expect(refresh).toBeEnabled());
    expect(api.getLeverDelivery).toHaveBeenCalledWith('archived-plan');
    expect(api.reviewLeverApplication).not.toHaveBeenCalled();
    expect(api.sendLeverApplication).not.toHaveBeenCalled();
    expect(screen.queryByRole('button', { name: 'Submit application to Lever' })).not.toBeInTheDocument();
  });

  it('reports a denied clipboard write without claiming success', async () => {
    loadReviewedPacket();
    const clipboard = vi.fn().mockRejectedValue(new Error('Denied'));
    vi.stubGlobal('navigator', Object.assign(Object.create(navigator), { clipboard: { writeText: clipboard } }));
    try {
      render(<ManualHandoffModal applicationId="app-1" isOpen onClose={() => undefined} />);
      fireEvent.click(await screen.findByRole('button', { name: /Copy Resume Markdown/i }));
      expect(clipboard).toHaveBeenCalledWith('# Reviewed resume');
      expect(await screen.findByRole('alert')).toHaveTextContent(/Clipboard access failed/);
      expect(screen.queryByRole('button', { name: /Copied/i })).not.toBeInTheDocument();
    } finally {
      vi.unstubAllGlobals();
    }
  });
});
