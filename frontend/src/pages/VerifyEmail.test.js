import { render, screen } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import VerifyEmail from './VerifyEmail';
import { verifyEmail } from '../api';

jest.mock('../api', () => ({
  verifyEmail: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <VerifyEmail />
    </MemoryRouter>
  );
}

beforeEach(() => {
  verifyEmail.mockReset();
});

test('verifies the token from the URL and shows success', async () => {
  verifyEmail.mockResolvedValueOnce({ data: { detail: 'Email verified successfully. You can now log in.' } });
  renderAt('/verify-email?token=real-token-123');

  expect(await screen.findByText('Email verified')).toBeInTheDocument();
  expect(screen.getByText('Email verified successfully. You can now log in.')).toBeInTheDocument();
  expect(verifyEmail).toHaveBeenCalledWith('real-token-123');
});

test('shows a real backend error for an invalid or expired token', async () => {
  verifyEmail.mockRejectedValueOnce({ response: { data: { detail: 'This verification link is invalid or has expired.' } } });
  renderAt('/verify-email?token=bad-token');

  expect(await screen.findByText('Verification failed')).toBeInTheDocument();
  expect(screen.getByText('This verification link is invalid or has expired.')).toBeInTheDocument();
});

test('shows an error when the URL has no token at all', async () => {
  renderAt('/verify-email');

  expect(await screen.findByText('Verification failed')).toBeInTheDocument();
  expect(verifyEmail).not.toHaveBeenCalled();
});
