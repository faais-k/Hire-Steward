import { describe, it, expect, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { App } from '../App';
import { api } from '../api/client';

// Mock the API client
vi.mock('../api/client', () => {
  return {
    api: {
      getJobs: vi.fn().mockResolvedValue({
        items: [
          {
            id: 'job-1',
            title: 'Staff Distributed Systems Engineer',
            employer_name: 'TechCorp Labs',
            location: 'Remote',
            workplace_type: 'remote',
            description_text: 'Building mission critical distributed systems.',
            observed_at: '2026-11-10T12:00:00Z',
            match_score: 0.92,
            match_tier: 'Strong',
          },
        ],
        total: 1,
      }),
      createJob: vi.fn(),
      getApplications: vi.fn().mockResolvedValue([
        {
          id: 'app-1',
          job_posting_id: 'job-1',
          status: 'SAVED',
          created_at: '2026-11-10T12:00:00Z',
          updated_at: '2026-11-10T12:00:00Z',
          job: {
            id: 'job-1',
            title: 'Staff Distributed Systems Engineer',
            employer_name: 'TechCorp Labs',
          },
        },
      ]),
      getProfile: vi.fn().mockResolvedValue({
        full_name: 'Jane Doe',
        headline: 'Principal Engineer',
        summary: 'Experienced architect',
        contact_email: 'jane@example.com',
        skills: ['Python', 'PostgreSQL'],
        languages: ['English'],
        experiences: [],
        educations: [],
        projects: [],
        certifications: [],
        completeness: { percentage: 85 },
      }),
      getFacts: vi.fn().mockResolvedValue([
        {
          fact_id: 'fact-1',
          fact_type: 'SKILL',
          value: { name: 'PostgreSQL' },
          verification_state: 'USER_VERIFIED',
        },
      ]),
      getEvidenceDocuments: vi.fn().mockResolvedValue([]),
      getGitHubEvidenceRepositories: vi.fn().mockResolvedValue({ repositories: [] }),
      getAnswers: vi.fn().mockResolvedValue([
        {
          id: 'ans-1',
          category: 'technical',
          question: 'PostgreSQL replication experience?',
          answer: 'Streaming WAL replication.',
          reuse_consent: true,
          is_revoked: false,
        },
      ]),
      getSources: vi.fn().mockResolvedValue([
        {
          source_name: 'manual',
          display_name: 'Manual Intake',
          capability_status: 'MANUAL_ONLY',
          is_enabled: true,
          live_fetching_enabled: false,
        },
      ]),
      getAiStatus: vi.fn().mockResolvedValue({
        provider_mode: 'OFFLINE_MOCK',
        anthropic_configured: false,
        openai_configured: false,
        paid_ai_enabled: false,
        budget_cap_usd: 5.0,
        committed_spend_usd: 0.0,
      }),
      getAiProviders: vi.fn().mockResolvedValue([]),
      getSettings: vi.fn().mockResolvedValue({
        application_cooldown_days: 30,
        daily_submission_cap: 5,
        same_company_cooldown_days: 30,
        daily_application_cap: 5,
      }),
      getActivity: vi.fn().mockResolvedValue([
        {
          id: 'job-1',
          type: 'JOB_INGESTED',
          title: 'Posting saved',
          detail: 'A local posting was saved.',
          timestamp: '2026-11-10T12:00:00Z',
        },
      ]),
      getSystemStatus: vi.fn().mockResolvedValue({
        status: 'healthy',
        database: { connected: true, version: 'PostgreSQL 17.11' },
        storage: { writable: true, path: '/tmp/evidence' },
        loopback_enforced: true,
        worker: { status: 'ACTIVE', active_tasks: 0 },
        scheduler: { status: 'RUNNING', timezone: 'Asia/Kolkata' },
        queue: { counts_available: true, pending: 0, failed: 0 },
      }),
      getTasks: vi.fn().mockResolvedValue([]),
      getInterviewAttempts: vi.fn().mockResolvedValue([]),
      getInterviewQuestions: vi.fn().mockResolvedValue({ questions: [] }),
    },
  };
});

describe('Hire-Steward React Application', () => {
  beforeEach(() => {
    vi.clearAllMocks();
  });

  it('renders application navigation and brand header', async () => {
    render(<App />);

    await waitFor(() => {
      expect(screen.getAllByText('Hire-Steward').length).toBeGreaterThan(0);
      expect(screen.getByRole('heading', { level: 1, name: 'Overview' })).toBeInTheDocument();
      expect(screen.getByRole('button', { name: 'Overview' })).toBeInTheDocument();
      expect(screen.getAllByText('Opportunities').length).toBeGreaterThan(0);
      expect(screen.getAllByText('Pipeline').length).toBeGreaterThan(0);
      expect(screen.getByText('Posting saved')).toBeInTheDocument();
      expect(screen.getAllByText('85%').length).toBeGreaterThan(0);
    });
  });

  it('navigates across core screens on sidebar clicks', async () => {
    render(<App />);

    await waitFor(() => {
      expect(document.getElementById('nav-opportunities-btn')).toBeInTheDocument();
    });
    expect(api.getEvidenceDocuments).not.toHaveBeenCalled();
    expect(api.getGitHubEvidenceRepositories).not.toHaveBeenCalled();

    // Click Opportunities
    const oppBtn = document.getElementById('nav-opportunities-btn')!;
    fireEvent.click(oppBtn);

    await waitFor(() => {
      const workbench = document.getElementById('workbench-view');
      expect(workbench).toBeInTheDocument();
      expect(workbench?.parentElement?.style.display).toBe('flex');
    });

    // Click Pipeline
    const pipeBtn = document.getElementById('nav-pipeline-btn')!;
    fireEvent.click(pipeBtn);

    await waitFor(() => {
      const pipelineView = document.getElementById('pipeline-view');
      expect(pipelineView).toBeInTheDocument();
      expect(pipelineView?.parentElement?.style.display).toBe('block');
    });

    // Click Evidence Library
    const evidenceBtn = document.getElementById('nav-evidence-btn')!;
    fireEvent.click(evidenceBtn);

    await waitFor(() => {
      const evidenceView = document.getElementById('evidence-view');
      expect(evidenceView).toBeInTheDocument();
      expect(evidenceView?.parentElement?.style.display).toBe('block');
    });
    expect(api.getEvidenceDocuments).toHaveBeenCalledTimes(1);
    expect(api.getGitHubEvidenceRepositories).toHaveBeenCalledTimes(1);

    // Click System Health
    const systemBtn = document.getElementById('nav-system-btn')!;
    fireEvent.click(systemBtn);

    await waitFor(() => {
      const systemView = document.getElementById('system-view');
      expect(systemView).toBeInTheDocument();
      expect(systemView?.parentElement?.style.display).toBe('block');
    });
  });

  it('moves focus to the active view when skipping navigation and changing screens', async () => {
    render(<App />);

    await waitFor(() => expect(screen.getByText('85%', { exact: true, selector: '#profile-score-indicator' })).toBeVisible());
    fireEvent.click(screen.getByRole('link', { name: 'Skip to main content' }));
    expect(document.getElementById('overview-view')).toHaveFocus();

    fireEvent.click(document.getElementById('nav-pipeline-btn')!);
    expect(document.getElementById('pipeline-view')).toHaveFocus();
  });

  it('opens and closes the manual Add Job modal', async () => {
    render(<App />);

    const addBtn = screen.getByRole('button', { name: 'Add Job' });
    addBtn.focus();
    fireEvent.click(addBtn);

    expect(screen.getByText('Manual Job Intake')).toBeInTheDocument();
    expect(document.getElementById('intake-title')).toBeInTheDocument();
    expect(document.getElementById('intake-employer')).toBeInTheDocument();
    expect(document.getElementById('intake-title')).toHaveFocus();

    const closeBtn = screen.getByLabelText('Close dialog');
    fireEvent.click(closeBtn);

    await waitFor(() => {
      expect(screen.queryByText('Manual Job Intake')).not.toBeInTheDocument();
      expect(addBtn).toHaveFocus();
    });
  });

  it('keeps the details of an unsaved job when intake fails', async () => {
    vi.mocked(api.createJob).mockRejectedValueOnce(new Error('Check the posting URL'));
    render(<App />);
    fireEvent.click(screen.getByRole('button', { name: 'Add Job' }));
    fireEvent.change(screen.getByLabelText('Job Title *'), { target: { value: 'Platform Engineer' } });
    fireEvent.change(screen.getByLabelText('Employer Name *'), { target: { value: 'Platform team' } });
    fireEvent.change(screen.getByLabelText('Job Description Text *'), { target: { value: 'Maintain service reliability.' } });
    fireEvent.click(screen.getByRole('button', { name: 'Save Job Posting' }));
    expect(await screen.findByRole('alert')).toHaveTextContent('Check the posting URL');
    expect(screen.getByLabelText('Job Title *')).toHaveValue('Platform Engineer');
  });

  it('clears an active search and filters to reveal a saved opportunity', async () => {
    const getJobs = vi.mocked(api.getJobs);
    const defaultListing = getJobs.getMockImplementation()!;
    const savedJob = {
      id: 'new-job', title: 'Incident Response Engineer', employer_name: 'Local Systems',
      observed_at: '2026-11-21T01:00:00Z', location: null, workplace_type: 'on_site' as const,
      employment_type: null, description_text: 'Coordinate reliability and incident reviews.',
      salary_min: null, salary_max: null, salary_currency: null, url: null,
    };
    getJobs.mockImplementation(async (params) => {
      if (params?.search) return { items: [], total: 0 };
      return defaultListing(params);
    });
    vi.mocked(api.createJob).mockResolvedValueOnce(savedJob);
    try {
      render(<App />);
      fireEvent.change(document.getElementById('search-input')!, { target: { value: 'unrelated query' } });
      fireEvent.change(screen.getByRole('combobox', { name: 'Filter by workplace type' }), { target: { value: 'remote' } });
      fireEvent.click(screen.getByRole('button', { name: 'Add Job' }));
      fireEvent.change(screen.getByLabelText('Job Title *'), { target: { value: savedJob.title } });
      fireEvent.change(screen.getByLabelText('Employer Name *'), { target: { value: savedJob.employer_name } });
      fireEvent.change(screen.getByLabelText('Workplace Type'), { target: { value: 'on_site' } });
      fireEvent.change(screen.getByLabelText('Job Description Text *'), { target: { value: savedJob.description_text } });
      fireEvent.click(screen.getByRole('button', { name: 'Save Job Posting' }));
      await waitFor(() => {
        expect(api.createJob).toHaveBeenCalledTimes(1);
        expect(document.getElementById('search-input')).toHaveValue('');
        expect(document.getElementById('jobs-container')).toHaveTextContent(savedJob.title);
      });
    } finally {
      getJobs.mockImplementation(defaultListing);
    }
  });
});
