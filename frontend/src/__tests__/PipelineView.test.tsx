import { act, fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { TrackedApplication, TrackedApplicationDetail } from '../types';
import { PipelineView } from '../views/PipelineView';

vi.mock('../api/client', async (importOriginal) => ({
  ...await importOriginal<typeof import('../api/client')>(),
  api: { getApplication: vi.fn(), updateApplicationDetails: vi.fn() },
}));

const application: TrackedApplication = {
  id: 'application-1',
  job_posting_id: 'job-1',
  status: 'SAVED',
  notes: null,
  applied_at: null,
  created_at: '2026-11-19T10:00:00Z',
  updated_at: '2026-11-19T10:00:00Z',
  version: 3,
  job_title: 'Python Developer',
  follow_up_deadline: '2026-11-25T09:00:00Z',
  next_interview_at: null,
};

const applicationDetail: TrackedApplicationDetail = {
  ...application,
  status_history: [{
    from_status: null,
    to_status: 'SAVED',
    created_at: application.created_at,
    transition_reason: 'Saved to review later',
  }],
};

describe('PipelineView schedule', () => {
  afterEach(() => {
    vi.resetAllMocks();
    vi.useRealTimers();
  });

  it('offers handoff for a reviewed application without a direct Applied shortcut', () => {
    const reviewed = { ...application, status: 'READY_FOR_REVIEW' };
    render(<PipelineView applications={[reviewed]} onTransitionStatus={vi.fn()} onRefresh={vi.fn()} />);

    expect(screen.getByRole('button', { name: /handoff/i })).toBeVisible();
    expect(screen.queryByRole('button', { name: /→ APPLIED/i })).toBeNull();
  });

  it('edits and clears private notes with the current application version', async () => {
    vi.mocked(api.getApplication).mockResolvedValue({ ...applicationDetail, notes: 'Review interview feedback' });
    vi.mocked(api.updateApplicationDetails)
      .mockResolvedValueOnce({ ...applicationDetail, version: 4, notes: 'Schedule a follow-up call' })
      .mockResolvedValueOnce({ ...applicationDetail, version: 5, notes: '' });
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    render(<PipelineView applications={[application]} onTransitionStatus={vi.fn()} onRefresh={onRefresh} />);

    fireEvent.click(screen.getByRole('button', { name: 'Schedule' }));
    const notes = await screen.findByRole('textbox', { name: 'Private notes' });
    expect(notes).toHaveValue('Review interview feedback');
    fireEvent.change(notes, { target: { value: 'Schedule a follow-up call' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    expect(api.updateApplicationDetails).toHaveBeenNthCalledWith(1, application.id, {
      expected_version: 3,
      notes: 'Schedule a follow-up call',
    });
    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1));

    fireEvent.change(notes, { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    expect(api.updateApplicationDetails).toHaveBeenNthCalledWith(2, application.id, {
      expected_version: 4,
      notes: '',
    });
    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(2));
  });

  it('shows follow-up reminders only for due or overdue active applications', () => {
    vi.useFakeTimers({ toFake: ['Date'] });
    vi.setSystemTime(new Date('2026-11-25T10:00'));
    const dueToday = new Date('2026-11-25T13:00').toISOString();
    const past = new Date('2026-11-24T13:00').toISOString();
    const future = new Date('2026-11-26T13:00').toISOString();
    const applications = [
      { ...application, id: 'due', job_title: 'Due today', follow_up_deadline: dueToday },
      { ...application, id: 'late', job_title: 'Overdue', follow_up_deadline: past },
      { ...application, id: 'future', job_title: 'Upcoming', follow_up_deadline: future },
      ...['ARCHIVED', 'REJECTED', 'WITHDRAWN'].map((status) => ({
        ...application, id: status, job_title: `Closed ${status}`, status, follow_up_deadline: past,
      })),
    ];
    render(<PipelineView applications={applications} onTransitionStatus={vi.fn()} onRefresh={vi.fn()} />);

    expect(within(screen.getByRole('row', { name: /^Due today/ }))
      .getByText('Follow-up due today')).toBeVisible();
    expect(within(screen.getByRole('row', { name: /^Overdue/ }))
      .getByText('Follow-up overdue')).toBeVisible();
    expect(screen.getAllByText(/^Follow-up (due today|overdue)$/)).toHaveLength(2);
  });

  it('sets and clears dates with the selected application version', async () => {
    const interviewLocal = '2026-11-26T13:45';
    const interviewUtc = new Date(interviewLocal).toISOString();
    vi.mocked(api.getApplication).mockResolvedValue(applicationDetail);
    vi.mocked(api.updateApplicationDetails).mockResolvedValueOnce({
      ...applicationDetail,
      version: 4,
      follow_up_deadline: null,
      next_interview_at: interviewUtc,
    }).mockResolvedValueOnce({
      ...applicationDetail,
      version: 5,
      follow_up_deadline: null,
      next_interview_at: null,
    });
    const onRefresh = vi.fn().mockResolvedValue(undefined);
    render(<PipelineView applications={[application]} onTransitionStatus={vi.fn()} onRefresh={onRefresh} />);

    fireEvent.click(screen.getByRole('button', { name: 'Schedule' }));
    fireEvent.change(await screen.findByLabelText('Follow-up deadline'), { target: { value: '' } });
    fireEvent.change(screen.getByLabelText('Next interview'), { target: { value: interviewLocal } });
    fireEvent.click(screen.getByRole('button', { name: 'Save schedule' }));

    expect(api.updateApplicationDetails).toHaveBeenNthCalledWith(1, application.id, {
      expected_version: 3,
      follow_up_deadline: null,
      next_interview_at: interviewUtc,
    });
    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(1));

    fireEvent.change(screen.getByLabelText('Next interview'), { target: { value: '' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save schedule' }));
    expect(api.updateApplicationDetails).toHaveBeenNthCalledWith(2, application.id, {
      expected_version: 4,
      next_interview_at: null,
    });
    await waitFor(() => expect(onRefresh).toHaveBeenCalledTimes(2));
  });

  it('renders the selected application’s real audit history when an earlier response arrives late', async () => {
    const secondApplication: TrackedApplication = {
      ...application,
      id: 'application-2',
      job_title: 'Platform Engineer',
      status: 'INTERVIEWING',
    };
    let finishFirstRequest!: (details: TrackedApplicationDetail) => void;
    vi.mocked(api.getApplication)
      .mockReturnValueOnce(new Promise((resolve) => { finishFirstRequest = resolve; }))
      .mockResolvedValueOnce({
        ...secondApplication,
        status_history: [{
          from_status: 'APPLIED',
          to_status: 'INTERVIEWING',
          created_at: secondApplication.created_at,
          transition_reason: 'Interview confirmed by recruiter',
        }],
      });
    render(<PipelineView applications={[application, secondApplication]} onTransitionStatus={vi.fn()} onRefresh={vi.fn()} />);

    const [firstSchedule, secondSchedule] = screen.getAllByRole('button', { name: 'Schedule' });
    fireEvent.click(firstSchedule);
    fireEvent.click(secondSchedule);
    expect(api.getApplication).toHaveBeenNthCalledWith(1, application.id);
    expect(api.getApplication).toHaveBeenNthCalledWith(2, secondApplication.id);
    expect(await screen.findByText('Interview confirmed by recruiter', { exact: false })).toBeVisible();
    expect(screen.getByText('APPLIED → INTERVIEWING')).toBeVisible();

    await act(async () => { finishFirstRequest(applicationDetail); });
    expect(screen.getByRole('heading', { name: secondApplication.job_title! })).toBeVisible();
    expect(screen.getByText('Interview confirmed by recruiter', { exact: false })).toBeVisible();
    expect(screen.queryByText('Saved to review later', { exact: false })).toBeNull();
  });
});
