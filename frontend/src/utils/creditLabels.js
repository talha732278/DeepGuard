// Turns the ledger's machine reasons (see backend billing.py / subscriptions.py)
// into something a person can read in the usage history.
const FEATURE_NAMES = {
  image: 'Image check',
  audio: 'Audio check',
  video: 'Video check',
  fact_check: 'Fact check',
  geolocate: 'Geolocation',
  streetview_verify: 'Street View verification',
};

const BUCKET_NAMES = { free: 'Free', plan: 'Plan', topup: 'Top-up' };

function titleCase(text) {
  return text ? text.charAt(0).toUpperCase() + text.slice(1) : text;
}

export function reasonLabel(reason) {
  if (!reason) return 'Credit change';
  if (FEATURE_NAMES[reason]) return FEATURE_NAMES[reason];
  if (reason.startsWith('refund:')) return `Refund: ${reasonLabel(reason.slice(7)).toLowerCase()}`;
  if (reason === 'signup_free_grant') return 'Welcome credits';
  if (reason === 'plan_monthly_grant') return 'Monthly plan credits';
  if (reason === 'plan_expired') return 'Plan credits expired';
  if (reason.startsWith('plan_change:')) {
    const [from, to] = reason.slice(12).split('->');
    return `Plan change: ${titleCase(from)} to ${titleCase(to)}`;
  }
  if (reason.startsWith('plan:')) return `${titleCase(reason.slice(5))} plan credits`;
  if (reason.startsWith('topup:')) return 'Credit pack';
  return titleCase(reason.replace(/_/g, ' '));
}

export function bucketLabel(bucket) {
  return BUCKET_NAMES[bucket] || bucket;
}
