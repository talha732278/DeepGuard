import { render, screen, fireEvent } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Pricing from './Pricing';
import { getBillingPlans } from '../api';

jest.mock('../api', () => ({ getBillingPlans: jest.fn() }));

const CATALOGUE = {
  data: {
    currency: 'usd',
    plans: [
      { id: 'starter', name: 'Starter', monthly_cents: 1000, annual_cents: 10000, credits_per_month: 50, rollover_cap: 100, seats: 1, available: true,
        features: ['PDF report with QR verification'] },
      { id: 'pro', name: 'Pro', monthly_cents: 2900, annual_cents: 29000, credits_per_month: 200, rollover_cap: 400, seats: 1, available: true,
        features: ['PDF report with QR verification', 'Street View verification'] },
      { id: 'team', name: 'Team', monthly_cents: 9900, annual_cents: 99000, credits_per_month: 1000, rollover_cap: 2000, seats: 5, available: false, features: [] },
    ],
    packs: [{ id: 'pack_20', credits: 20, price_cents: 500 }],
  },
};

const renderPricing = (props = {}) => render(<MemoryRouter><Pricing {...props} /></MemoryRouter>);

beforeEach(() => {
  getBillingPlans.mockReset();
  getBillingPlans.mockResolvedValue(CATALOGUE);
});

test('shows real prices, annual toggle and the free allowance', async () => {
  renderPricing();
  expect(await screen.findByText('$29')).toBeInTheDocument();
  expect(screen.getByText(/3 free credits/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /annual/i }));
  expect(screen.getByText('$290')).toBeInTheDocument();
});

test('logged-out visitors are sent to sign up; logged-in users to the plans page', async () => {
  const { unmount } = renderPricing({ isLoggedIn: false });
  const links = await screen.findAllByRole('link', { name: 'Sign up to choose' });
  expect(links[0]).toHaveAttribute('href', '/signup');
  unmount();
  renderPricing({ isLoggedIn: true });
  const chosen = await screen.findAllByRole('link', { name: /^Choose / });
  expect(chosen[0]).toHaveAttribute('href', '/dashboard/plans');
});

test('Team is shown but cannot be chosen yet', async () => {
  renderPricing();
  expect(await screen.findByRole('button', { name: 'Coming soon' })).toBeDisabled();
});

test('comparison table puts Street View on Pro only', async () => {
  renderPricing();
  const row = (await screen.findByText('Street View verification')).closest('tr');
  const cells = Array.from(row.querySelectorAll('td')).slice(1);
  // Free, Starter, Pro, Team
  expect(cells.map((c) => c.querySelector('svg').getAttribute('aria-label'))).toEqual(
    ['Not included', 'Not included', 'Included', 'Not included'],
  );
});

test('shows an error when the catalogue cannot be loaded', async () => {
  getBillingPlans.mockRejectedValue(new Error('network'));
  renderPricing();
  expect(await screen.findByText(/could not load pricing/i)).toBeInTheDocument();
});
