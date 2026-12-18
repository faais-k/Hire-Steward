import { act, fireEvent, render, screen } from '@testing-library/react';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import type { CampaignStatus, TrackedApplication } from '../types';
import { AutopilotView } from '../views/AutopilotView';

afterEach(() => vi.restoreAllMocks());
beforeEach(() => {
  vi.spyOn(api, 'getGmailConnection').mockResolvedValue({ state: 'not_configured', error: null });
});

const initial: CampaignStatus = {
  enabled: false, scheduled: false, revision: 1, candidate_limit: 25,
  updated_at: '2026-12-03T00:00:00Z', candidates: [], latest_run: null, packet_validation: null,
};

const readyCampaign: CampaignStatus = {
  ...initial, enabled: true,
  candidates: [{
    id: 'candidate-01', posting_id: 'job-01', snapshot_id: 'snapshot-01', job_title: 'Fixture engineer',
    stage: 'READY_FOR_REVIEW', reason_code: null, fit_tier: 'STRONG_MATCH', fit_score: 1,
    updated_at: initial.updated_at, task_status: null,
  }],
};

it('requires enabling the local campaign and distinguishes a queued scan from sent applications', async () => {
  const enabled = { ...initial, enabled: true, revision: 2 };
  vi.spyOn(api, 'getCampaign').mockResolvedValueOnce(initial).mockResolvedValue(enabled);
  const update = vi.spyOn(api, 'updateCampaign').mockResolvedValue(enabled);
  const start = vi.spyOn(api, 'startCampaign').mockResolvedValue({ task_id: 'scan-id', created: true });
  render(<AutopilotView active onOpenPreparation={() => {}} />);

  expect(await screen.findByRole('button', { name: 'Queue today’s scan' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Enable local Autopilot' }));
  expect(update).toHaveBeenCalledWith(1, { enabled: true });
  expect(await screen.findByRole('button', { name: 'Stop Autopilot' })).toBeEnabled();
  fireEvent.click(screen.getByRole('button', { name: 'Queue today’s scan' }));
  expect(start).toHaveBeenCalledOnce();
  expect(await screen.findByText(/Scan queued/)).toBeVisible();
  expect(screen.queryByText(/submitted successfully/i)).not.toBeInTheDocument();
});

it('refreshes an in-progress delivery into its persisted Pipeline state', async () => {
  vi.useFakeTimers();
  const queued: CampaignStatus = {
    ...readyCampaign, candidates: [{ ...readyCampaign.candidates[0], delivery_state: 'EXECUTING' }],
  };
  const tracked: CampaignStatus = {
    ...readyCampaign, candidates: [{ ...readyCampaign.candidates[0], delivery_state: 'TRACKING' }],
  };
  vi.spyOn(api, 'getCampaign').mockResolvedValueOnce(queued).mockResolvedValue(tracked);
  const openPipeline = vi.fn();
  try {
    render(<AutopilotView active onOpenPreparation={() => {}} onOpenPipeline={openPipeline} />);
    await act(async () => {});
    expect(screen.getByText('Approved delivery in progress')).toBeVisible();
    await act(async () => { await vi.advanceTimersByTimeAsync(4000); });
    expect(screen.getByText('Application in Pipeline')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Open Pipeline' }));
    expect(openPipeline).toHaveBeenCalledOnce();
  } finally {
    vi.useRealTimers();
  }
});

it('shows a review-only draft and opens Preparation for the exact posting', async () => {
  vi.spyOn(api, 'getCampaign').mockResolvedValue({
    ...initial, enabled: true,
    candidates: [{
      id: 'candidate-01', posting_id: 'job-01', snapshot_id: 'snapshot-01', job_title: 'Fixture engineer',
      stage: 'READY_FOR_REVIEW', reason_code: null, fit_tier: 'STRONG_MATCH', fit_score: 1,
      updated_at: initial.updated_at, task_status: null,
    }],
  });
  const read = vi.spyOn(api, 'getCampaignDraft').mockResolvedValue({
    candidate_id: 'candidate-01', posting_id: 'job-01', snapshot_id: 'snapshot-01', review_state: 'UNREVIEWED',
    resume_markdown: 'Verified fixture skill', cover_letter_markdown: 'Fixture cover letter', fact_hashes: {},
  });
  const prepare = vi.fn();
  render(<AutopilotView active onOpenPreparation={prepare} />);
  fireEvent.click(await screen.findByRole('button', { name: 'Read local draft' }));
  expect(read).toHaveBeenCalledWith('candidate-01');
  expect(await screen.findByRole('heading', { name: 'Unreviewed materials' })).toBeVisible();
  expect(screen.getByLabelText('Resume')).toHaveValue('Verified fixture skill');
  fireEvent.click(screen.getByRole('button', { name: 'Open Preparation' }));
  expect(prepare).toHaveBeenCalledWith(expect.objectContaining({ posting_id: 'job-01', candidate_id: 'candidate-01' }));
});

it('refreshes the queue phase after requesting a scan', async () => {
  const enabled = { ...initial, enabled: true };
  const queued = {
    ...enabled,
    latest_run: { task_id: 'poll-id', status: 'PENDING', phase: 'APPROVED_BOARD_POLL' as const, outcome: null },
  };
  vi.spyOn(api, 'getCampaign').mockResolvedValueOnce(enabled).mockResolvedValue(queued);
  vi.spyOn(api, 'startCampaign').mockResolvedValue({ task_id: 'poll-id', created: true });
  render(<AutopilotView active onOpenPreparation={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Queue today’s scan' }));
  expect(await screen.findByText('Latest approved-board poll pending.')).toBeVisible();
});

it('shows an action-needed result from checking the exact linked packet', async () => {
  const results: CampaignStatus = {
    ...initial, enabled: true,
    candidates: [{
      id: 'candidate-01', posting_id: 'job-01', snapshot_id: 'snapshot-01', job_title: 'Fixture engineer',
      stage: 'READY_FOR_REVIEW', reason_code: null, fit_tier: 'STRONG_MATCH', fit_score: 1,
      updated_at: initial.updated_at, task_status: null,
    }],
  };
  const checked = {
    ...results,
    packet_validation: {
      candidate_id: 'candidate-01', plan_id: 'plan-01', packet_sha256: null,
      state: 'ACTION_NEEDED' as const, reason_code: 'CANDIDATE_PLAN_APPROVAL_REQUIRED',
      application_id: 'app-1', application_status: 'READY_FOR_REVIEW', dispatches: [],
    },
  };
  const get = vi.spyOn(api, 'getCampaign').mockResolvedValueOnce(results).mockResolvedValue(checked);
  render(<AutopilotView active onOpenPreparation={() => {}} />);

  fireEvent.click(await screen.findByRole('button', { name: 'Validate frozen packet' }));
  expect(get).toHaveBeenLastCalledWith('candidate-01');
  expect(await screen.findByText('Action needed. Approve the exact reviewed packet in Preparation.')).toBeVisible();
  expect(screen.queryByText('The exact frozen packet passed current local checks.')).not.toBeInTheDocument();
});

it.each(['VALIDATED', 'ACTION_NEEDED'] as const)('opens the exact approved handoff from Autopilot in %s', async state => {
  vi.spyOn(api, 'getCampaign').mockResolvedValue({
    ...readyCampaign,
    packet_validation: {
      candidate_id: 'candidate-01', plan_id: 'plan-01', packet_sha256: 'a'.repeat(64),
      state, reason_code: state === 'ACTION_NEEDED' ? 'GMAIL_CONNECTION_REQUIRED' : null,
      application_id: 'app-1', application_status: 'READY_FOR_REVIEW', dispatches: [],
    },
  });
  const handoff = vi.spyOn(api, 'getApplicationHandoff').mockResolvedValue({
    application_id: 'app-1', application_version: 7, handoff_plan_id: 'plan-01',
    job_title: 'Fixture engineer', employer_handle: 'employer', destination_url: 'https://example.test/job/1',
    resume_markdown: '# Approved résumé', cover_letter_markdown: '', answers: [],
    material_status: 'VERIFIED_APPROVED', review_required: false, unresolved_gates: [],
  });
  vi.spyOn(api, 'getGmailDelivery').mockResolvedValue({ delivery: null });
  vi.spyOn(api, 'getLeverDelivery').mockResolvedValue({ configured: false, delivery: null });
  const sendGmail = vi.spyOn(api, 'sendGmailApplication');
  const sendLever = vi.spyOn(api, 'sendLeverApplication');
  const createDraft = vi.spyOn(api, 'createGmailDraft');
  render(<AutopilotView active onOpenPreparation={() => {}} />);

  const opener = await screen.findByRole('button', { name: 'Open approved handoff' });
  if (state === 'ACTION_NEEDED') expect(screen.getByText(/published application address/)).toBeVisible();
  expect(handoff).not.toHaveBeenCalled();
  fireEvent.click(opener);
  expect(await screen.findByText('# Approved résumé')).toBeVisible();
  expect(handoff).toHaveBeenCalledWith('app-1');
  expect(sendGmail).not.toHaveBeenCalled();
  expect(sendLever).not.toHaveBeenCalled();
  expect(createDraft).not.toHaveBeenCalled();
});

it('shows durable Gmail acceptance and refreshes tracking after historical confirmation', async () => {
  const delivery: NonNullable<CampaignStatus['packet_validation']> = {
    candidate_id: 'candidate-01', plan_id: 'plan-01', packet_sha256: null,
    state: 'RECONCILE', reason_code: null, application_id: 'app-1', application_status: 'READY_FOR_REVIEW',
    dispatches: [{ channel: 'GMAIL', status: 'ACCEPTED', plan_id: 'plan-01', provider_id: 'message-1' }],
  };
  const reconciliation = { ...readyCampaign, packet_validation: delivery };
  const campaign = vi.spyOn(api, 'getCampaign').mockResolvedValueOnce(reconciliation)
    .mockResolvedValueOnce(reconciliation).mockResolvedValue({
      ...readyCampaign, packet_validation: { ...delivery, state: 'TRACKING', application_status: 'APPLIED' },
    });
  const handoff = vi.spyOn(api, 'getApplicationHandoff').mockRejectedValue(new Error('APPLICATION_MATERIALS_INCOMPLETE'));
  const details = vi.spyOn(api, 'getApplication').mockResolvedValue({
    id: 'app-1', version: 7, status: 'READY_FOR_REVIEW', applied_at: null,
    job_posting_id: 'job-01', notes: null, follow_up_deadline: null, next_interview_at: null,
    status_history: [], created_at: initial.updated_at, updated_at: initial.updated_at,
    submitted_resume_snapshot: null, submitted_cover_letter_snapshot: null,
  });
  const confirm = vi.spyOn(api, 'confirmSubmission').mockResolvedValue({} as TrackedApplication);
  const openPipeline = vi.fn();
  const updatePipeline = vi.fn();
  render(<AutopilotView active onOpenPreparation={() => {}}
    onOpenPipeline={openPipeline} onApplicationChanged={updatePipeline} />);

  expect(await screen.findByText(/Employer confirmation has not been recorded/)).toBeVisible();
  expect(screen.getByText('message-1')).toBeVisible();
  expect(screen.queryByRole('button', { name: 'Open approved handoff' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Reconcile outcome' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Record Past Submission' }));

  expect(details).toHaveBeenCalledWith('app-1');
  expect(handoff).not.toHaveBeenCalled();
  expect(confirm).toHaveBeenCalledWith('app-1', expect.objectContaining({ record_without_materials: true }));
  expect(await screen.findByText('Application tracked as applied.')).toBeVisible();
  expect(updatePipeline).toHaveBeenCalledOnce();
  expect(campaign).toHaveBeenLastCalledWith('candidate-01');
  await act(async () => { fireEvent.click(screen.getByRole('button', { name: 'Close handoff' })); });
  fireEvent.click(screen.getByRole('button', { name: 'Open Pipeline' }));
  expect(openPipeline).toHaveBeenCalledOnce();
});
