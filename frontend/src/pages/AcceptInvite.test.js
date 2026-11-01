import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import AcceptInvite from './AcceptInvite';
import { previewTeamInvitation, acceptTeamInvitation } from '../api';

jest.mock('../api', () => ({
  previewTeamInvitation: jest.fn(),
  acceptTeamInvitation: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderPage(isLoggedIn, url = '/accept-invite?token=abc') {
  return render(
    <MemoryRouter initialEntries={[url]}>
      <Routes>
        <Route path="/accept-invite" element={<AcceptInvite isLoggedIn={isLoggedIn} />} />
        <Route path="/dashboard/team" element={<div>team page</div>} />
      </Routes>
    </MemoryRouter>
  );
}

beforeEach(() => {
  previewTeamInvitation.mockReset();
  acceptTeamInvitation.mockReset();
  previewTeamInvitation.mockResolvedValue({ data: { team: 'Acme Newsroom', email: 'sam@x.co' } });
  try { sessionStorage.clear(); } catch (e) { /* ignore */ }
});

test('shows which workspace and email the invitation is for', async () => {
  renderPage(false);
  expect(await screen.findByRole('heading', { name: 'Join Acme Newsroom' })).toBeInTheDocument();
  expect(screen.getByText('sam@x.co')).toBeInTheDocument();
});

test('a logged-out visitor is sent to log in or sign up and the token is kept', async () => {
  renderPage(false);
  const login = await screen.findByRole('link', { name: 'Log in to accept' });
  expect(login).toHaveAttribute('href', '/login');
  expect(screen.getByRole('link', { name: 'Create an account' })).toHaveAttribute('href', '/signup');
  fireEvent.click(login);
  expect(sessionStorage.getItem('pendingTeamInvite')).toBe('abc');
});

test('a logged-in visitor accepts and lands on the team page', async () => {
  acceptTeamInvitation.mockResolvedValue({ data: {} });
  renderPage(true);
  fireEvent.click(await screen.findByRole('button', { name: 'Accept invitation' }));
  await waitFor(() => expect(acceptTeamInvitation).toHaveBeenCalledWith('abc'));
  expect(await screen.findByText('team page')).toBeInTheDocument();
});

test('shows the server message when accepting fails', async () => {
  acceptTeamInvitation.mockRejectedValue({ response: { data: { detail: 'This invitation was sent to a different email address.' } } });
  renderPage(true);
  fireEvent.click(await screen.findByRole('button', { name: 'Accept invitation' }));
  expect(await screen.findByText(/different email address/)).toBeInTheDocument();
});

test('an invalid or expired link shows an error and no actions', async () => {
  previewTeamInvitation.mockRejectedValue({ response: { data: { detail: 'This invitation is invalid or has expired.' } } });
  renderPage(false);
  expect(await screen.findByText(/invalid or has expired/)).toBeInTheDocument();
  expect(screen.queryByRole('link', { name: 'Log in to accept' })).not.toBeInTheDocument();
});

test('a link with no token is reported as incomplete', async () => {
  renderPage(false, '/accept-invite');
  expect(await screen.findByText(/link is incomplete/)).toBeInTheDocument();
  expect(previewTeamInvitation).not.toHaveBeenCalled();
});
