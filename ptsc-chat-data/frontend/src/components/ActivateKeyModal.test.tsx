import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { cleanup, render, screen, waitFor } from '@testing-library/react';
import userEvent from '@testing-library/user-event';

const { mockActivateOrg } = vi.hoisted(() => ({
  mockActivateOrg: vi.fn(),
}));

vi.mock('../api', () => ({
  activateOrg: mockActivateOrg,
}));

import { ActivateKeyModal } from './ActivateKeyModal';

describe('ActivateKeyModal', () => {
  const onSuccess = vi.fn();
  const onDismiss = vi.fn();

  beforeEach(() => {
    vi.clearAllMocks();
  });

  afterEach(() => {
    cleanup();
  });

  it('renders input and submit button', () => {
    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    expect(screen.getByPlaceholderText(/ORCA-GROWTH/i)).toBeDefined();
    expect(screen.getByRole('button', { name: /Kích hoạt/i })).toBeDefined();
  });

  it('shows format error for invalid key', async () => {
    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    const input = screen.getByPlaceholderText(/ORCA-GROWTH/i);
    await userEvent.type(input, 'bad-key');
    expect(screen.getByText(/định dạng/i)).toBeDefined();
  });

  it('calls activateOrg with uppercased key on submit and shows success', async () => {
    const mockResult = {
      org_id: 'org_1',
      tier: 'growth',
      seat_limit: 10,
      plan: 'active',
      activated_at: '2026-05-19T00:00:00Z',
      features: ['fna', 'templates'],
    };
    mockActivateOrg.mockResolvedValueOnce(mockResult);

    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    const input = screen.getByPlaceholderText(/ORCA-GROWTH/i);
    await userEvent.type(input, 'orca-growth-7k3m9p2a');

    const btn = screen.getByRole('button', { name: /Kích hoạt/i });
    await userEvent.click(btn);

    await waitFor(() => {
      expect(mockActivateOrg).toHaveBeenCalledWith('ORCA-GROWTH-7K3M9P2A');
    });
    await waitFor(() => {
      expect(screen.getByText(/Kích hoạt thành công/i)).toBeDefined();
    });
  });

  it('shows email_mismatch error message', async () => {
    mockActivateOrg.mockRejectedValueOnce(new Error('email_mismatch'));

    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    const input = screen.getByPlaceholderText(/ORCA-GROWTH/i);
    await userEvent.type(input, 'ORCA-GROWTH-7K3M9P2A');
    await userEvent.click(screen.getByRole('button', { name: /Kích hoạt/i }));

    await waitFor(() => {
      expect(screen.getByText(/email khác/i)).toBeDefined();
    });
  });

  it('shows not found error message for unknown key', async () => {
    mockActivateOrg.mockRejectedValueOnce(new Error('key_not_found'));

    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    const input = screen.getByPlaceholderText(/ORCA-GROWTH/i);
    await userEvent.type(input, 'ORCA-STARTER-3Q7RHXJM');
    await userEvent.click(screen.getByRole('button', { name: /Kích hoạt/i }));

    await waitFor(() => {
      expect(screen.getByText(/Không tìm thấy/i)).toBeDefined();
    });
  });

  it('dismiss button calls onDismiss', async () => {
    render(<ActivateKeyModal onSuccess={onSuccess} onDismiss={onDismiss} />);
    await userEvent.click(screen.getByRole('button', { name: /Đóng/i }));
    expect(onDismiss).toHaveBeenCalledOnce();
  });

  it('hides dismiss button when required=true', () => {
    render(<ActivateKeyModal onSuccess={onSuccess} required={true} />);
    expect(screen.queryByRole('button', { name: /Đóng/i })).toBeNull();
  });
});
