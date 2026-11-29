import { afterEach, expect, it, vi } from 'vitest';
import { cleanup, fireEvent, render, screen, waitFor } from '@testing-library/react';
import { api } from '../api/client';
import { DocumentFactForm } from '../components/DocumentFactForm';
import { ProfileView } from '../views/ProfileView';
import { InterviewView } from '../views/InterviewView';

afterEach(() => { cleanup(); vi.restoreAllMocks(); });

it('protects the existing profile after a failed read and preserves rich sections during editing', async () => {
  const job = { company: 'Demo', role: 'Engineer', start_date: '2025', end_date: '', description: '', skills_used: ['SQL'] };
  const profile = { name: 'Synthetic', contact_info: { email: 'demo@example.invalid', contact_preference: 'local' },
    employment: [job], skills: [{ name: 'SQL', proficiency_level: 'Expert' }], completeness: { percentage: 52 } };
  vi.spyOn(api, 'getProfile').mockRejectedValueOnce(new Error('Offline')).mockResolvedValue(profile);
  const save = vi.spyOn(api, 'updateProfile').mockResolvedValue(profile);
  render(<ProfileView onProfileUpdated={vi.fn()} />);
  expect(await screen.findByRole('alert')).toHaveTextContent('Could not load');
  expect(screen.queryByRole('button', { name: 'Save profile' })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: 'Retry' }));
  fireEvent.change(await screen.findByLabelText(/Professional Headline/), { target: { value: 'Lead engineer' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save profile' }));
  await screen.findByText('Candidate profile saved.');
  expect(save).toHaveBeenCalledWith({ headline: 'Lead engineer' });
});

it.each([{}, { languages: { legacy: 'value' } }])('edits a migrated profile without resubmitting legacy fields', async (contactExtra) => {
  // The 0019 -> 0020 migration fixture contains an object-valued email and an untitled project.
  const profile = JSON.parse(JSON.stringify({
    name: 'Fixture', projects: [{ legacy_title: 'Fixture', source: { local: true } }],
    contact_info: { location: 'Local', email: { legacy: 'value' }, ...contactExtra },
  }));
  vi.spyOn(api, 'getProfile').mockResolvedValue(profile);
  const save = vi.spyOn(api, 'updateProfile').mockImplementation(async (changes) => ({ ...profile, ...changes }));
  render(<ProfileView onProfileUpdated={vi.fn()} />);
  const headline = await screen.findByLabelText(/Professional Headline/);
  expect(screen.getByLabelText('Email')).toHaveValue('');
  expect(screen.getByLabelText(/Languages \(/)).toHaveValue('');
  fireEvent.change(headline, { target: { value: 'Local edit' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save profile' }));
  await screen.findByText('Candidate profile saved.');
  expect(save).toHaveBeenLastCalledWith({ headline: 'Local edit' });
  fireEvent.change(screen.getByLabelText('Phone'), { target: { value: '555-0100' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save profile' }));
  await waitFor(() => expect(save).toHaveBeenLastCalledWith({ phone: '555-0100' }));
});

it('saves the selected words using UTF-8 byte offsets within the immutable source version', async () => {
  const source = 'Intro\n\n📚 SQL skills';
  const bytes = new TextEncoder();
  const map = vi.spyOn(api, 'mapFact').mockResolvedValue({ fact_id: 'f', verification_state: 'UNREVIEWED' });
  render(<DocumentFactForm document={{ document_id: 'd', document_version_id: 'v', filename: 'cv.txt', original_sha256: 'h',
    media_type: 'text/plain', raw_text: source, sections: [{ text: '📚 SQL skills', heading: null,
      suggested_fact_type: 'SKILL', byte_start: 7, byte_end: bytes.encode(source).length }] }} onSaved={vi.fn()} />);
  const input = screen.getByLabelText('Source passage') as HTMLTextAreaElement;
  input.setSelectionRange(3, 6);
  fireEvent.click(screen.getByRole('button', { name: 'Add fact for review' }));
  await screen.findByText('Fact added for review.');
  expect(map).toHaveBeenCalledWith({ document_version_id: 'v', section_heading: null, fact_type: 'SKILL',
    section_text: 'SQL', excerpt: 'SQL', byte_start: 12, byte_end: 15 });
});

it('records only the reuse consent selected for the evaluated interview answer', async () => {
  vi.spyOn(api, 'getInterviewAttempts').mockResolvedValue([]);
  vi.spyOn(api, 'getInterviewQuestions').mockResolvedValue({ questions: [{ id: 'q', text: 'What did you build?', category: 'technical' }],
    role: 'AI Engineer', category: 'technical' });
  let attempt = 0;
  vi.spyOn(api, 'evaluateInterviewAnswer').mockImplementation(async () => ({ attempt_id: String(++attempt), question_id: 'q', timestamp: '2026-01-01T00:00:00Z',
    score: 50, category_scores: { technical_depth: 12, clarity_structure: 12, relevance: 12, evidence_grounding: 14 },
    strengths: [], gaps: [], suggestions: [], evidence_alignment: {}, evaluation_mode: 'offline', cost_usd: 0 }));
  const save = vi.fn().mockResolvedValue(undefined);
  render(<InterviewView jobs={[]} onSaveToAnswerBank={save} />);
  await screen.findByText('What did you build?');
  const answer = screen.getByLabelText('Your practice answer');
  fireEvent.change(answer, { target: { value: 'I designed a database.' } });
  fireEvent.click(screen.getByRole('button', { name: /Evaluate Answer/ }));
  const consent = await screen.findByRole('checkbox', { name: /Allow this answer/ });
  expect(consent).not.toBeChecked();
  fireEvent.click(screen.getByRole('button', { name: /Save to Answer Bank/ }));
  await waitFor(() => expect(save).toHaveBeenCalledWith(expect.objectContaining({ reuse_consent: false })));
  await screen.findByText(/Answer saved for private reference/);
  fireEvent.click(consent);
  fireEvent.change(answer, { target: { value: 'A different response.' } });
  expect(screen.queryByRole('button', { name: /Save to Answer Bank/ })).toBeNull();
  fireEvent.click(screen.getByRole('button', { name: /Evaluate Answer/ }));
  const newConsent = await screen.findByRole('checkbox', { name: /Allow this answer/ });
  expect(newConsent).not.toBeChecked();
  fireEvent.click(newConsent);
  fireEvent.click(screen.getByRole('button', { name: /Save to Answer Bank/ }));
  await waitFor(() => expect(save).toHaveBeenLastCalledWith(expect.objectContaining({ answer: 'A different response.', reuse_consent: true })));
});
