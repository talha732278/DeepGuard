import { screen, fireEvent, waitFor } from '@testing-library/react';
import UserMenu from './UserMenu';
import { getMyUploads, getMyStats, changePassword } from '../api';
import { renderWithProviders, emptyStats } from '../test-utils/renderWithProviders';

jest.mock('../api', () => ({
  analyzeImage: jest.fn(),
  analyzeVideo: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  changePassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

beforeEach(() => {
  getMyUploads.mockReset();
  getMyStats.mockReset();
  changePassword.mockReset();
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

async function openMenu() {
  const onLogout = jest.fn();
  renderWithProviders(<UserMenu />, { onLogout });
  await screen.findByText('@testuser');
  fireEvent.click(screen.getByText('@testuser').closest('button'));
  await screen.findByText(emptyStats.email, { selector: '.user-menu-email' });
  return onLogout;
}

test('shows a generated avatar and the real username once stats load', async () => {
  renderWithProviders(<UserMenu />);
  expect(await screen.findByText('@testuser')).toBeInTheDocument();
  expect(screen.getByText('U')).toBeInTheDocument(); // avatar initial from user@example.com
});

test('still renders a usable trigger and Log Out when stats fails to load, instead of disappearing', async () => {
  getMyStats.mockRejectedValue({ response: { data: { detail: 'Could not validate credentials' } } });
  const onLogout = jest.fn();
  renderWithProviders(<UserMenu />, { onLogout });

  const trigger = await screen.findByText('Account');
  fireEvent.click(trigger.closest('button'));

  expect(await screen.findByText('Account info unavailable')).toBeInTheDocument();
  expect(screen.getByText('Could not validate credentials')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /log out/i })).toBeInTheDocument();
});

test('opening the menu shows the account header and Change Password / Log Out actions', async () => {
  await openMenu();
  expect(screen.getByRole('button', { name: /change password/i })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /log out/i })).toBeInTheDocument();
});

test('Change Password toggles a real form open and closed', async () => {
  await openMenu();
  expect(screen.queryByPlaceholderText('Current password')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));
  expect(screen.getByPlaceholderText('Current password')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
  await waitFor(() => expect(screen.queryByPlaceholderText('Current password')).not.toBeInTheDocument());
});

test('the change-password fields have a show/hide toggle', async () => {
  await openMenu();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  const currentInput = screen.getByPlaceholderText('Current password');
  expect(currentInput).toHaveAttribute('type', 'password');

  const toggles = screen.getAllByRole('button', { name: /show password/i });
  expect(toggles).toHaveLength(3);
  fireEvent.click(toggles[0]);
  expect(currentInput).toHaveAttribute('type', 'text');
});

test('mismatched new password and confirmation is caught client-side, without calling the API', async () => {
  await openMenu();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'OldPass123' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'Typo456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  expect(await screen.findByText("New password and confirmation don't match.")).toBeInTheDocument();
  expect(changePassword).not.toHaveBeenCalled();
});

test('a successful password change calls the real API and shows a success message', async () => {
  changePassword.mockResolvedValue({ data: { detail: 'Password updated successfully.' } });
  await openMenu();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'OldPass123' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  await waitFor(() => expect(changePassword).toHaveBeenCalledWith('OldPass123', 'NewPass456'));
  expect(await screen.findByText('Password updated successfully.')).toBeInTheDocument();
});

test('a rejected password change shows the real backend error', async () => {
  changePassword.mockRejectedValue({ response: { data: { detail: 'Current password is incorrect.' } } });
  await openMenu();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'WrongPass' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  expect(await screen.findByText('Current password is incorrect.')).toBeInTheDocument();
});

test('Log Out clears the token and calls onLogout', async () => {
  localStorage.setItem('token', 'fake-token');
  const onLogout = await openMenu();

  // jsdom doesn't implement real navigation; just verify the real logout
  // side effects fire without letting the assignment throw.
  const original = window.location;
  delete window.location;
  window.location = { ...original, href: '' };

  fireEvent.click(screen.getByRole('button', { name: /log out/i }));

  expect(localStorage.getItem('token')).toBeNull();
  expect(onLogout).toHaveBeenCalled();

  window.location = original;
});
