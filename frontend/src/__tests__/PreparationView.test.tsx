import { describe, it, expect, vi, beforeEach } from 'vitest';
import { act, render, screen, fireEvent, waitFor } from '@testing-library/react';
import { parseActionError, PreparationView } from '../views/PreparationView';
import { api, ApiError } from '../api/client';
import type { JobPosting } from '../types';

const mockJobs: JobPosting[] = [
  {
    id: 'job-101',
    title: 'Senior Distributed Systems Engineer',
    employer_name: 'CloudScale Inc',
    location: 'Remote',
    workplace_type: 'remote',
    employment_type: 'Full-time',
    description_text: 'Build resilient distributed backends with strict safety gates.',
    salary_min: 150000,
    salary_max: 200000,
    salary_currency: 'USD',
    url: 'https://example.com/jobs/101',
    observed_at: '2026-11-10T12:00:00Z',
    match_score: 0.95,
    match_tier: 'Top Match',
  },
];

const frozenMaterials = {
  resume_markdown: '# Frozen Resume',
  cover_letter_markdown: '# Frozen Cover Letter',
  answers: [{ question: 'What did you build?', answer: 'A resilient task queue.', category: 'technical' }],
};

function mockPacketReview() {
  return vi.spyOn(api, 'reviewSubmissionPlan').mockResolvedValueOnce({
    review_state: 'USER_REVIEWED', approval_state: 'REVIEW_REQUIRED', packet_hash: 'e'.repeat(64),
  });
}

async function recordPacketReview() {
  fireEvent.click(await screen.findByRole('button', { name: 'Record Packet Review' }));
  expect(await screen.findByText('REVIEWED')).toBeVisible();
}

