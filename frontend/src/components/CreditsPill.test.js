import { screen, waitFor } from '@testing-library/react';
import CreditsPill from './CreditsPill';
import { getMyUploads, getMyStats, getMyCredits } from '../api';
import { renderWithProviders, emptyStats } from '../test-utils/renderWithProviders';

jest.mock('../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

const credits = (total, extra = {}) => ({
  data: {
    free: total, plan: 0, topup: 0, total,
    costs: { image: 1, audio: 1, video: 3, fact_check: 2, geolocate: 1, streetview_verify: 2 },
    ...extra,
  },
});

beforeEach(() => {
  getMyUploads.mockReset();
  getMyStats.mockReset();
  getMyCredits.mockReset();
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

test('shows the real credit balance once it loads', async () => {
  getMyCredits.mockResolvedValue(credits(3));
  renderWithProviders(<CreditsPill />);
  expect(await screen.findByText('3')).toBeInTheDocument();
  expect(screen.getByText(/credits/i)).toBeInTheDocument();
});

test('uses the singular for exactly one credit', async () => {
  getMyCredits.mockResolvedValue(credits(1));
  renderWithProviders(<CreditsPill />);
  expect(await screen.findByText(/^credit$/i)).toBeInTheDocument();
});

test('flags an empty balance so the user knows why checks are blocked', async () => {
  getMyCredits.mockResolvedValue(credits(0));
  renderWithProviders(<CreditsPill />);
  const pill = (await screen.findByText('0')).closest('.credits-pill');
  expect(pill).toHaveClass('credits-pill-empty');
});

test('explains what each check costs in its tooltip', async () => {
  getMyCredits.mockResolvedValue(credits(3));
  renderWithProviders(<CreditsPill />);
  const pill = (await screen.findByText('3')).closest('.credits-pill');
  const tip = pill.getAttribute('data-tooltip');
  expect(tip).toMatch(/video 3/i);
  expect(tip).toMatch(/image 1/i);
});

test('renders nothing instead of crashing when the balance cannot be loaded', async () => {
  getMyCredits.mockRejectedValue(new Error('network'));
  const { container } = renderWithProviders(<CreditsPill />);
  await waitFor(() => expect(getMyCredits).toHaveBeenCalled());
  expect(container.querySelector('.credits-pill')).toBeNull();
});

test('a team member sees only their own remaining allowance, never the pool', async () => {
  getMyCredits.mockResolvedValue(credits(163, {
    spendable: 163,
    team: { name: 'Acme', role: 'member', monthly_limit: 200, used_this_month: 37, remaining: 163 },
  }));
  renderWithProviders(<CreditsPill />);
  expect(await screen.findByText('163')).toBeInTheDocument();
  const tip = screen.getByRole('link').getAttribute('data-tooltip');
  expect(tip).toContain('Your limit: 163 left this month');
  expect(tip).not.toMatch(/pool/i);
});

test('a team member with no personal limit sees "Team credits" and no number', async () => {
  getMyCredits.mockResolvedValue(credits(0, {
    spendable: null,
    team: { name: 'Acme', role: 'member', monthly_limit: null, used_this_month: 0, remaining: null },
  }));
  renderWithProviders(<CreditsPill />);
  expect(await screen.findByText('Team credits')).toBeInTheDocument();
  expect(screen.queryByText(/^\d+$/)).not.toBeInTheDocument();
  const tip = screen.getByRole('link').getAttribute('data-tooltip');
  expect(tip).toContain("using your team's credits");
  expect(tip).not.toMatch(/pool/i);
});

test('a member at their limit sees 0 and the empty style', async () => {
  getMyCredits.mockResolvedValue(credits(0, {
    spendable: 0,
    team: { name: 'Acme', role: 'member', monthly_limit: 5, used_this_month: 5, remaining: 0 },
  }));
  renderWithProviders(<CreditsPill />);
  expect(await screen.findByText('0')).toBeInTheDocument();
  expect(screen.getByRole('link').className).toContain('credits-pill-empty');
});
