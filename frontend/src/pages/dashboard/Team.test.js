import { screen, fireEvent, waitFor } from '@testing-library/react';
import Team from './Team';
import {
  getMyUploads, getMyStats, getMyCredits, getTeam, createTeam, inviteToTeam, revokeTeamInvitation,
  acceptTeamInvitation, setMemberLimit, removeTeamMember, leaveTeam, getTeamUploads,
} from '../../api';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  getTeam: jest.fn(),
  createTeam: jest.fn(),
  inviteToTeam: jest.fn(),
  revokeTeamInvitation: jest.fn(),
  acceptTeamInvitation: jest.fn(),
  setMemberLimit: jest.fn(),
  removeTeamMember: jest.fn(),
  leaveTeam: jest.fn(),
  getTeamUploads: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

const MEMBERS = [
  { user_id: 1, username: 'olivia', email: 'olivia@x.co', role: 'admin', is_owner: true, is_you: true, monthly_cap: null, used_this_month: 4 },
  { user_id: 2, username: 'sam', email: 'sam@x.co', role: 'member', is_owner: false, is_you: false, monthly_cap: 10, used_this_month: 7 },
];
const teamData = (overrides = {}) => ({
  can_create: false,
  team: {
    id: 1, name: 'Acme Newsroom', role: 'admin', is_admin: true, is_owner: true, seats: 5, plan_active: true,
    members: MEMBERS,
    invitations: [{ id: 9, email: 'new@x.co', role: 'member', expires_at: '2026-11-08T00:00:00' }],
    me: { monthly_limit: null, used_this_month: 0, remaining: null, resets_on: '2026-12-01T00:00:00' },
    ...overrides,
  },
});
const ALL = [getMyUploads, getMyStats, getMyCredits, getTeam, createTeam, inviteToTeam, revokeTeamInvitation,
  acceptTeamInvitation, setMemberLimit, removeTeamMember, leaveTeam, getTeamUploads];

beforeEach(() => {
  ALL.forEach((f) => f.mockReset());
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  getMyCredits.mockResolvedValue({ data: { free: 0, plan_credits: 800, topup: 0, total: 800, plan: 'team', costs: {}, features: [] } });
  getTeam.mockResolvedValue({ data: teamData() });
  window.confirm = jest.fn(() => true);
  try { sessionStorage.clear(); } catch (e) { /* ignore */ }
});

test('someone without a Team plan is pointed at the plans page', async () => {
  getTeam.mockResolvedValue({ data: { team: null, can_create: false } });
  renderWithProviders(<Team />);
  expect(await screen.findByRole('link', { name: 'See the Team plan' })).toHaveAttribute('href', '/dashboard/plans');
});

test('a Team subscriber without a workspace can create one', async () => {
  getTeam.mockResolvedValue({ data: { team: null, can_create: true } });
  createTeam.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  fireEvent.change(await screen.findByLabelText('Workspace name'), { target: { value: 'Acme Newsroom' } });
  fireEvent.click(screen.getByRole('button', { name: 'Create workspace' }));
  await waitFor(() => expect(createTeam).toHaveBeenCalledWith('Acme Newsroom'));
  expect(await screen.findByText('Acme Newsroom')).toBeInTheDocument();
});

test('admin sees seats, shared credits, members with usage and pending invitations', async () => {
  renderWithProviders(<Team />);
  expect(await screen.findByText(/2 of 5 seats used/)).toBeInTheDocument();
  expect(screen.getByText(/\(1 pending\)/)).toBeInTheDocument();
  expect(screen.getByText('800')).toBeInTheDocument();
  expect(screen.getByText('sam')).toBeInTheDocument();
  expect(screen.getByText('7 / 10')).toBeInTheDocument();
  expect(screen.getByText(/new@x.co/)).toBeInTheDocument();
});

