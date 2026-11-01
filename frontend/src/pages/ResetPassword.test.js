import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ResetPassword from './ResetPassword';
import { resetPassword } from '../api';

jest.mock('../api', () => ({
  resetPassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderAt(path) {
  return render(
    <MemoryRouter initialEntries={[path]}>
      <ResetPassword />
    </MemoryRouter>
  );
}

beforeEach(() => {
  resetPassword.mockReset();
});

test('shows an error and no form when the URL has no token', () => {
  renderAt('/reset-password');
  expect(screen.getByText('Reset link missing')).toBeInTheDocument();
  expect(screen.queryByPlaceholderText('New password')).not.toBeInTheDocument();
});

test('disables Reset password until the new password satisfies every strength rule', () => {
  renderAt('/reset-password?token=real-token-123');
  const submitBtn = screen.getByRole('button', { name: /reset password/i });
  expect(submitBtn).toBeDisabled();

  fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'weakpass' } });
  expect(submitBtn).toBeDisabled();

  fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'NewPass123!' } });
  expect(submitBtn).toBeEnabled();
});

test('both password fields have a show/hide toggle', () => {
  renderAt('/reset-password?token=real-token-123');
  const newPasswordInput = screen.getByPlaceholderText('New password');
  const confirmInput = screen.getByPlaceholderText('Confirm new password');
  expect(newPasswordInput).toHaveAttribute('type', 'password');
  expect(confirmInput).toHaveAttribute('type', 'password');

  const toggles = screen.getAllByRole('button', { name: /show password/i });
  expect(toggles).toHaveLength(2);
  fireEvent.click(toggles[0]);
  expect(newPasswordInput).toHaveAttribute('type', 'text');
  expect(confirmInput).toHaveAttribute('type', 'password');
});

test('rejects a mismatched confirmation without calling the API', () => {
  renderAt('/reset-password?token=real-token-123');

  fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'NewPass123!' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'Different123!' } });
  fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

  expect(screen.getByText("New password and confirmation don't match.")).toBeInTheDocument();
  expect(resetPassword).not.toHaveBeenCalled();
});

test('submits the token and new password, then shows success', async () => {
  resetPassword.mockResolvedValueOnce({ data: { detail: 'Password reset successfully.' } });
  renderAt('/reset-password?token=real-token-123');

  fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'NewPass123!' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass123!' } });
  fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

  await waitFor(() => expect(resetPassword).toHaveBeenCalledWith('real-token-123', 'NewPass123!'));
  expect(await screen.findByText('Password reset')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /log in/i })).toBeInTheDocument();
});

test('shows a real backend error for an invalid or expired token, keeping the form', async () => {
  resetPassword.mockRejectedValueOnce({ response: { data: { detail: 'This password reset link is invalid or has expired.' } } });
  renderAt('/reset-password?token=bad-token');

  fireEvent.change(screen.getByPlaceholderText('New password'), { target: { value: 'NewPass123!' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass123!' } });
  fireEvent.click(screen.getByRole('button', { name: /reset password/i }));

  expect(await screen.findByText('This password reset link is invalid or has expired.')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('New password')).toBeInTheDocument();
});
