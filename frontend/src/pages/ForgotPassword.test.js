import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import ForgotPassword from './ForgotPassword';
import { forgotPassword } from '../api';

jest.mock('../api', () => ({
  forgotPassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderForgotPassword() {
  return render(
    <MemoryRouter>
      <ForgotPassword />
    </MemoryRouter>
  );
}

beforeEach(() => {
  forgotPassword.mockReset();
});

test('renders an email field and a submit button', () => {
  renderForgotPassword();
  expect(screen.getByPlaceholderText('Email')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /send reset link/i })).toBeInTheDocument();
});

test('submits the email and shows the real backend response, replacing the form', async () => {
  forgotPassword.mockResolvedValueOnce({ data: { detail: 'If an account exists for that email, a password reset link has been sent.' } });
  renderForgotPassword();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.click(screen.getByRole('button', { name: /send reset link/i }));

  await waitFor(() => expect(forgotPassword).toHaveBeenCalledWith('user@example.com'));
  expect(await screen.findByText('If an account exists for that email, a password reset link has been sent.')).toBeInTheDocument();
  expect(screen.queryByPlaceholderText('Email')).not.toBeInTheDocument();
});

test('shows a real backend error and keeps the form on failure', async () => {
  forgotPassword.mockRejectedValueOnce({ response: { data: { detail: 'Something went wrong.' } } });
  renderForgotPassword();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.click(screen.getByRole('button', { name: /send reset link/i }));

  expect(await screen.findByText('Something went wrong.')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Email')).toBeInTheDocument();
});
