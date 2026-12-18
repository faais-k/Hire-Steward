import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { BrowserQuestionPanel } from '../components/BrowserQuestionPanel';
import type { BrowserQuestionReview } from '../types';

afterEach(() => vi.restoreAllMocks());

it('shows the saved form question and submits only an answer scoped to its current revision', async () => {
  const review: BrowserQuestionReview = {
    channel: 'CHROME_ASSISTED', form_sha256: 'a'.repeat(64), question: 'Describe a recent project.',
    editable: true, answer: null, revision: 1,
  };
  const sensitive: BrowserQuestionReview = {
    channel: 'MANAGED_BROWSER', form_sha256: 'e'.repeat(64), question: 'Can you accept arbitration?',
    editable: false, answer: null, revision: 1,
  };
  vi.spyOn(api, 'getBrowserDelivery').mockResolvedValue({ configured: false, delivery: null, question_reviews: [review, sensitive] });
  const answer = 'Maintained a release pipeline.';
  const save = vi.spyOn(api, 'saveBrowserQuestion').mockResolvedValue({ ...review, answer, revision: 2 });
  const consent = vi.spyOn(api, 'createAnswer');

  render(<BrowserQuestionPanel planId="test-plan" refresh={0} />);
  expect(await screen.findByText(review.question)).toBeVisible();
  expect(screen.getByText(/answer this question yourself on the employer site/)).toBeVisible();
  fireEvent.change(screen.getByLabelText('Your answer for this application'), { target: { value: answer } });
  fireEvent.click(screen.getByRole('button', { name: 'Save browser answer locally' }));
  expect(await screen.findByText(/Saved for this form/)).toBeVisible();
  expect(save).toHaveBeenCalledWith('test-plan', { channel: review.channel, form_sha256: review.form_sha256, revision: 1, answer });
  expect(consent).not.toHaveBeenCalled();
});
