import { fireEvent, render, screen, waitFor, within } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { OpportunitiesView } from '../views/OpportunitiesView';

afterEach(() => vi.unstubAllGlobals());

it('uses server search and displays the evidence actually returned for an opportunity', async () => {
  const fetcher = vi.fn(async (path: string) => {
    if (path === '/api/v1/jobs?search=queue+latency') {
      return Response.json({
        items: [{
          id: 'queue-job',
          title: 'Queue Safety Engineer',
          employer_handle: 'search-lab',
          last_observed_at: '2026-11-20T10:00:00Z',
          assessment: { fit_tier: 'INSUFFICIENT_DATA', overall_score: null },
        }],
        total: 1,
      });
    }
    return Response.json({
      snapshot: { description_plain: 'Maintain worker leases and review delivery times.' },
      assessment: {
        overall_explanation: 'The posting requires lease testing evidence.',
        required_evaluations: [{
          requirement_id: 'lease-testing',
          text: 'Experience testing worker leases',
          status: 'INSUFFICIENT_EVIDENCE',
          explanation: 'The candidate has no evidence for lease testing.',
        }],
        preferred_evaluations: [],
        structural_evaluations: [],
        qualification_gaps: ['Worker lease tests need supporting evidence.'],
        uncertainties: [],
      },
    });
  });
  vi.stubGlobal('fetch', fetcher);
  render(<OpportunitiesView
    jobs={[]}
    trackedApplications={[]}
    selectedJobId={null}
    onSelectJob={vi.fn()}
    onTrackJob={vi.fn().mockResolvedValue(undefined)}
    searchQuery="queue latency"
  />);

  const result = await screen.findByRole('option', { name: /queue safety engineer/i });
  expect(within(result).getByText('search-lab')).toBeVisible();
  expect(within(result).getByText('Fit unavailable')).toBeVisible();
  expect(screen.queryByText(/zero compensation mismatch/i)).not.toBeInTheDocument();
  await waitFor(() => expect(fetcher).toHaveBeenCalledWith('/api/v1/jobs/queue-job', expect.anything()));
  expect(await screen.findByText('Worker lease tests need supporting evidence.')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Requirements & Facts' }));
  expect(screen.getByText('Experience testing worker leases')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Full Job Description' }));
  expect(screen.getByText('Maintain worker leases and review delivery times.')).toBeVisible();
});

it('opens the chosen opportunity using the keyboard and restores focus on mobile', () => {
  vi.stubGlobal('matchMedia', () => ({ matches: true }));
  vi.stubGlobal('fetch', vi.fn(() => new Promise<Response>(() => {})));
  const onSelectJob = vi.fn();
  render(<OpportunitiesView
    jobs={[{
      id: 'job-1',
      title: 'Reliability Engineer',
      employer_name: 'Posting board',
      observed_at: '2026-11-20T10:00:00Z',
      location: null,
      workplace_type: null,
      employment_type: null,
      description_text: '',
      salary_min: null,
      salary_max: null,
      salary_currency: null,
      url: null,
    }]}
    trackedApplications={[]}
    selectedJobId="job-1"
    onSelectJob={onSelectJob}
    onTrackJob={vi.fn()}
    searchQuery=""
  />);
  const option = screen.getByRole('option', { name: /Reliability Engineer/ });
  option.focus();
  fireEvent.keyDown(option, { key: 'Enter' });
  expect(onSelectJob).toHaveBeenCalledWith('job-1');
  const back = screen.getByRole('button', { name: 'Back to opportunities' });
  expect(back).toHaveFocus();
  fireEvent.click(back);
  expect(option).toHaveFocus();
});
