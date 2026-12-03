import { fireEvent, render, screen } from '@testing-library/react';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { api } from '../api/client';
import { PortabilityView } from '../views/PortabilityView';

vi.mock('../api/client', () => ({
  api: { exportData: vi.fn(), previewImport: vi.fn(), commitImport: vi.fn() },
}));

describe('PortabilityView', () => {
  afterEach(() => vi.resetAllMocks());

  it('displays failed validation and withholds commit even if the response includes a token', async () => {
    vi.mocked(api.previewImport).mockResolvedValue({
      preview_token: 'old-token',
      is_valid: false,
      checksum_verified: false,
      warnings: ['Bundle checksum mismatch'],
    });
    render(<PortabilityView />);
    fireEvent.change(screen.getByPlaceholderText('Paste backup JSON bundle here...'), { target: { value: '{}' } });
    fireEvent.click(screen.getByRole('button', { name: /Dry-Run Import Preview/i }));

    expect(await screen.findByRole('alert')).toHaveTextContent('Bundle checksum mismatch');
    expect(screen.queryByRole('button', { name: /Commit Verified Restore/i })).not.toBeInTheDocument();
  });

  it('shows protected conflicts without blocking an otherwise valid restore', async () => {
    vi.mocked(api.previewImport).mockResolvedValue({
      preview_token: 'preview-token',
      is_valid: true,
      checksum_verified: true,
      warnings: ['The destination will preserve 1 conflicting record in application status history.'],
    });
    render(<PortabilityView />);
    fireEvent.change(screen.getByPlaceholderText('Paste backup JSON bundle here...'), { target: { value: '{}' } });
    fireEvent.click(screen.getByRole('button', { name: /Dry-Run Import Preview/i }));

    expect(await screen.findByRole('status')).toHaveTextContent(/preserve.*application status history/i);
    expect(screen.getByRole('button', { name: /Commit Verified Restore/i })).toBeEnabled();
  });

  it('invalidates a successful preview when the input changes', async () => {
    vi.mocked(api.previewImport).mockResolvedValue({
      preview_token: 'preview-token',
      is_valid: true,
      checksum_verified: true,
      warnings: [],
    });
    render(<PortabilityView />);
    const input = screen.getByPlaceholderText('Paste backup JSON bundle here...');
    fireEvent.change(input, { target: { value: '{}' } });
    fireEvent.click(screen.getByRole('button', { name: /Dry-Run Import Preview/i }));
    expect(await screen.findByRole('button', { name: /Commit Verified Restore/i })).toBeVisible();

    fireEvent.change(input, { target: { value: '{"changed":true}' } });
    expect(screen.queryByRole('button', { name: /Commit Verified Restore/i })).not.toBeInTheDocument();
    expect(api.commitImport).not.toHaveBeenCalled();
  });

  it('loads a selected JSON backup and offers a preview before commit', async () => {
    render(<PortabilityView />);
    const payload = '{"manifest":{"checksum_sha256":"fixture"}}';
    const file = new File([payload], 'backup.json', { type: 'application/json' });
    Object.defineProperty(file, 'text', { value: async () => payload });

    fireEvent.change(screen.getByLabelText('Open workspace JSON file'), { target: { files: [file] } });

    const input = await screen.findByDisplayValue(payload);
    expect(input).toHaveValue(payload);
    expect(screen.getByRole('button', { name: /Dry-Run Import Preview/i })).toBeEnabled();
    expect(api.commitImport).not.toHaveBeenCalled();
  });
});
