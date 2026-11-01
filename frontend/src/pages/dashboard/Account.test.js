import { screen, fireEvent, waitFor, within } from '@testing-library/react';
import Account from './Account';
import {
  getMyUploads, getMyStats, getMyCredits, getMyBilling, getCreditHistory, getPaymentMethod,
  cancelSubscription, resumeSubscription, cancelPendingChange, createPortalSession,
} from '../../api';
import { redirectTo } from '../../utils/navigation';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  getMyBilling: jest.fn(),
  getCreditHistory: jest.fn(),
  getPaymentMethod: jest.fn(),
  cancelSubscription: jest.fn(),
  cancelPendingChange: jest.fn(),
  resumeSubscription: jest.fn(),
  createPortalSession: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));
jest.mock('../../utils/navigation', () => ({ redirectTo: jest.fn() }));

const SUB = {
  plan: 'pro', plan_name: 'Pro', interval: 'month', status: 'active',
  current_period_end: '2026-12-01T00:00:00', cancel_at_period_end: false,
  credits_per_month: 200, rollover_cap: 400,
};
const PAYMENT = {
  id: 1, kind: 'subscription', description: 'Pro plan (monthly)', amount_cents: 2900, currency: 'usd',
  receipt_url: 'https://invoice.stripe.test/i/1', created_at: '2026-11-01T10:00:00',
};

beforeEach(() => {
  [getMyUploads, getMyStats, getMyCredits, getMyBilling, getCreditHistory, getPaymentMethod,
    cancelSubscription, resumeSubscription, cancelPendingChange, createPortalSession, redirectTo].forEach((f) => f.mockReset());
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  getMyCredits.mockResolvedValue({
    data: { free: 2, plan_credits: 150, topup: 20, total: 172, plan: 'pro', costs: {}, features: ['details'] },
  });
  getMyBilling.mockResolvedValue({ data: { subscription: SUB, payments: [PAYMENT] } });
  getCreditHistory.mockResolvedValue({ data: [] });
  getPaymentMethod.mockResolvedValue({ data: { card: { brand: 'visa', last4: '4242', exp_month: 3, exp_year: 2030 } } });
});

test('free account sees the free plan and a link to the plans', async () => {
  getMyBilling.mockResolvedValue({ data: { subscription: null, payments: [] } });
  renderWithProviders(<Account />);
  expect(await screen.findByText('Free plan')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'See plans' })).toHaveAttribute('href', '/dashboard/plans');
  expect(screen.queryByRole('button', { name: 'Cancel plan' })).not.toBeInTheDocument();
});

test('subscribed account sees plan, renewal date and each credit bucket', async () => {
  renderWithProviders(<Account />);
  expect(await screen.findByText('Pro plan')).toBeInTheDocument();
  expect(screen.getByText('Active')).toBeInTheDocument();
  expect(screen.getByText(/Renews on/)).toBeInTheDocument();
  const balances = await screen.findByLabelText('Credit balances');
  expect(await within(balances).findByText('150')).toBeInTheDocument();
  expect(within(balances).getByText('172')).toBeInTheDocument();
});

test('cancelling asks for confirmation first, then cancels and reloads', async () => {
  cancelSubscription.mockResolvedValue({ data: {} });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel plan' }));
  expect(cancelSubscription).not.toHaveBeenCalled();
  getMyBilling.mockResolvedValue({ data: { subscription: { ...SUB, cancel_at_period_end: true }, payments: [] } });
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel' }));
  await waitFor(() => expect(cancelSubscription).toHaveBeenCalled());
  expect(await screen.findByText(/set to end on/)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Keep my plan' })).toBeInTheDocument();
});

test('backing out of the cancel confirmation does nothing', async () => {
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel plan' }));
  fireEvent.click(screen.getByRole('button', { name: 'Keep plan' }));
  expect(cancelSubscription).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: 'Cancel plan' })).toBeInTheDocument();
});

test('a plan set to cancel can be resumed', async () => {
  getMyBilling.mockResolvedValue({ data: { subscription: { ...SUB, cancel_at_period_end: true }, payments: [] } });
  resumeSubscription.mockResolvedValue({ data: {} });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('button', { name: 'Keep my plan' }));
  await waitFor(() => expect(resumeSubscription).toHaveBeenCalled());
});

test('shows the server message when cancelling fails', async () => {
  cancelSubscription.mockRejectedValue({ response: { data: { detail: 'Stripe said no.' } } });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('button', { name: 'Cancel plan' }));
  fireEvent.click(screen.getByRole('button', { name: 'Yes, cancel' }));
  expect(await screen.findByText('Stripe said no.')).toBeInTheDocument();
});

