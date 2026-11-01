import { reasonLabel, bucketLabel } from './creditLabels';

test('labels feature charges, refunds and grants in plain words', () => {
  expect(reasonLabel('image')).toBe('Image check');
  expect(reasonLabel('streetview_verify')).toBe('Street View verification');
  expect(reasonLabel('refund:video')).toBe('Refund: video check');
  expect(reasonLabel('signup_free_grant')).toBe('Welcome credits');
  expect(reasonLabel('plan:pro')).toBe('Pro plan credits');
  expect(reasonLabel('plan_monthly_grant')).toBe('Monthly plan credits');
  expect(reasonLabel('plan_expired')).toBe('Plan credits expired');
  expect(reasonLabel('topup:pack_20')).toBe('Credit pack');
  expect(reasonLabel('plan_change:starter->pro')).toBe('Plan change: Starter to Pro');
});

test('falls back to readable text for unknown reasons', () => {
  expect(reasonLabel('some_new_reason')).toBe('Some new reason');
  expect(reasonLabel(null)).toBe('Credit change');
  expect(bucketLabel('topup')).toBe('Top-up');
  expect(bucketLabel('weird')).toBe('weird');
});
