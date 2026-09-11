import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Login from './Login';
import { login } from '../api';

jest.mock('../api', () => ({
  login: jest.fn(),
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
});

test('renders email and password fields with a submit button', () => {
  renderLogin();
  expect(screen.getByPlaceholderText('Email')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Password')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /log in/i })).toBeInTheDocument();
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