test('inviting someone sends only the email (everyone joins as a member), then clears the field', async () => {
  inviteToTeam.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  expect(screen.queryByLabelText('Role for the invitation')).not.toBeInTheDocument();
  fireEvent.change(await screen.findByLabelText('Email to invite'), { target: { value: 'amy@x.co' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send invitation' }));
  await waitFor(() => expect(inviteToTeam).toHaveBeenCalledWith('amy@x.co'));
  expect(await screen.findByText('Invitation sent to amy@x.co.')).toBeInTheDocument();
  expect(screen.getByLabelText('Email to invite')).toHaveValue('');
});

test('shows the server message when an invitation is refused', async () => {
  inviteToTeam.mockRejectedValue({ response: { data: { detail: 'All 5 seats are in use.' } } });
  renderWithProviders(<Team />);
  fireEvent.change(await screen.findByLabelText('Email to invite'), { target: { value: 'amy@x.co' } });
  fireEvent.click(screen.getByRole('button', { name: 'Send invitation' }));
  expect(await screen.findByText('All 5 seats are in use.')).toBeInTheDocument();
});

test('revoking an invitation calls the API', async () => {
  revokeTeamInvitation.mockResolvedValue({ data: teamData({ invitations: [] }) });
  renderWithProviders(<Team />);
  fireEvent.click(await screen.findByRole('button', { name: 'Revoke' }));
  await waitFor(() => expect(revokeTeamInvitation).toHaveBeenCalledWith(9));
});

test('the limit is saved with an explicit Save button, which is only enabled after a change', async () => {
  setMemberLimit.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  const cap = await screen.findByLabelText('Monthly limit for sam@x.co');
  const save = screen.getByRole('button', { name: 'Save limit for sam@x.co' });
  expect(cap).toHaveValue('10');
  expect(save).toBeDisabled();
  fireEvent.change(cap, { target: { value: '200' } });
  expect(save).toBeEnabled();
  fireEvent.click(save);
  await waitFor(() => expect(setMemberLimit).toHaveBeenCalledWith(2, 200));
  expect(await screen.findByText('Saved')).toBeInTheDocument();
});

test('typing a limit does not save it by itself (no save on blur)', async () => {
  renderWithProviders(<Team />);
  const cap = await screen.findByLabelText('Monthly limit for sam@x.co');
  fireEvent.change(cap, { target: { value: '99' } });
  fireEvent.blur(cap);
  expect(setMemberLimit).not.toHaveBeenCalled();
});

test('Enter saves the limit', async () => {
  setMemberLimit.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  const cap = await screen.findByLabelText('Monthly limit for sam@x.co');
  fireEvent.change(cap, { target: { value: '50' } });
  fireEvent.keyDown(cap, { key: 'Enter' });
  await waitFor(() => expect(setMemberLimit).toHaveBeenCalledWith(2, 50));
});

test('clearing the box and saving removes the limit (null); 0 is a valid limit', async () => {
  setMemberLimit.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  const cap = await screen.findByLabelText('Monthly limit for sam@x.co');
  fireEvent.change(cap, { target: { value: '' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save limit for sam@x.co' }));
  await waitFor(() => expect(setMemberLimit).toHaveBeenCalledWith(2, null));
  fireEvent.change(cap, { target: { value: '0' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save limit for sam@x.co' }));
  await waitFor(() => expect(setMemberLimit).toHaveBeenCalledWith(2, 0));
});

test('an invalid limit shows a message and cannot be saved', async () => {
  renderWithProviders(<Team />);
  const cap = await screen.findByLabelText('Monthly limit for sam@x.co');
  fireEvent.change(cap, { target: { value: 'lots' } });
  expect(screen.getByText('Whole numbers only')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Save limit for sam@x.co' })).toBeDisabled();
});

test('a failed save shows the server message and no "Saved" tick', async () => {
  setMemberLimit.mockRejectedValue({ response: { data: { detail: 'Enter a whole number of credits, 0 or more.' } } });
  renderWithProviders(<Team />);
  fireEvent.change(await screen.findByLabelText('Monthly limit for sam@x.co'), { target: { value: '5' } });
  fireEvent.click(screen.getByRole('button', { name: 'Save limit for sam@x.co' }));
  expect(await screen.findByText('Enter a whole number of credits, 0 or more.')).toBeInTheDocument();
  expect(screen.queryByText('Saved')).not.toBeInTheDocument();
});

test('usage shows against the limit with a progress bar that warns near it and when over', async () => {
  getTeam.mockResolvedValue({ data: teamData({ members: [
    MEMBERS[0],
    { ...MEMBERS[1], monthly_cap: 10, used_this_month: 9 },
  ] }) });
  renderWithProviders(<Team />);
  expect(await screen.findByText('9 / 10')).toBeInTheDocument();
  const bar = screen.getByRole('progressbar', { name: 'Monthly usage' });
  expect(bar).toHaveAttribute('aria-valuenow', '9');
  expect(bar.firstChild.className).toContain('team-bar-warn');
});

test('the owner row has no limit box and no remove button; there is no role control anywhere', async () => {
  renderWithProviders(<Team />);
  await screen.findByText('sam');
  expect(screen.queryByLabelText('Monthly limit for olivia@x.co')).not.toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: 'Remove' })).toHaveLength(1);
  expect(screen.queryByRole('combobox')).not.toBeInTheDocument();
  expect(screen.getByText('Owner')).toBeInTheDocument();
});

test('removing a member goes through the API', async () => {
  removeTeamMember.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));
  await waitFor(() => expect(removeTeamMember).toHaveBeenCalledWith(2));
});

test('declining the remove confirmation does nothing', async () => {
  window.confirm = jest.fn(() => false);
  renderWithProviders(<Team />);
  fireEvent.click(await screen.findByRole('button', { name: 'Remove' }));
  expect(removeTeamMember).not.toHaveBeenCalled();
});

test('a plain member sees the roster but no usage, invite form or admin controls, and can leave', async () => {
  getTeam.mockResolvedValue({ data: teamData({
    role: 'member', is_admin: false, is_owner: false, invitations: [],
    members: MEMBERS.map(({ monthly_cap, used_this_month, ...m }) => m),
  }) });
  leaveTeam.mockResolvedValue({ data: { team: null, can_create: false } });
  renderWithProviders(<Team />);
  expect(await screen.findByText('sam')).toBeInTheDocument();
  expect(screen.queryByText('Used this month')).not.toBeInTheDocument();
  expect(screen.queryByLabelText('Email to invite')).not.toBeInTheDocument();
  expect(screen.queryByRole('tab', { name: 'Team history' })).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Leave workspace' }));
  await waitFor(() => expect(leaveTeam).toHaveBeenCalled());
});

test('the owner cannot leave their own workspace (no leave button)', async () => {
  renderWithProviders(<Team />);
  await screen.findByText('sam');
  expect(screen.queryByRole('button', { name: 'Leave workspace' })).not.toBeInTheDocument();
});

test('admins can open the team history', async () => {
  getTeamUploads.mockResolvedValue({ data: [
    { id: 1, uploaded_at: '2026-11-01T10:00:00', owner_username: 'sam', owner_email: 'sam@x.co', filename: 'clip.mp4', verdict: 'FAKE', confidence: 91.2 },
  ] });
  renderWithProviders(<Team />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Team history' }));
  expect(await screen.findByText('clip.mp4')).toBeInTheDocument();
  expect(screen.getByText('91%')).toBeInTheDocument();
});

test('warns when the workspace plan is no longer active', async () => {
  getTeam.mockResolvedValue({ data: teamData({ plan_active: false }) });
  renderWithProviders(<Team />);
  expect(await screen.findByText(/Team plan isn't active/)).toBeInTheDocument();
});

test('finishes an invitation that was parked before login', async () => {
  sessionStorage.setItem('pendingTeamInvite', 'tok123');
  acceptTeamInvitation.mockResolvedValue({ data: teamData() });
  renderWithProviders(<Team />);
  await waitFor(() => expect(acceptTeamInvitation).toHaveBeenCalledWith('tok123'));
  expect(await screen.findByText('You joined the workspace.')).toBeInTheDocument();
  expect(sessionStorage.getItem('pendingTeamInvite')).toBeNull();
});

test('shows an error instead of crashing when the team cannot be loaded', async () => {
  getTeam.mockRejectedValue(new Error('network'));
  renderWithProviders(<Team />);
  expect(await screen.findByText(/could not load your team/i)).toBeInTheDocument();
});

test('a parked invitation is only sent once even if the effect runs twice', async () => {
  sessionStorage.setItem('pendingTeamInvite', 'tok999');
  acceptTeamInvitation.mockResolvedValue({ data: teamData() });
  const { unmount } = renderWithProviders(<Team />);
  await waitFor(() => expect(acceptTeamInvitation).toHaveBeenCalledTimes(1));
  unmount();
  renderWithProviders(<Team />);   // a remount must not resend the used token
  await screen.findByText('Acme Newsroom');
  expect(acceptTeamInvitation).toHaveBeenCalledTimes(1);
});

const memberView = (me) => ({ data: teamData({
  role: 'member', is_admin: false, is_owner: false, invitations: [],
  members: MEMBERS.map(({ monthly_cap, used_this_month, ...m }) => m),
  me,
}) });

test('a member with a limit sees their allowance, usage and reset date', async () => {
  getTeam.mockResolvedValue(memberView({ monthly_limit: 200, used_this_month: 37, remaining: 163, resets_on: '2026-12-01T00:00:00' }));
  renderWithProviders(<Team />);
  const line = await screen.findByTestId('my-allowance');
  expect(line).toHaveTextContent('Your monthly limit: 200 credits');
  expect(line).toHaveTextContent('Used: 37');
  expect(line).toHaveTextContent(/Resets on/);
});

test('a member without a limit is told so', async () => {
  getTeam.mockResolvedValue(memberView({ monthly_limit: null, used_this_month: 0, remaining: null, resets_on: '2026-12-01T00:00:00' }));
  renderWithProviders(<Team />);
  expect(await screen.findByTestId('my-allowance')).toHaveTextContent('You have no personal monthly limit.');
});

test('members never see the shared credit total; the owner does', async () => {
  getMyCredits.mockResolvedValue({ data: { free: 0, plan_credits: 0, topup: 0, total: 163, spendable: 163, plan: 'team', costs: {}, features: [],
    team: { name: 'Acme', role: 'member', monthly_limit: 200, used_this_month: 37, remaining: 163 } } });
  getTeam.mockResolvedValue(memberView({ monthly_limit: 200, used_this_month: 37, remaining: 163, resets_on: '2026-12-01T00:00:00' }));
  renderWithProviders(<Team />);
  await screen.findByTestId('my-allowance');
  expect(screen.queryByText(/Shared credits/)).not.toBeInTheDocument();
});

test('the owner sees the shared credit total on the Team page', async () => {
  renderWithProviders(<Team />);
  expect(await screen.findByText(/Shared credits:/)).toBeInTheDocument();
});