test('warns when the last payment failed', async () => {
  getMyBilling.mockResolvedValue({ data: { subscription: { ...SUB, status: 'past_due' }, payments: [] } });
  renderWithProviders(<Account />);
  expect(await screen.findByText('Payment failed')).toBeInTheDocument();
  expect(screen.getByText(/last payment didn't go through/i)).toBeInTheDocument();
});

test('usage tab lists the credit ledger in plain words with signed amounts', async () => {
  getCreditHistory.mockResolvedValue({ data: [
    { id: 3, bucket: 'plan', amount: -3, reason: 'video', created_at: '2026-11-01T10:00:00' },
    { id: 2, bucket: 'plan', amount: 50, reason: 'plan:starter', created_at: '2026-11-01T09:00:00' },
  ] });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Usage' }));
  expect(await screen.findByText('Video check')).toBeInTheDocument();
  expect(screen.getByText('Starter plan credits')).toBeInTheDocument();
  expect(screen.getByText('-3')).toBeInTheDocument();
  expect(screen.getByText('+50')).toBeInTheDocument();
});

test('usage tab handles an empty ledger', async () => {
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Usage' }));
  expect(await screen.findByText('No credit activity yet.')).toBeInTheDocument();
});

test('payments tab shows the card on file and invoices with receipt links', async () => {
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Payment & invoices' }));
  expect(await screen.findByText('4242')).toBeInTheDocument();
  expect(screen.getByText('Pro plan (monthly)')).toBeInTheDocument();
  expect(screen.getByText('$29')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'View' })).toHaveAttribute('href', 'https://invoice.stripe.test/i/1');
});

test('update payment method opens the Stripe portal', async () => {
  createPortalSession.mockResolvedValue({ data: { url: 'https://billing.stripe.test/p/1' } });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Payment & invoices' }));
  fireEvent.click(await screen.findByRole('button', { name: 'Update payment method' }));
  await waitFor(() => expect(redirectTo).toHaveBeenCalledWith('https://billing.stripe.test/p/1'));
});

test('free account has no payment method button and no invoices', async () => {
  getMyBilling.mockResolvedValue({ data: { subscription: null, payments: [] } });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Payment & invoices' }));
  expect(await screen.findByText('No payment method on file.')).toBeInTheDocument();
  expect(screen.getByText('No payments yet.')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: 'Update payment method' })).not.toBeInTheDocument();
  expect(getPaymentMethod).not.toHaveBeenCalled();
});

test('shows an error instead of crashing when billing cannot be loaded', async () => {
  getMyBilling.mockRejectedValue(new Error('network'));
  renderWithProviders(<Account />);
  expect(await screen.findByText(/could not load your billing details/i)).toBeInTheDocument();
});

test('shows a scheduled downgrade and lets the user keep their plan', async () => {
  getMyBilling.mockResolvedValue({ data: { subscription: {
    ...SUB, pending_change: { plan: 'starter', plan_name: 'Starter', interval: 'month', effective: '2026-12-01T00:00:00' },
  }, payments: [] } });
  cancelPendingChange.mockResolvedValue({ data: {} });
  renderWithProviders(<Account />);
  expect(await screen.findByText(/Switching to/)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'Keep Pro' }));
  await waitFor(() => expect(cancelPendingChange).toHaveBeenCalled());
});

test('a team member does not see the credit bucket breakdown', async () => {
  getMyCredits.mockResolvedValue({ data: { free: 0, plan_credits: 0, topup: 0, total: 163, spendable: 163, plan: 'team', costs: {}, features: [],
    team: { name: 'Acme', role: 'member', monthly_limit: 200, used_this_month: 37, remaining: 163 } } });
  getMyBilling.mockResolvedValue({ data: { subscription: null, payments: [] } });
  renderWithProviders(<Account />);
  await screen.findByText('Free plan');
  expect(screen.queryByLabelText('Credit balances')).not.toBeInTheDocument();
});

test('a non-card payment method such as Stripe Link is shown by its label, not as "no payment method"', async () => {
  getPaymentMethod.mockResolvedValue({ data: { card: { type: 'link', label: 'Stripe Link (umar@example.com)' } } });
  renderWithProviders(<Account />);
  fireEvent.click(await screen.findByRole('tab', { name: 'Payment & invoices' }));
  expect(await screen.findByText('Stripe Link (umar@example.com)')).toBeInTheDocument();
  expect(screen.queryByText('No payment method on file.')).not.toBeInTheDocument();
});
