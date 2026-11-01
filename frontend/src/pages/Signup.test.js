import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Signup from './Signup';
import { signup, resendVerification } from '../api';

jest.mock('../api', () => ({
  signup: jest.fn(),
  resendVerification: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderSignup() {
  return render(
    <MemoryRouter>
      <Signup />
    </MemoryRouter>
  );
}

beforeEach(() => {
  signup.mockReset();
  resendVerification.mockReset();
});

test('renders email, username and password fields with a submit button', () => {
  renderSignup();
  expect(screen.getByPlaceholderText('Email')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Username')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Password')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /sign up/i })).toBeInTheDocument();
});

test('the password field has a show/hide toggle', () => {
  renderSignup();
  const passwordInput = screen.getByPlaceholderText('Password');
  expect(passwordInput).toHaveAttribute('type', 'password');

  fireEvent.click(screen.getByRole('button', { name: /show password/i }));
  expect(passwordInput).toHaveAttribute('type', 'text');
});

test('disables Sign Up until the password satisfies every strength rule, showing green checks as each one passes', () => {
  renderSignup();
  const submitBtn = screen.getByRole('button', { name: /sign up/i });
  expect(submitBtn).toBeDisabled();

  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'nouppercase123!' } });
  expect(submitBtn).toBeDisabled();
  expect(screen.getByText('Uppercase').closest('li')).not.toHaveClass('password-check-passed');
  expect(screen.getByText('Lowercase').closest('li')).toHaveClass('password-check-passed');

  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'StrongPass123!' } });
  expect(submitBtn).toBeEnabled();
  expect(screen.getByText('Uppercase').closest('li')).toHaveClass('password-check-passed');
});

test('calls the real signup API with email, username and password, then shows a check-your-email screen', async () => {
  signup.mockResolvedValueOnce({});
  renderSignup();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Username'), { target: { value: 'newuser' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'StrongPass123!' } });
  fireEvent.click(screen.getByRole('button', { name: /sign up/i }));

  await waitFor(() => expect(signup).toHaveBeenCalledWith('user@example.com', 'newuser', 'StrongPass123!'));
  expect(await screen.findByText('Check your email')).toBeInTheDocument();
  expect(screen.getByText('user@example.com')).toBeInTheDocument();
});

test('shows the real backend error message on failed signup, not a generic one', async () => {
  signup.mockRejectedValueOnce({ response: { data: { detail: 'Username already taken' } } });
  renderSignup();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Username'), { target: { value: 'taken' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'StrongPass123!' } });
  fireEvent.click(screen.getByRole('button', { name: /sign up/i }));

  expect(await screen.findByText('Username already taken')).toBeInTheDocument();
});

test('can resend the verification email from the check-your-email screen', async () => {
  signup.mockResolvedValueOnce({});
  resendVerification.mockResolvedValueOnce({ data: { detail: 'Verification email sent. Check your inbox.' } });
  renderSignup();

  fireEvent.change(screen.getByPlaceholderText('Email'), { target: { value: 'user@example.com' } });
  fireEvent.change(screen.getByPlaceholderText('Username'), { target: { value: 'newuser' } });
  fireEvent.change(screen.getByPlaceholderText('Password'), { target: { value: 'StrongPass123!' } });
  fireEvent.click(screen.getByRole('button', { name: /sign up/i }));

  await screen.findByText('Check your email');
  fireEvent.click(screen.getByRole('button', { name: /resend verification email/i }));

  await waitFor(() => expect(resendVerification).toHaveBeenCalledWith('user@example.com'));
  expect(await screen.findByText('Verification email sent. Check your inbox.')).toBeInTheDocument();
});
