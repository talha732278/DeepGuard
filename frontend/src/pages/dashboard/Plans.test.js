import { screen, fireEvent, waitFor } from '@testing-library/react';
import Plans from './Plans';
import { getMyUploads, getMyStats, getMyCredits, getBillingPlans, getMyBilling, createCheckout, changePlan, cancelPendingChange, resumeSubscription } from '../../api';
import { redirectTo } from '../../utils/navigation';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  getBillingPlans: jest.fn(),
  getMyBilling: jest.fn(),
  createCheckout: jest.fn(),
  changePlan: jest.fn(),
  cancelPendingChange: jest.fn(),
  resumeSubscription: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));
jest.mock('../../utils/navigation', () => ({ redirectTo: jest.fn() }));

const catalogue = (overrides = {}) => ({
  data: {
    currency: 'usd',
    payments_enabled: true,
    plans: [
      { id: 'starter', name: 'Starter', monthly_cents: 1000, annual_cents: 10000, credits_per_month: 50, rollover_cap: 100, seats: 1, available: true,
        features: ['PDF report with QR verification'] },
      { id: 'pro', name: 'Pro', monthly_cents: 2900, annual_cents: 29000, credits_per_month: 200, rollover_cap: 400, seats: 1, available: true,
        features: ['PDF report with QR verification', 'Street View verification'] },
      { id: 'team', name: 'Team', monthly_cents: 9900, annual_cents: 99000, credits_per_month: 1000, rollover_cap: 2000, seats: 5, available: false },
    ],
    packs: [
      { id: 'pack_20', credits: 20, price_cents: 500 },
      { id: 'pack_60', credits: 60, price_cents: 1300 },
    ],
    ...overrides,
  },
});

beforeEach(() => {
  [getMyUploads, getMyStats, getMyCredits, getBillingPlans, getMyBilling, createCheckout, changePlan, cancelPendingChange, resumeSubscription, redirectTo].forEach((f) => f.mockReset());
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  getMyCredits.mockResolvedValue({ data: { free: 3, plan: 0, topup: 0, total: 3, costs: {} } });
  getBillingPlans.mockResolvedValue(catalogue());
  getMyBilling.mockResolvedValue({ data: { subscription: null, payments: [] } });
});

test('lists the plans with real prices from the catalogue', async () => {
  renderWithProviders(<Plans />);
  expect(await screen.findByText('Starter')).toBeInTheDocument();
  expect(screen.getByText('$10')).toBeInTheDocument();
  expect(screen.getByText('$29')).toBeInTheDocument();
  expect(screen.getByText('$99')).toBeInTheDocument();
});

test('shows rollover and the team seat count', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  expect(screen.getByText(/roll over, up to 100/i)).toBeInTheDocument();
  expect(screen.getByText(/5 team seats/i)).toBeInTheDocument();
});

test('annual toggle switches to yearly prices and shows the monthly equivalent', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  fireEvent.click(screen.getByRole('button', { name: /annual/i }));
  expect(screen.getByText('$100')).toBeInTheDocument();
  expect(screen.getByText('$290')).toBeInTheDocument();
  expect(screen.getByText('$8.33/month, billed yearly')).toBeInTheDocument();
});

test('the Team plan is shown as coming soon and cannot be bought', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Team');
  expect(screen.getByRole('button', { name: 'Coming soon' })).toBeDisabled();
});

test('choosing a plan starts a subscription checkout and redirects to Stripe', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://checkout.stripe.test/abc' } });
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  fireEvent.click(screen.getAllByRole('button', { name: 'Choose Pro' })[0]);
  await waitFor(() => expect(redirectTo).toHaveBeenCalledWith('https://checkout.stripe.test/abc'));
  expect(createCheckout).toHaveBeenCalledWith({ kind: 'subscription', plan: 'pro', interval: 'month' });
});

test('the annual choice is sent as the year interval', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://x.test' } });
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  fireEvent.click(screen.getByRole('button', { name: /annual/i }));
  fireEvent.click(screen.getAllByRole('button', { name: 'Choose Starter' })[0]);
  await waitFor(() => expect(createCheckout).toHaveBeenCalled());
  expect(createCheckout).toHaveBeenCalledWith({ kind: 'subscription', plan: 'starter', interval: 'year' });
});

test('buying a credit pack starts a top-up checkout', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://x.test' } });
  renderWithProviders(<Plans />);
  await screen.findByText('20 credits');
  fireEvent.click(screen.getAllByRole('button', { name: 'Buy' })[0]);
  await waitFor(() => expect(createCheckout).toHaveBeenCalledWith({ kind: 'topup', pack: 'pack_20' }));
});