describe('PreparationView Fail-Closed Error Handling & Safety Tests', () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  it('surfaces a possible duplicate from the job detail without creating an application', async () => {
    vi.spyOn(api, 'getJob').mockResolvedValue({
      job_identity: { state: 'POSSIBLE', canonical_job_id: 'observation-01', reason: 'REVIEW_ORIGINAL_POSTING' },
      capabilities: [],
      snapshot: { description_plain: null, canonical_url: null },
      assessment: {
        qualification_gaps: [], uncertainties: [], required_evaluations: [], preferred_evaluations: [], structural_evaluations: [],
      },
    });
    const create = vi.spyOn(api, 'createApplication');
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);
    fireEvent.click(screen.getByRole('button', { name: 'Show source and channel details' }));
    expect(await screen.findByText('Possible duplicate — review the original posting.')).toBeVisible();
    expect(create).not.toHaveBeenCalled();
  });

  it('reports disabled simulation as a policy block', () => {
    const error = parseActionError(
      new ApiError(422, 'SIMULATION_DISABLED: Dry-run simulation is disabled in Settings.'),
      'simulate',
      vi.fn(),
    );
    expect(error.category).toBe('POLICY_BLOCKED');
    expect(error.message).toContain('disabled in Settings');
  });

  it('loads the selected employer form only on request and leaves required consent for review', async () => {
    const form = {
      posting_id: 'job-101', snapshot_id: 'snapshot-01', observed_at: '2026-12-03T08:00:00Z',
      review_required: true, data_consent_review_required: true, form_sha256: 'f'.repeat(64), revision: 1,
      writable_questions: [1], status: 'NEEDS_ACTION' as const,
      questions: [{ label: 'Work authorization', required: true, category: 'COMPLIANCE', review_required: true,
        fields: [{ name: 'question_1', kind: 'multi_value_single_select', options: ['Yes', 'No'] }] },
      { label: 'Which time zone do you usually work in?', required: true, category: 'CUSTOM', review_required: true,
        fields: [{ name: 'question_2', kind: 'multi_value_single_select', options: ['Pacific', 'Eastern'] }] }],
    } satisfies Awaited<ReturnType<typeof api.loadGreenhouseApplicationQuestions>>;
    const list = vi.spyOn(api, 'loadGreenhouseApplicationQuestions').mockResolvedValue(form);
    const save = vi.spyOn(api, 'saveGreenhouseQuestion').mockResolvedValue({ ...form, revision: 2, answers: { '1': 'Pacific' } });
    render(<PreparationView jobs={[{ ...mockJobs[0], source_name: 'greenhouse' }]} selectedJobId="job-101" onSelectJob={() => {}} />);
    expect(list).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole('button', { name: 'Load employer questions' }));
    expect(list).toHaveBeenCalledWith('job-101');
    expect(await screen.findByText('Work authorization')).toBeVisible();
    expect(screen.getByText(/data consent terms separately/)).toBeVisible();
    fireEvent.change(screen.getByRole('combobox', { name: 'Your answer for this posting' }), { target: { value: 'Pacific' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save answer locally' }));
    expect(await screen.findByText(/Saved for this posting/)).toBeVisible();
    expect(save).toHaveBeenCalledWith('job-101', { form_sha256: form.form_sha256, revision: 1, index: 1, answer: 'Pacific' });
  });

  it('opening handoff for an untracked job never creates an application', async () => {
    vi.spyOn(api, 'getApplications').mockResolvedValueOnce([]);
    const create = vi.spyOn(api, 'createApplication');
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);

    fireEvent.click(screen.getByRole('button', { name: 'Open manual handoff' }));

    expect(await screen.findByText(/Track this opportunity and approve/)).toBeVisible();
    expect(create).not.toHaveBeenCalled();
  });

  it('preserves the edited draft when generation has insufficient evidence', async () => {
    vi.spyOn(api, 'generateTailoredDraft').mockResolvedValueOnce({
      tailored_resume: '',
      tailored_cover_letter: '',
      grounded_claims: [],
      has_sufficient_evidence: false,
    });
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);
    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# My reviewed resume' } });
    fireEvent.click(document.getElementById('prep-generate-btn')!);
    expect(await screen.findByText('Insufficient Candidate Evidence')).toBeVisible();
    expect(resumeEditor.value).toBe('# My reviewed resume');
    expect(screen.queryByText(/successfully generated/)).not.toBeInTheDocument();
  });

  it('reloads an automatically frozen packet and leaves approval to its separate action', async () => {
    const review = mockPacketReview();
    const freeze = vi.spyOn(api, 'createSubmissionPlan');
    const approve = vi.spyOn(api, 'approveSubmissionPlan');
    const handled = vi.fn();
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}}
      onCampaignDraftHandled={handled} campaignDraft={{
        candidate_id: 'candidate-01', posting_id: 'job-101', snapshot_id: 'snapshot-01',
        review_state: 'UNREVIEWED', resume_markdown: '# Frozen campaign resume',
        cover_letter_markdown: '# Frozen campaign letter', fact_hashes: {},
        frozen_packet: { plan_id: 'campaign-plan', packet_hash: 'b'.repeat(64), review_state: 'UNREVIEWED' },
      }} />);

    fireEvent.click(screen.getByRole('button', { name: 'Load frozen Autopilot packet' }));
    expect(screen.getByDisplayValue('# Frozen campaign resume')).toBeVisible();
    expect(screen.getByDisplayValue('# Frozen campaign letter')).toBeVisible();
    expect(handled).toHaveBeenCalledOnce();
    expect(freeze).not.toHaveBeenCalled();
    expect(approve).not.toHaveBeenCalled();
    await recordPacketReview();
    expect(review).toHaveBeenCalledWith('campaign-plan', 'b'.repeat(64));
    expect(approve).not.toHaveBeenCalled();
  });

  it('labels a completed Ollama-assisted draft accurately', async () => {
    vi.spyOn(api, 'generateTailoredDraft').mockResolvedValueOnce({
      tailored_resume: '# Verified Python experience',
      tailored_cover_letter: 'Dear hiring team',
      grounded_claims: [],
      generation_mode: 'OLLAMA',
      has_sufficient_evidence: true,
    });
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);
    fireEvent.click(document.getElementById('prep-generate-btn')!);
    expect(await screen.findByText(/Ollama selected verified evidence/)).toBeVisible();
  });

  it('requires an explicit confirmation after showing the Groq cost estimate', async () => {
    vi.spyOn(api, 'getAiStatus').mockResolvedValue({
      hosted_drafting_available: true,
      hosted_draft_consent_version: 'groq-public-requirements-v1',
      provider_mode: 'offline', anthropic_configured: false, openai_configured: false,
      paid_ai_enabled: false, budget_cap_usd: 2, committed_spend_usd: 0,
    });
    const reserve = vi.spyOn(api, 'approveHostedDraft').mockResolvedValueOnce({
      approved: true, reservation_token: 'one-time', estimated_cost_usd: 0.00042,
    });
    const generate = vi.spyOn(api, 'generateTailoredDraft').mockRejectedValueOnce(new TypeError('Failed to fetch'));
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);

    fireEvent.click(await screen.findByRole('button', { name: 'Review Groq request' }));
    expect(reserve).toHaveBeenCalledWith('job-101', 'groq-public-requirements-v1');
    expect(generate).not.toHaveBeenCalled();
    expect(await screen.findByText(/\$0\.00042/)).toBeVisible();

    fireEvent.click(screen.getByRole('button', { name: 'Send one Groq request' }));
    expect(generate).toHaveBeenCalledWith('job-101', 'one-time');
    expect(await screen.findByRole('alert')).toBeVisible();
    expect(screen.queryByRole('button', { name: 'Retry Action' })).not.toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Send one Groq request' })).not.toBeInTheDocument();
  });

  it('retains generated evidence when the candidate edits and freezes the draft', async () => {
    vi.spyOn(api, 'generateTailoredDraft').mockResolvedValueOnce({
      tailored_resume: '# Generated resume',
      tailored_cover_letter: 'Dear hiring team',
      draft_evidence_token: 'signed-evidence',
      grounded_claims: [],
    });
    const freeze = vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials,
      plan_id: 'generated-plan',
      plan_hash: 'a'.repeat(64),
      message: 'Frozen',
      is_compensation_eligible: false,
      is_cooldown_clear: true,
    });
    render(<PreparationView jobs={mockJobs} selectedJobId="job-101" onSelectJob={() => {}} />);
    fireEvent.click(document.getElementById('prep-generate-btn')!);
    const resume = await screen.findByDisplayValue('# Generated resume');
    fireEvent.change(resume, { target: { value: '# Edited resume' } });
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => expect(freeze).toHaveBeenCalledWith({
      job_posting_id: 'job-101',
      resume_text: '# Edited resume',
      cover_letter_text: 'Dear hiring team',
      draft_evidence_token: 'signed-evidence',
    }));
  });

  it('preserves current editors until an Autopilot draft is explicitly loaded and bound to the plan', async () => {
    const freeze = vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials, plan_id: 'autopilot-plan', plan_hash: 'a'.repeat(64), message: 'Frozen',
      is_compensation_eligible: true, is_cooldown_clear: true,
    });
    const draft = {
      candidate_id: 'local-candidate', posting_id: 'job-101', snapshot_id: 'snapshot-01',
      review_state: 'UNREVIEWED' as const, resume_markdown: '# Autopilot resume',
      cover_letter_markdown: 'Dear hiring team', fact_hashes: {},
    };
    const props = { jobs: mockJobs, selectedJobId: 'job-101', onSelectJob: vi.fn() };
    const { rerender } = render(<PreparationView {...props} />);
    const editor = document.getElementById('prep-resume-editor')!;
    fireEvent.change(editor, { target: { value: '# Existing edits' } });
    rerender(<PreparationView {...props} campaignDraft={draft} />);
    expect(editor).toHaveValue('# Existing edits');
    fireEvent.click(screen.getByRole('button', { name: 'Load Autopilot draft' }));
    expect(editor).toHaveValue('# Autopilot resume');
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => expect(freeze).toHaveBeenCalledWith({
      job_posting_id: 'job-101', resume_text: '# Autopilot resume', cover_letter_text: 'Dear hiring team',
      campaign_candidate_id: 'local-candidate',
    }));
  });

  it('preserves user input and displays error banner on HTTP 422 POLICY_BLOCKED when saving plan', async () => {
    vi.spyOn(api, 'createSubmissionPlan').mockRejectedValueOnce(
      new ApiError(422, 'POLICY_BLOCKED: Compensation below hard floor')
    );

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    const coverEditor = document.getElementById('prep-cover-editor') as HTMLTextAreaElement;

    fireEvent.change(resumeEditor, { target: { value: '# My Custom Reviewed Resume' } });
    fireEvent.change(coverEditor, { target: { value: 'Dear CloudScale Team' } });

    const savePlanBtn = document.getElementById('prep-create-plan-btn')!;
    fireEvent.click(savePlanBtn);

    await waitFor(() => {
      const banner = document.getElementById('prep-error-banner');
      expect(banner).toBeInTheDocument();
      expect(screen.getByText('POLICY_BLOCKED')).toBeInTheDocument();
      expect(screen.getByText('Submission Policy Gate Blocked')).toBeInTheDocument();
      expect(screen.getByText(/Compensation below hard floor/)).toBeInTheDocument();
      expect(document.getElementById('prep-retry-btn')).toBeInTheDocument();
    });

    // Verify user entered text is preserved
    expect(resumeEditor.value).toBe('# My Custom Reviewed Resume');
    expect(coverEditor.value).toBe('Dear CloudScale Team');

    // Crucial: No fabricated receipt or hash
    const receipt = document.getElementById('prep-simulation-receipt');
    expect(receipt).not.toBeInTheDocument();
  });

  it('displays API_UNAVAILABLE on network connection failure and allows retry', async () => {
    const mockPlan = vi.spyOn(api, 'createSubmissionPlan')
      .mockRejectedValueOnce(new TypeError('Failed to fetch'))
      .mockResolvedValueOnce({
        ...frozenMaterials,
        plan_id: 'real-plan-xyz',
        plan_hash: 'a'.repeat(64),
        message: 'Signed',
        is_compensation_eligible: true,
        is_cooldown_clear: true,
      });

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# Verified Resume' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# Draft letter' } });

    const savePlanBtn = document.getElementById('prep-create-plan-btn')!;
    fireEvent.click(savePlanBtn);

    await waitFor(() => {
      expect(screen.getByText('API_UNAVAILABLE')).toBeInTheDocument();
      expect(screen.getByText('Backend Service Unavailable')).toBeInTheDocument();
    });

    // Click retry
    const retryBtn = document.getElementById('prep-retry-btn')!;
    fireEvent.click(retryBtn);

    await waitFor(() => {
      expect(mockPlan).toHaveBeenCalledTimes(2);
      expect(screen.queryByText('API_UNAVAILABLE')).not.toBeInTheDocument();
      const receipt = document.getElementById('prep-simulation-receipt');
      expect(receipt).toBeInTheDocument();
      expect(receipt?.textContent).toContain('real-plan-xyz');
    });
  });

  it('never fabricates passing readiness report on HTTP 500 error', async () => {
    vi.spyOn(api, 'getReadiness').mockRejectedValueOnce(
      new ApiError(500, 'Internal Server Error: Database pool timeout')
    );

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const readinessBtn = document.getElementById('prep-readiness-btn')!;
    fireEvent.click(readinessBtn);

    await waitFor(() => {
      const banner = document.getElementById('prep-error-banner');
      expect(banner).toBeInTheDocument();
      expect(screen.getByText('Server Error (HTTP 500)')).toBeInTheDocument();
      expect(screen.getByText(/Database pool timeout/)).toBeInTheDocument();
    });

    // Crucial: No fabricated passing readiness badge
    expect(screen.queryByText('READY FOR SUBMISSION')).not.toBeInTheDocument();
    expect(document.getElementById('prep-readiness-card')).not.toBeInTheDocument();
  });

  it('never fabricates generic recruiter message on HTTP 404', async () => {
    vi.spyOn(api, 'generateRecruiterMessage').mockRejectedValueOnce(
      new ApiError(404, 'POSTING_NOT_FOUND')
    );

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const recruiterBtn = document.getElementById('prep-recruiter-btn')!;
    fireEvent.click(recruiterBtn);

    await waitFor(() => {
      expect(screen.getByText('VALIDATION_FAILURE')).toBeInTheDocument();
      expect(screen.getByText('Target Resource Not Found')).toBeInTheDocument();
    });

    // Crucial: No generic placeholder recruiter card or message body rendered
    expect(document.getElementById('prep-recruiter-card')).not.toBeInTheDocument();
  });

  it('displays honest simulation error on HTTP 422 SIMULATION_POLICY_BLOCKED without fabricating success', async () => {
    mockPacketReview();
    vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials,
      plan_id: 'plan-abc-123',
      plan_hash: 'b'.repeat(64),
      message: 'Created',
      is_compensation_eligible: true,
      is_cooldown_clear: true,
    });
    vi.spyOn(api, 'approveSubmissionPlan').mockResolvedValueOnce({
      plan_id: 'plan-abc-123',
      review_state: 'USER_REVIEWED',
      approval_state: 'APPROVED',
      packet_hash: 'c'.repeat(64),
      reviewed_at: '2026-11-11T20:00:00Z',
      message: 'Approved',
    });
    vi.spyOn(api, 'simulateSubmission').mockRejectedValueOnce(
      new ApiError(422, 'POLICY_BLOCKED: Simulation rejected by policy gate: Active cooldown in effect')
    );

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# Reviewed Resume' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# Draft letter' } });

    // Step 1: Create Plan
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => {
      expect(screen.getByText('PLAN_CREATED')).toBeInTheDocument();
      expect(document.getElementById('prep-approve-btn')).toBeDisabled();
    });

    await recordPacketReview();
    fireEvent.click(document.getElementById('prep-approve-btn')!);
    await waitFor(() => {
      expect(screen.getByText('APPROVED')).toBeInTheDocument();
      expect(document.getElementById('prep-simulate-btn')).not.toBeDisabled();
    });

    // Step 3: Simulate
    const simulateBtn = document.getElementById('prep-simulate-btn')!;
    fireEvent.click(simulateBtn);

    await waitFor(() => {
      expect(screen.getByText('POLICY_BLOCKED')).toBeInTheDocument();
      expect(screen.getByText(/Active cooldown in effect/)).toBeInTheDocument();
      expect(screen.getByText('SIMULATION_FAILED')).toBeInTheDocument();
    });

    // Must NOT show fake success receipt
    expect(screen.queryByText(/SUCCESS_DRY_RUN/)).not.toBeInTheDocument();
    expect(document.getElementById('prep-simulation-receipt')).not.toBeInTheDocument();
  });

  it('renders validated simulation receipt only upon true backend success', async () => {
    mockPacketReview();
    vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials,
      plan_id: 'real-plan-xyz',
      plan_hash: 'b'.repeat(64),
      message: 'Created',
      is_compensation_eligible: true,
      is_cooldown_clear: true,
    });
    vi.spyOn(api, 'approveSubmissionPlan').mockResolvedValueOnce({
      plan_id: 'real-plan-xyz',
      review_state: 'USER_REVIEWED',
      approval_state: 'APPROVED',
      packet_hash: 'c'.repeat(64),
      reviewed_at: '2026-11-11T20:00:00Z',
      message: 'Approved',
    });
    vi.spyOn(api, 'simulateSubmission').mockResolvedValueOnce({
      simulation_id: 'attempt-real-uuid',
      receipt: 'Simulated ATS Submission Receipt (Dry-Run)\nPlan ID: real-plan\nReceipt ID: sim_rec_12345\nStatus: SIMULATED_SUCCESS',
      dry_run: true,
      status: 'SIMULATED_SUCCESS',
    });

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# Valid Resume' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# Draft letter' } });

    // Step 1: Create Plan
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => {
      expect(screen.getByText('PLAN_CREATED')).toBeInTheDocument();
    });

    await recordPacketReview();
    fireEvent.click(document.getElementById('prep-approve-btn')!);
    await waitFor(() => {
      expect(screen.getByText('APPROVED')).toBeInTheDocument();
    });

    // Step 3: Simulate
    const simulateBtn = document.getElementById('prep-simulate-btn')!;
    fireEvent.click(simulateBtn);

    await waitFor(() => {
      const receipt = document.getElementById('prep-simulation-receipt');
      expect(receipt).toBeInTheDocument();
      expect(receipt?.textContent).toContain('sim_rec_12345');
      expect(receipt?.textContent).toContain('SIMULATED_SUCCESS');
      expect(screen.getByText(/Dry-run simulation completed: SIMULATED_SUCCESS/)).toBeInTheDocument();
      expect(screen.getByText('SIMULATION_SUCCESS')).toBeInTheDocument();
    });
  });

  it('executes full explicit approval workflow and invalidates approval upon material modification', async () => {
    const reviewSpy = mockPacketReview();
    vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials,
      plan_id: 'plan-lifecycle-1',
      plan_hash: 'd'.repeat(64),
      message: 'Signed',
      is_compensation_eligible: true,
      is_cooldown_clear: true,
    });
    const approveSpy = vi.spyOn(api, 'approveSubmissionPlan').mockResolvedValueOnce({
      plan_id: 'plan-lifecycle-1',
      review_state: 'USER_REVIEWED',
      approval_state: 'APPROVED',
      packet_hash: 'e'.repeat(64),
      reviewed_at: '2026-11-11T20:00:00Z',
      message: 'Approved',
    });

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    // Initial state: DRAFT, simulation and approve buttons disabled
    expect(screen.getByText('DRAFT')).toBeInTheDocument();
    expect(document.getElementById('prep-approve-btn')).toBeDisabled();
    expect(document.getElementById('prep-simulate-btn')).toBeDisabled();

    // Enter draft materials
    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# Initial Draft' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# Draft letter' } });

    // Create unapproved plan
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => {
      expect(screen.getByText('PLAN_CREATED')).toBeInTheDocument();
      expect(screen.getByText('REVIEW_REQUIRED')).toBeInTheDocument();
      expect(document.getElementById('prep-approve-btn')).toBeDisabled();
      expect(document.getElementById('prep-simulate-btn')).toBeDisabled();
    });

    expect(screen.getByText('A resilient task queue.')).toBeVisible();
    expect(resumeEditor).toHaveValue(frozenMaterials.resume_markdown);
    await recordPacketReview();
    expect(reviewSpy).toHaveBeenCalledWith('plan-lifecycle-1', 'd'.repeat(64));
    expect(approveSpy).not.toHaveBeenCalled();
    expect(document.getElementById('prep-approve-btn')).toBeEnabled();
    expect(document.getElementById('prep-simulate-btn')).toBeDisabled();

    fireEvent.click(document.getElementById('prep-approve-btn')!);
    await waitFor(() => {
      expect(approveSpy).toHaveBeenCalledWith('plan-lifecycle-1');
      expect(screen.getByText('APPROVED')).toBeInTheDocument();
      expect(document.getElementById('prep-simulate-btn')).not.toBeDisabled();
    });

    // Edit materials: must invalidate approval and reset stage to DRAFT
    fireEvent.change(resumeEditor, { target: { value: '# Modified Draft After Approval' } });
    expect(screen.getByText('DRAFT')).toBeInTheDocument();
    expect(document.getElementById('prep-simulate-btn')).toBeDisabled();
    expect(screen.getByText(/Materials modified: previous plan and approval invalidated/)).toBeInTheDocument();
  });

  it('handles approval failure on HTTP 422 with retry capability without enabling simulation', async () => {
    mockPacketReview();
    vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials,
      plan_id: 'plan-err-1',
      plan_hash: 'f'.repeat(64),
      message: 'Created',
      is_compensation_eligible: true,
      is_cooldown_clear: true,
    });
    vi.spyOn(api, 'approveSubmissionPlan')
      .mockRejectedValueOnce(new ApiError(422, 'APPLICATION_MATERIALS_DIFFER: Current application resume differs'))
      .mockResolvedValueOnce({
        plan_id: 'plan-err-1',
        review_state: 'USER_REVIEWED',
        approval_state: 'APPROVED',
        packet_hash: 'g'.repeat(64),
        reviewed_at: '2026-11-11T20:00:00Z',
        message: 'Approved',
      });

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const resumeEditor = document.getElementById('prep-resume-editor') as HTMLTextAreaElement;
    fireEvent.change(resumeEditor, { target: { value: '# Material text' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# Draft letter' } });

    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    await waitFor(() => {
      expect(screen.getByText('PLAN_CREATED')).toBeInTheDocument();
    });

    await recordPacketReview();
    fireEvent.click(document.getElementById('prep-approve-btn')!);
    await waitFor(() => {
      expect(screen.getByText('Validation Failure')).toBeInTheDocument();
      expect(screen.getByText(/Current application resume differs/)).toBeInTheDocument();
      expect(document.getElementById('prep-simulate-btn')).toBeDisabled();
      expect(screen.getByText('REVIEWED')).toBeInTheDocument();
    });

    // Retry action -> succeeds
    fireEvent.click(document.getElementById('prep-retry-btn')!);
    await waitFor(() => {
      expect(screen.getByText('APPROVED')).toBeInTheDocument();
      expect(document.getElementById('prep-simulate-btn')).not.toBeDisabled();
    });
  });

  it.each(['picker', 'external selection'])('ignores a completed packet review after a %s opportunity change', async (source) => {
    let resolveReview!: (value: Awaited<ReturnType<typeof api.reviewSubmissionPlan>>) => void;
    vi.spyOn(api, 'reviewSubmissionPlan').mockImplementationOnce(() => new Promise((resolve) => {
      resolveReview = resolve;
    }));
    vi.spyOn(api, 'createSubmissionPlan').mockResolvedValueOnce({
      ...frozenMaterials, plan_id: 'old-job-plan', plan_hash: 'd'.repeat(64), message: 'Created',
      is_compensation_eligible: true, is_cooldown_clear: true,
    });
    const jobs = [...mockJobs, { ...mockJobs[0], id: 'job-202', title: 'Another role' }];
    const onSelectJob = vi.fn();
    const { rerender } = render(<PreparationView jobs={jobs} selectedJobId="job-101" onSelectJob={onSelectJob} />);
    fireEvent.change(document.getElementById('prep-resume-editor')!, { target: { value: '# First role' } });
    fireEvent.change(document.getElementById('prep-cover-editor')!, { target: { value: '# First letter' } });
    fireEvent.click(document.getElementById('prep-create-plan-btn')!);
    expect(await screen.findByText('PLAN_CREATED')).toBeVisible();
    fireEvent.click(screen.getByRole('button', { name: 'Record Packet Review' }));

    if (source === 'picker') {
      fireEvent.change(screen.getByLabelText('Opportunity:'), { target: { value: 'job-202' } });
      expect(onSelectJob).toHaveBeenCalledWith('job-202');
    } else {
      rerender(<PreparationView jobs={jobs} selectedJobId="job-202" onSelectJob={onSelectJob} />);
    }
    expect(await screen.findByText('DRAFT')).toBeVisible();
    await act(async () => resolveReview({
      review_state: 'USER_REVIEWED', approval_state: 'REVIEW_REQUIRED', packet_hash: 'e'.repeat(64),
    }));

    expect(screen.getByText('DRAFT')).toBeVisible();
    expect(document.getElementById('prep-approve-btn')).toBeDisabled();
    expect(document.getElementById('prep-simulate-btn')).toBeDisabled();
  });

  it('displays readiness report with blocking issues honestly when returned by backend', async () => {
    vi.spyOn(api, 'getReadiness').mockResolvedValueOnce({
      id: 'rep-1',
      ready_for_submission: false,
      blocking_issues: ['Compensation below hard floor or unverified', 'Active cooldown period with employer'],
      warnings: ['2 unreviewed facts in profile'],
      checks: [
        { name: 'Compensation Policy Gate', passed: false, severity: 'BLOCKING', details: 'Compensation below floor.' },
        { name: 'Employer Cooldown Gate', passed: false, severity: 'BLOCKING', details: 'Cooldown active.' },
        { name: 'Evidence Truthfulness Check', passed: true, severity: 'INFO', details: 'Evidence grounded.' },
      ],
    });

    render(
      <PreparationView
        jobs={mockJobs}
        selectedJobId="job-101"
        onSelectJob={() => {}}
      />
    );

    const readinessBtn = document.getElementById('prep-readiness-btn')!;
    fireEvent.click(readinessBtn);

    await waitFor(() => {
      const card = document.getElementById('prep-readiness-card');
      expect(card).toBeInTheDocument();
      expect(screen.getByText('REQUIRES REVIEW')).toBeInTheDocument();
      expect(screen.getByText('Compensation below hard floor or unverified')).toBeInTheDocument();
      expect(screen.getByText('Active cooldown period with employer')).toBeInTheDocument();
    });
  });
});
