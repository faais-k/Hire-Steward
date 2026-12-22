import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { AiView } from '../views/AiView';

afterEach(() => vi.unstubAllGlobals());

it('explains how to load private provider credentials without a browser key form', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(
    path.endsWith('/providers') ? [] : { active_mode: 'OFFLINE_MOCK' },
  )));

  render(<AiView />);
  fireEvent.click(screen.getByText('Configure AI providers'));
  expect(screen.getByText('HIRE_STEWARD_GROQ_API_KEY')).toBeVisible();
  expect(screen.getByText('./start-workspace.ps1 -ImportProviderKeysFromDotEnv')).toBeVisible();
  expect(screen.getByText(/private JSON file/i)).toBeVisible();
  expect(await screen.findByText('Hosted AI requests are disabled.')).toBeVisible();
});

it('shows when the API assembled an answer from unverified profile text', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.endsWith('/answer-question')) {
      return Response.json({
        source: 'USER_ENTERED_PROFILE',
        answer: 'Candidate-entered materials describe a queue project.',
        provenance: [],
        verification_warning: 'Review required before submission.',
      });
    }
    return Response.json(path.endsWith('/providers') ? [] : { active_mode: 'OFFLINE_MOCK' });
  }));
  render(<AiView />);
  fireEvent.change(screen.getByPlaceholderText(/database technologies/i), {
    target: { value: 'What work have I done on queues?' },
  });
  fireEvent.click(screen.getByRole('button', { name: /ask grounded/i }));
  expect(await screen.findByText('Candidate-entered materials describe a queue project.')).toBeVisible();
  expect(screen.getByText('Review required before submission.')).toBeVisible();
  expect(screen.queryByRole('heading', { name: 'Grounded Response:' })).not.toBeInTheDocument();
});

it('shows when hosted inference is disabled without offering a spend approval', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(
    path.endsWith('/providers') ? [] : {
      active_mode: 'OFFLINE_MOCK',
      paid_ai_enabled: false,
      live_inference_authorized: false,
    },
  )));

  render(<AiView />);

  expect(await screen.findByText('Hosted AI requests are disabled.')).toBeVisible();
  expect(screen.queryByRole('button', { name: /authorize paid ai spend/i })).not.toBeInTheDocument();
});

it('shows which evidence is missing when a question cannot be grounded', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => Response.json(
    path.endsWith('/answer-question') ? {
      source: 'NONE', answer: '', provenance: [],
      verification_warning: 'No grounded evidence available.',
      evidence_gaps: ['Missing evidence for Oracle migrations.'],
    } : path.endsWith('/providers') ? [] : { active_mode: 'OFFLINE_MOCK' },
  )));
  render(<AiView />);
  fireEvent.change(screen.getByPlaceholderText(/database technologies/i), {
    target: { value: 'What work have I done on Oracle migrations?' },
  });
  fireEvent.click(screen.getByRole('button', { name: /ask grounded/i }));
  expect(await screen.findByText('Missing evidence for Oracle migrations.')).toBeVisible();
  expect(screen.getByText('No answer is supported by the available evidence.')).toBeVisible();
});

it('checks provider metadata only after the operator requests it', async () => {
  const fetch = vi.fn(async (path: string, init?: RequestInit) => {
    if (path.endsWith('/providers/check')) {
      expect(init?.method).toBe('POST');
      expect(JSON.parse(String(init?.body))).toEqual({ provider: 'groq', confirm_connection_check: true });
      return Response.json({ provider: 'groq', connection_status: 'VERIFIED' });
    }
    if (path.endsWith('/providers')) {
      return Response.json([{
        provider_id: 'groq', name: 'Groq', status: 'FENCED', circuit_state: 'CLOSED',
        requires_key: true, has_key: true, connection_status: 'CONFIGURED_UNVERIFIED',
      }]);
    }
    return Response.json({ active_mode: 'OFFLINE_MOCK' });
  });
  vi.stubGlobal('fetch', fetch);

  render(<AiView />);

  const check = await screen.findByRole('button', { name: 'Check connection to Groq' });
  expect(fetch.mock.calls.some(([path]) => path.endsWith('/providers/check'))).toBe(false);
  fireEvent.click(check);
  expect(await screen.findByText('Metadata connection verified. Inference has not been tested.')).toBeVisible();
  expect(screen.getByText('Hosted AI requests are disabled.')).toBeVisible();
});

it('reports an unavailable search index and shows the rebuilt counts after recovery', async () => {
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.endsWith('/vector/status')) return Response.json({}, { status: 503 });
    if (path.endsWith('/vector/rebuild')) {
      return Response.json({ status: 'REBUILT', indexed_facts: 2, indexed_jobs: 5 });
    }
    return Response.json(path.endsWith('/providers') ? [] : { active_mode: 'OFFLINE_MOCK' });
  }));

  render(<AiView />);
  expect(await screen.findByText('Search index unavailable. Rebuild it to restore semantic search.')).toBeVisible();
  fireEvent.click(screen.getByRole('button', { name: 'Rebuild search index' }));
  expect(await screen.findByText('Search index rebuilt.')).toBeVisible();
  expect(screen.getByText('2 evidence facts and 5 job descriptions indexed.')).toBeVisible();
});

it('refreshes search index diagnostics without retaining a previous error or success', async () => {
  let indexAvailable = false;
  vi.stubGlobal('fetch', vi.fn(async (path: string) => {
    if (path.endsWith('/vector/status')) {
      return indexAvailable
        ? Response.json({ vector_count: 1, job_vector_count: 3 })
        : Response.json({}, { status: 503 });
    }
    if (path.endsWith('/vector/rebuild')) {
      return Response.json({ status: 'REBUILT', indexed_facts: 2, indexed_jobs: 5 });
    }
    return Response.json(path.endsWith('/providers') ? [] : { active_mode: 'OFFLINE_MOCK' });
  }));

  const { rerender } = render(<AiView />);
  expect(await screen.findByText(/search index unavailable/i)).toBeVisible();
  rerender(<AiView isActive={false} />);
  indexAvailable = true;
  rerender(<AiView isActive />);
  expect(await screen.findByText('1 evidence facts and 3 job descriptions indexed.')).toBeVisible();
  expect(screen.queryByText(/search index unavailable/i)).toBeNull();

  fireEvent.click(screen.getByRole('button', { name: 'Rebuild search index' }));
  expect(await screen.findByText('Search index rebuilt.')).toBeVisible();
  rerender(<AiView isActive={false} />);
  indexAvailable = false;
  rerender(<AiView isActive />);
  expect(await screen.findByText(/search index unavailable/i)).toBeVisible();
  expect(screen.queryByText('Search index rebuilt.')).toBeNull();
  expect(screen.queryByText('2 evidence facts and 5 job descriptions indexed.')).toBeNull();
});
