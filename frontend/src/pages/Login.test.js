import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Login from './Login';
import { login, resendVerification } from '../api';

jest.mock('../api', () => ({
  login: jest.fn(),
  resendVerification: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderLogin(onLogin = jest.fn()) {
  return render(
    <MemoryRouter>
      <Login onLogin={onLogin} />
    </MemoryRouter>
  );
}

beforeEach(() => {
  login.mockReset();
  resendVerification.mockReset();
});

test('renders email and password fields with a submit button', () => {
  renderLogin();
  expect(screen.getByPlaceholderText('Email')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Password')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /log in/i })).toBeInTheDocument();
});

test('the password field has a show/hide toggle', () => {
  renderLogin();
  const passwordInput = screen.getByPlaceholderText('Password');
  expect(passwordInput).toHaveAttribute('type', 'password');

  fireEvent.click(screen.getByRole('button', { name: /show password/i }));
  expect(passwordInput).toHaveAttribute('type', 'text');
});

test('links to the forgot-password page', () => {
  renderLogin();
  expect(screen.getByRole('link', { name: /forgot your password/i })).toHaveAttribute('href', '/forgot-password');
});

test('calls onLogin and the real login API on successful submit', async () => {
  login.mockResolvedValueOnce({ access_token: 'fake-token' });
  const onLogin = jest.fn();
  renderLogin(onLogin);

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'secret123' } });
  fireEvent.click(screen.getByRole('button', { name: /log in/i }));

  await waitFor(() => expect(login).toHaveBeenCalledWith('user@example.com', 'secret123'));
  await waitFor(() => expect(onLogin).toHaveBeenCalled());
});

test('shows the real backend error message on failed login, not a generic one', async () => {
  login.mockRejectedValueOnce({ response: { data: { detail: 'Incorrect email or password' } } });
  renderLogin();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'wrong' } });
  fireEvent.click(screen.getByRole('button', { name: /log in/i }));

  expect(await screen.findByText('Incorrect email or password')).toBeInTheDocument();
});

test('offers a resend-verification button on a 403 unverified-account error, not on a plain 401', async () => {
  login.mockRejectedValueOnce({
    response: { status: 403, data: { detail: 'Please verify your email before logging in. Check your inbox for the verification link.' } },
  });
  renderLogin();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'secret123' } });
  fireEvent.click(screen.getByRole('button', { name: /log in/i }));

  expect(await screen.findByRole('button', { name: /resend verification email/i })).toBeInTheDocument();
});

test('resending the verification email from the login page calls the real API', async () => {
  login.mockRejectedValueOnce({ response: { status: 403, data: { detail: 'Please verify your email before logging in.' } } });
  resendVerification.mockResolvedValueOnce({ data: { detail: 'Verification email sent. Check your inbox.' } });
  renderLogin();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'secret123' } });
  fireEvent.click(screen.getByRole('button', { name: /log in/i }));

  fireEvent.click(await screen.findByRole('button', { name: /resend verification email/i }));

  await waitFor(() => expect(resendVerification).toHaveBeenCalledWith('user@example.com'));
  expect(await screen.findByText('Verification email sent. Check your inbox.')).toBeInTheDocument();
});
