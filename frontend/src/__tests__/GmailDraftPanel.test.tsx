import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { GmailDraftPanel } from '../components/GmailDraftPanel';

afterEach(() => vi.restoreAllMocks());

it('creates the exact approved draft and keeps a disappeared draft in Needs Action', async () => {
  const planId = 'reviewed-plan';
  const recipient = 'applications@example.invalid';
  const mailbox = 'candidate@example.invalid';
  const resumeHash = 'a'.repeat(64);
  const letterHash = 'b'.repeat(64);
  const digest = 'c'.repeat(64);
  vi.spyOn(api, 'getGmailDraftConnection').mockResolvedValue({ enabled: true, state: 'connected', error: null, mailbox });
  vi.spyOn(api, 'getGmailDraft').mockResolvedValue({ draft: null });
  const review = vi.spyOn(api, 'reviewGmailDraft').mockResolvedValue({
    mailbox, recipient, subject: 'Application for Platform Engineer', body: 'Reviewed message',
    resume_sha256: resumeHash, cover_letter_sha256: letterHash, message_sha256: digest,
  });
  const create = vi.spyOn(api, 'createGmailDraft').mockResolvedValue({
    plan_id: planId, state: 'DRAFT_READY', draft_id: 'draft-reference', error: null,
    gmail_url: 'https://mail.google.com/mail/u/0/#drafts',
  });
  const check = vi.spyOn(api, 'checkGmailDraft').mockResolvedValue({ status: 'NOT_FOUND' });
  const onChanged = vi.fn();

  render(<GmailDraftPanel planId={planId} onChanged={onChanged} />);
  const address = await screen.findByLabelText('Employer’s published application email');
  fireEvent.change(address, { target: { value: recipient } });
  fireEvent.click(screen.getByRole('button', { name: 'Review Gmail draft' }));
  expect(await screen.findByText('Reviewed message')).toBeVisible();
  expect(screen.getByText(mailbox, { exact: false, selector: 'p:not([role])' })).toBeVisible();
  expect(screen.getByText('Attachments · resume.docx and cover-letter.docx')).toBeVisible();
  expect(review).toHaveBeenCalledWith(planId, recipient);
  const button = screen.getByRole('button', { name: 'Create Gmail draft' });
  expect(button).toBeDisabled();
  fireEvent.click(screen.getByRole('checkbox', { name: /share this reviewed recipient/i }));
  fireEvent.click(button);
  expect(await screen.findByText(/Needs Action · Draft saved/)).toBeVisible();
  expect(create).toHaveBeenCalledWith(planId, recipient, digest);
  expect(create).toHaveBeenCalledTimes(1);
  expect(onChanged).toHaveBeenCalledTimes(1);
  expect(screen.getByRole('link', { name: 'Open Gmail Drafts' })).toHaveAttribute(
    'href', 'https://mail.google.com/mail/u/0/#drafts',
  );
  expect(screen.queryByRole('button', { name: /send/i })).not.toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: 'Check draft in Gmail' }));
  expect(await screen.findByText(/check Sent and record the outcome yourself/i)).toBeVisible();
  expect(check).toHaveBeenCalledWith(planId);
  expect(screen.queryByText(/Needs Action · Draft saved/)).not.toBeInTheDocument();
  expect(create).toHaveBeenCalledTimes(1);
});
