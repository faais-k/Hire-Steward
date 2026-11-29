import { fireEvent, render, screen } from '@testing-library/react';
import { useState } from 'react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { ManualHandoffModal } from '../components/ManualHandoffModal';

vi.mock('../api/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('../api/client')>(),
  api: { getApplicationHandoff: vi.fn(), confirmSubmission: vi.fn() },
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
