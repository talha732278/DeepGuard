import { useEffect, useState } from 'react';
import { Link, useSearchParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import { getBillingPlans, getMyBilling, createCheckout, changePlan, cancelPendingChange, resumeSubscription, getErrorMessage } from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import { formatPrice } from '../../utils/money';
import { redirectTo } from '../../utils/navigation';
import { formatDate } from '../../utils/dates';

// The webhook that grants credits arrives a moment after Stripe redirects
// the user back, so the balance is re-fetched a few times instead of once.
const POST_CHECKOUT_REFRESHES = 6;
const POST_CHECKOUT_REFRESH_MS = 2000;

function Plans() {
  const { refreshStats, credits } = useDashboard();
  const [searchParams] = useSearchParams();
  const checkoutResult = searchParams.get('checkout');

  const [catalogue, setCatalogue] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [subscription, setSubscription] = useState(null);
  const [interval, setInterval_] = useState('month');
  const [busyKey, setBusyKey] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    getBillingPlans()
      .then((res) => setCatalogue(res.data))
      .catch((err) => setLoadError(getErrorMessage(err, 'Could not load plans. Please try again.')));
    getMyBilling()
      .then((res) => setSubscription(res.data.subscription))
      .catch(() => {});
  }, []);

  useEffect(() => {
    if (checkoutResult !== 'success') return undefined;
    let count = 0;
    refreshStats();
    const timer = window.setInterval(() => {
      count += 1;
      refreshStats();
      getMyBilling().then((res) => setSubscription(res.data.subscription)).catch(() => {});
      if (count >= POST_CHECKOUT_REFRESHES) window.clearInterval(timer);
    }, POST_CHECKOUT_REFRESH_MS);
    return () => window.clearInterval(timer);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [checkoutResult]);

  const startCheckout = async (key, body) => {
    setError('');
    setBusyKey(key);
    try {
      const res = await createCheckout(body);
      redirectTo(res.data.url);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not start checkout. Please try again.'));
      setBusyKey(null);
    }
  };

  const runPlanChange = async (key, fn, failure) => {
    setError('');
    setBusyKey(key);
    try {
      const res = await fn();
      setSubscription(res.data.subscription);
      refreshStats();
    } catch (err) {
      setError(getErrorMessage(err, failure));
    } finally {
      setBusyKey(null);
    }
  };

  const switchPlan = (key, plan, billingInterval, downgrade) => {
    if (downgrade) {
      const when = formatDate(subscription.current_period_end) || 'the end of this billing period';
      const ok = window.confirm(
        `Switch to ${plan.name} on ${when}? You keep ${subscription.plan_name} and all your credits until then.`,
      );
      if (!ok) return;
    }
    runPlanChange(key, () => changePlan(plan.id, billingInterval), 'Could not change your plan. Please try again.');
  };

  if (loadError) return <div className="card"><h2>Plans &amp; Credits</h2><p className="error-message">{loadError}</p></div>;
  if (!catalogue) {
    return (
      <div className="card empty-state">
        <span className="spinner spinner-on-panel" style={{ verticalAlign: -2, marginRight: 8 }} />
        Loading plans…
      </div>
    );
  }

  const paymentsOff = !catalogue.payments_enabled;
  const hasSubscription = subscription && ['active', 'past_due'].includes(subscription.status);
  const pending = hasSubscription ? subscription.pending_change : null;
  // the entry plan (lowest monthly price): what the top-up screen points free users to
  const cheapestPlan = catalogue.plans
    .filter((p) => p.available)
    .sort((a, b) => a.monthly_cents - b.monthly_cents)[0];
  const isDowngradeTo = (plan, billingInterval) => {
    if (!hasSubscription) return false;
    if (plan.credits_per_month !== subscription.credits_per_month) return plan.credits_per_month < subscription.credits_per_month;
    return subscription.interval === 'year' && billingInterval === 'month';
  };

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <div className="card">
        <h2>Plans &amp; Credits</h2>

        {checkoutResult === 'success' && (
          <p className="plans-notice plans-notice-ok">
            Thanks! Your payment went through — your credits will appear in a few seconds.
          </p>
        )}
        {checkoutResult === 'cancelled' && (
          <p className="plans-notice">Checkout cancelled. You haven&apos;t been charged.</p>
        )}
        {paymentsOff && (
          <p className="plans-notice">Payments aren&apos;t enabled on this server yet, so plans can&apos;t be purchased.</p>
        )}
        <p className="plans-hint">
          Free accounts get 3 credits and the verdict, confidence and a short explanation for every check.
          Detailed results (heatmaps, metadata, C2PA, reports) come with a plan. Buying credits alone does not unlock them.
        </p>
        {credits && credits.team && (
          <p className="plans-balance">Your credits come from your team workspace. <Link to="/dashboard/team">See your allowance</Link></p>
        )}
        {credits && !credits.team && (
          <p className="plans-balance">
            You have <b>{credits.total}</b> {credits.total === 1 ? 'credit' : 'credits'}.
            {hasSubscription && <> Current plan: <b>{subscription.plan_name}</b> ({subscription.interval === 'year' ? 'annual' : 'monthly'}). <Link to="/dashboard/account">Manage billing</Link></>}
          </p>
        )}
        {hasSubscription && subscription.cancel_at_period_end && (
          <p className="plans-notice">
            Your {subscription.plan_name} plan is set to end on <b>{formatDate(subscription.current_period_end)}</b>.
            You keep everything until then.{' '}
            <button
              type="button" className="btn account-btn" disabled={busyKey !== null}
              onClick={() => runPlanChange('resume', resumeSubscription, 'Could not resume your plan. Please try again.')}
            >
              Keep my plan
            </button>
          </p>
        )}
        {pending && (
          <p className="plans-notice">
            Switching to <b>{pending.plan_name}</b> ({pending.interval === 'year' ? 'annual' : 'monthly'}) on{' '}
            <b>{formatDate(pending.effective)}</b>. You keep {subscription.plan_name} until then.{' '}
            <button
              type="button" className="btn account-btn" disabled={busyKey !== null}
              onClick={() => runPlanChange('keep', cancelPendingChange, 'Could not cancel the change. Please try again.')}
            >
              Keep {subscription.plan_name}
            </button>
          </p>
        )}
        {error && <p className="error-message analyze-error">{error}</p>}

        <div className="type-toggle plans-interval-toggle" role="group" aria-label="Billing interval">
          <button type="button" className={`type-btn ${interval === 'month' ? 'active' : ''}`} onClick={() => setInterval_('month')}>
            Monthly
          </button>
          <button type="button" className={`type-btn ${interval === 'year' ? 'active' : ''}`} onClick={() => setInterval_('year')}>
            Annual · 2 months free
          </button>
        </div>

        <div className="plans-grid">
          {catalogue.plans.map((plan) => {
            const price = interval === 'year' ? plan.annual_cents : plan.monthly_cents;
            const isCurrent = hasSubscription && subscription.plan === plan.id && subscription.interval === interval;
            const key = `plan-${plan.id}`;
            let label = `Choose ${plan.name}`;
            if (!plan.available) label = 'Coming soon';
            else if (isCurrent) label = 'Current plan';
            const downgrade = isDowngradeTo(plan, interval);
            const isScheduled = !!pending && pending.plan === plan.id && pending.interval === interval;
            if (isScheduled) label = 'Scheduled';
            else if (plan.available && !isCurrent && hasSubscription) label = downgrade ? `Downgrade to ${plan.name}` : `Switch to ${plan.name}`;
            return (
              <div key={plan.id} className={`plan-card${isCurrent ? ' plan-card-current' : ''}`}>
                <h3>{plan.name}</h3>
                <div className="plan-price">
                  {formatPrice(price, catalogue.currency)}
                  <span>/{interval === 'year' ? 'year' : 'month'}</span>
                </div>
                {interval === 'year' && (
                  <div className="plan-price-note">{formatPrice(Math.round(plan.annual_cents / 12), catalogue.currency)}/month, billed yearly</div>
                )}
                <ul className="plan-features">
                  <li><b>{plan.credits_per_month}</b> credits every month</li>
                  <li>Unused credits roll over, up to {plan.rollover_cap}</li>
                  {plan.seats > 1 && <li>{plan.seats} team seats, shared credits, admins see all history</li>}
                  {(plan.features || []).map((label) => <li key={label}>{label}</li>)}
                </ul>
                <button
                  type="button"
                  className="btn analyze-btn"
                  disabled={!plan.available || isCurrent || isScheduled || (downgrade && subscription?.cancel_at_period_end) || paymentsOff || busyKey !== null}
                  onClick={() => (hasSubscription
                    ? switchPlan(key, plan, interval, downgrade)
                    : startCheckout(key, { kind: 'subscription', plan: plan.id, interval }))}
                >
                  {busyKey === key ? (hasSubscription ? 'Switching…' : 'Redirecting…') : label}
                </button>
              </div>
            );
          })}
        </div>
      </div>

      <div className="card">
        <h2>Buy credits</h2>
        <p className="plans-hint">One-time packs that never expire. No subscription needed.</p>
        {!hasSubscription && cheapestPlan && (
          <p className="plans-notice topup-upsell">
            Credit packs add credits but don&apos;t unlock the detailed results (heatmaps, metadata, C2PA, reports).
            {' '}{cheapestPlan.name} is {formatPrice(Math.round(cheapestPlan.monthly_cents / cheapestPlan.credits_per_month), catalogue.currency)} per credit
            and includes them.{' '}
            <button
              type="button" className="btn account-btn" disabled={paymentsOff || busyKey !== null}
              onClick={() => startCheckout('topup-upsell', { kind: 'subscription', plan: cheapestPlan.id, interval: 'month' })}
            >
              {busyKey === 'topup-upsell' ? 'Redirecting…' : `Choose ${cheapestPlan.name}`}
            </button>
          </p>
        )}
        <div className="plans-grid">
          {catalogue.packs.map((pack) => {
            const key = `pack-${pack.id}`;
            return (
              <div key={pack.id} className="plan-card">
                <h3>{pack.credits} credits</h3>
                <div className="plan-price">{formatPrice(pack.price_cents, catalogue.currency)}</div>
                <div className="plan-price-note">{formatPrice(Math.round(pack.price_cents / pack.credits), catalogue.currency)} per credit</div>
                <button
                  type="button"
                  className="btn analyze-btn"
                  disabled={paymentsOff || busyKey !== null}
                  onClick={() => startCheckout(key, { kind: 'topup', pack: pack.id })}
                >
                  {busyKey === key ? 'Redirecting…' : 'Buy'}
                </button>
              </div>
            );
          })}
        </div>
      </div>
    </motion.div>
  );
}

export default Plans;
