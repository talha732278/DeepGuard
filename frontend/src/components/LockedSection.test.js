import { screen, fireEvent, waitFor } from '@testing-library/react';
import LockedSection from './LockedSection';
import { createCheckout, getMyUploads, getMyStats, getMyCredits } from '../api';
import { redirectTo } from '../utils/navigation';
import { renderWithProviders, emptyStats } from '../test-utils/renderWithProviders';

jest.mock('../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  createCheckout: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));
jest.mock('../utils/navigation', () => ({ redirectTo: jest.fn() }));

beforeEach(() => {
  [getMyUploads, getMyStats, getMyCredits, createCheckout, redirectTo].forEach((f) => f.mockReset());
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  getMyCredits.mockResolvedValue({ data: { free: 3, plan: 'free', topup: 0, total: 3, costs: {}, features: [] } });
});

const renderLocked = (props = {}) =>
  renderWithProviders(
    <LockedSection title="C2PA details" description="Who made this file." {...props}>
      <p>decorative placeholder</p>
    </LockedSection>
  );

test('shows the title, the reason and an upgrade button', () => {
  renderLocked();
  expect(screen.getByText('C2PA details')).toBeInTheDocument();
  expect(screen.getByText('Who made this file.')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'Upgrade to Starter' })).toBeInTheDocument();
  expect(screen.getByRole('link', { name: 'See all plans' })).toHaveAttribute('href', '/dashboard/plans');
});

test('hides the blurred preview from assistive tech and keyboard focus', () => {
  renderLocked();
  const preview = screen.getByText('decorative placeholder', { hidden: true }).parentElement;
  expect(preview).toHaveAttribute('aria-hidden', 'true');
  expect(preview).toHaveAttribute('inert');
});

test('the upgrade button goes straight to Stripe checkout for Starter monthly', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://checkout.stripe.test/x' } });
  renderLocked();
  fireEvent.click(screen.getByRole('button', { name: 'Upgrade to Starter' }));
  await waitFor(() => expect(redirectTo).toHaveBeenCalledWith('https://checkout.stripe.test/x'));
  expect(createCheckout).toHaveBeenCalledWith({ kind: 'subscription', plan: 'starter', interval: 'month' });
});

test('a Pro-only wall upgrades to Pro and has no all-plans link', async () => {
  createCheckout.mockResolvedValue({ data: { url: 'https://x.test' } });
  renderLocked({ plan: 'pro' });
  fireEvent.click(screen.getByRole('button', { name: 'Upgrade to Pro' }));
  await waitFor(() => expect(createCheckout).toHaveBeenCalledWith({ kind: 'subscription', plan: 'pro', interval: 'month' }));
  expect(screen.queryByRole('link', { name: 'See all plans' })).not.toBeInTheDocument();
});

test('shows the server error and re-enables the button when checkout fails', async () => {
  createCheckout.mockRejectedValue({ response: { data: { detail: 'You already have a subscription.' } } });
  renderLocked();
  fireEvent.click(screen.getByRole('button', { name: 'Upgrade to Starter' }));
  expect(await screen.findByText('You already have a subscription.')).toBeInTheDocument();
  expect(redirectTo).not.toHaveBeenCalled();
  expect(screen.getByRole('button', { name: 'Upgrade to Starter' })).not.toBeDisabled();
});

test('renders its children untouched when not locked', () => {
  renderLocked({ locked: false });
  expect(screen.getByText('decorative placeholder')).toBeInTheDocument();
  expect(screen.queryByRole('button', { name: /upgrade/i })).not.toBeInTheDocument();
});
