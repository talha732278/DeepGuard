// Full-page navigation to an external URL (Stripe Checkout). Wrapped so
// tests can mock it -- jsdom can't actually navigate.
export function redirectTo(url) {
  window.location.assign(url);
}