test('shows the per-credit price of a pack', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('20 credits');
  expect(screen.getByText('$0.25 per credit')).toBeInTheDocument();
});

test('shows the server error and stays on the page when checkout fails', async () => {
  createCheckout.mockRejectedValue({ response: { data: { detail: 'You already have a subscription.' } } });
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  fireEvent.click(screen.getAllByRole('button', { name: 'Choose Starter' })[0]);
  expect(await screen.findByText('You already have a subscription.')).toBeInTheDocument();
  expect(redirectTo).not.toHaveBeenCalled();
  expect(screen.getAllByRole('button', { name: 'Choose Starter' })[0]).not.toBeDisabled();
});

test('disables every purchase and explains why when payments are not configured', async () => {
  getBillingPlans.mockResolvedValue(catalogue({ payments_enabled: false }));
  renderWithProviders(<Plans />);
  expect(await screen.findByText(/payments aren't enabled/i)).toBeInTheDocument();
  expect(screen.getAllByRole('button', { name: 'Choose Starter' })[0]).toBeDisabled();
  screen.getAllByRole('button', { name: 'Buy' }).forEach((b) => expect(b).toBeDisabled());
});

const PRO_SUB = {
  plan: 'pro', plan_name: 'Pro', interval: 'month', status: 'active', credits_per_month: 200,
  current_period_end: '2026-12-01T00:00:00', pending_change: null,
};
const withSub = (sub) => getMyBilling.mockResolvedValue({ data: { subscription: sub, payments: [] } });

test('marks the current plan and offers a switch (never a second checkout) to the others', async () => {
  withSub(PRO_SUB);
  renderWithProviders(<Plans />);
  expect(await screen.findByRole('button', { name: 'Current plan' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Downgrade to Starter' })).toBeEnabled();
  expect(screen.queryByRole('button', { name: /^Choose / })).not.toBeInTheDocument();
});

test('a downgrade asks first, then schedules the change instead of switching now', async () => {
  withSub(PRO_SUB);
  window.confirm = jest.fn(() => true);
  changePlan.mockResolvedValue({ data: { subscription: {
    ...PRO_SUB, pending_change: { plan: 'starter', plan_name: 'Starter', interval: 'month', effective: '2026-12-01T00:00:00' },
  } } });
  renderWithProviders(<Plans />);
  fireEvent.click(await screen.findByRole('button', { name: 'Downgrade to Starter' }));
  expect(window.confirm).toHaveBeenCalledWith(expect.stringContaining('You keep Pro and all your credits until then'));
  await waitFor(() => expect(changePlan).toHaveBeenCalledWith('starter', 'month'));
  expect(createCheckout).not.toHaveBeenCalled();
  expect(await screen.findByText(/Switching to/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Scheduled' })).toBeDisabled();
  expect(screen.getByRole('button', { name: 'Current plan' })).toBeDisabled();
});

test('declining the downgrade confirmation changes nothing', async () => {
  withSub(PRO_SUB);
  window.confirm = jest.fn(() => false);
  renderWithProviders(<Plans />);
  fireEvent.click(await screen.findByRole('button', { name: 'Downgrade to Starter' }));
  expect(changePlan).not.toHaveBeenCalled();
});

test('an upgrade applies at once with no confirmation prompt', async () => {
  withSub({ ...PRO_SUB, plan: 'starter', plan_name: 'Starter', credits_per_month: 50 });
  window.confirm = jest.fn();
  changePlan.mockResolvedValue({ data: { subscription: PRO_SUB } });
  renderWithProviders(<Plans />);
  fireEvent.click(await screen.findByRole('button', { name: 'Switch to Pro' }));
  await waitFor(() => expect(changePlan).toHaveBeenCalledWith('pro', 'month'));
  expect(window.confirm).not.toHaveBeenCalled();
});

test('a queued downgrade can be cancelled from the notice', async () => {
  withSub({ ...PRO_SUB, pending_change: { plan: 'starter', plan_name: 'Starter', interval: 'month', effective: '2026-12-01T00:00:00' } });
  cancelPendingChange.mockResolvedValue({ data: { subscription: PRO_SUB } });
  renderWithProviders(<Plans />);
  fireEvent.click(await screen.findByRole('button', { name: 'Keep Pro' }));
  await waitFor(() => expect(cancelPendingChange).toHaveBeenCalled());
  await waitFor(() => expect(screen.queryByText(/Switching to/)).not.toBeInTheDocument());
});

test('annual to monthly on the same plan counts as a downgrade; monthly to annual does not', async () => {
  withSub({ ...PRO_SUB, interval: 'year' });
  renderWithProviders(<Plans />);
  await screen.findByRole('button', { name: 'Switch to Pro' }).catch(() => {});
  fireEvent.click(screen.getByRole('button', { name: /annual/i }));
  expect(await screen.findByRole('button', { name: 'Current plan' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: /monthly/i }));
  expect(screen.getByRole('button', { name: 'Downgrade to Pro' })).toBeEnabled();
});

test('shows the current credit balance', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  expect(await screen.findByText(/You have/)).toHaveTextContent('You have 3 credits.');
});

test('shows a success message after returning from checkout', async () => {
  renderWithProviders(<Plans />, { route: '/dashboard/plans?checkout=success' });
  expect(await screen.findByText(/payment went through/i)).toBeInTheDocument();
});

test('shows a no-charge message when checkout was cancelled', async () => {
  renderWithProviders(<Plans />, { route: '/dashboard/plans?checkout=cancelled' });
  expect(await screen.findByText(/haven't been charged/i)).toBeInTheDocument();
});

test('shows an error instead of crashing when the plans cannot be loaded', async () => {
  getBillingPlans.mockRejectedValue(new Error('network'));
  renderWithProviders(<Plans />);
  expect(await screen.findByText(/could not load plans/i)).toBeInTheDocument();
});

test('lists what each plan includes, with Street View only on Pro', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  expect(screen.getAllByText('PDF report with QR verification')).toHaveLength(2);
  expect(screen.getAllByText('Street View verification')).toHaveLength(1);
});

test('explains what free accounts get and that credits alone do not unlock details', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('Starter');
  expect(screen.getByText(/Free accounts get 3 credits/)).toBeInTheDocument();
  expect(screen.getByText(/Buying credits alone does not unlock them/)).toBeInTheDocument();
});

test('a plan set to cancel says so on the plans page, blocks downgrades and can be kept', async () => {
  withSub({ ...PRO_SUB, cancel_at_period_end: true });
  resumeSubscription.mockResolvedValue({ data: { subscription: PRO_SUB } });
  renderWithProviders(<Plans />);
  expect(await screen.findByText(/is set to end on/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Downgrade to Starter' })).toBeDisabled();
  fireEvent.click(screen.getByRole('button', { name: 'Keep my plan' }));
  await waitFor(() => expect(resumeSubscription).toHaveBeenCalled());
  await waitFor(() => expect(screen.queryByText(/is set to end on/)).not.toBeInTheDocument());
  expect(screen.getByRole('button', { name: 'Downgrade to Starter' })).toBeEnabled();
});

test('free users see a prompt on the top-up section pointing to the cheapest plan, with real numbers', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://x.test' } });
  renderWithProviders(<Plans />);
  await screen.findByText('20 credits');
  expect(screen.getByText(/don't unlock the detailed results/)).toBeInTheDocument();
  expect(screen.getByText(/Starter is \$0\.20 per credit/)).toBeInTheDocument();
  expect(screen.queryByText(/2\.5/)).not.toBeInTheDocument();
  fireEvent.click(screen.getAllByRole('button', { name: 'Choose Starter' })[1]);
  await waitFor(() => expect(createCheckout).toHaveBeenCalledWith({ kind: 'subscription', plan: 'starter', interval: 'month' }));
});

test('top-up packs stay purchasable for free users', async () => {
  renderWithProviders(<Plans />);
  await screen.findByText('20 credits');
  screen.getAllByRole('button', { name: 'Buy' }).forEach((b) => expect(b).toBeEnabled());
});

test('subscribers do not get the upsell prompt', async () => {
  withSub(PRO_SUB);
  renderWithProviders(<Plans />);
  await screen.findByRole('button', { name: 'Current plan' });
  expect(screen.queryByText(/don't unlock the detailed results/)).not.toBeInTheDocument();
});

test('a team member is pointed at their allowance instead of a credit total', async () => {
  getMyCredits.mockResolvedValue({ data: { free: 0, plan_credits: 0, topup: 0, total: 163, spendable: 163, plan: 'team', costs: {}, features: [],
    team: { name: 'Acme', role: 'member', monthly_limit: 200, used_this_month: 37, remaining: 163 } } });
  renderWithProviders(<Plans />);
  expect(await screen.findByText(/credits come from your team workspace/)).toBeInTheDocument();
  expect(screen.queryByText(/^You have/)).not.toBeInTheDocument();
});
