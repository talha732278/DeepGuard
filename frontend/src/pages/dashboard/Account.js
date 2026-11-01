import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  getMyBilling, getCreditHistory, getPaymentMethod,
  cancelSubscription, resumeSubscription, cancelPendingChange, createPortalSession, getErrorMessage,
} from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import { formatPrice } from '../../utils/money';
import { redirectTo } from '../../utils/navigation';
import { reasonLabel, bucketLabel } from '../../utils/creditLabels';

const TABS = [
  { id: 'overview', label: 'Overview' },
  { id: 'usage', label: 'Usage' },
  { id: 'payments', label: 'Payment & invoices' },
];

function formatDate(value) {
  if (!value) return '';
  // the API sends naive UTC timestamps
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

function cardBrand(brand) {
  if (!brand) return 'Card';
  return brand.charAt(0).toUpperCase() + brand.slice(1);
}

const STATUS_TEXT = { active: 'Active', past_due: 'Payment failed', canceled: 'Canceled' };

function Overview({ subscription, credits, onChanged }) {
  const [confirming, setConfirming] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const run = async (action) => {
    setError('');
    setBusy(true);
    try {
      await action();
      setConfirming(false);
      await onChanged();
    } catch (err) {
      setError(getErrorMessage(err, 'Something went wrong. Please try again.'));
    } finally {
      setBusy(false);
    }
  };

  const live = subscription && ['active', 'past_due'].includes(subscription.status);
  const billedEvery = subscription?.interval === 'year' ? 'annual' : 'monthly';

  return (
    <>
      <div className="account-plan">
        {live ? (
          <>
            <div className="account-plan-head">
              <h3>{subscription.plan_name} plan</h3>
              <span className={`account-badge account-badge-${subscription.status}`}>
                {STATUS_TEXT[subscription.status] || subscription.status}
              </span>
            </div>
            <p className="account-plan-line">
              {subscription.credits_per_month} credits every month, billed {billedEvery}.
              {' '}Unused credits roll over, up to {subscription.rollover_cap}.
            </p>
            {subscription.cancel_at_period_end ? (
              <p className="plans-notice">
                Your plan is set to end on <b>{formatDate(subscription.current_period_end)}</b>. You keep everything until then.
              </p>
            ) : (
              subscription.current_period_end && (
                <p className="account-plan-line">Renews on <b>{formatDate(subscription.current_period_end)}</b>.</p>
              )
            )}
            {subscription.pending_change && (
              <p className="plans-notice">
                Switching to <b>{subscription.pending_change.plan_name}</b> ({subscription.pending_change.interval === 'year' ? 'annual' : 'monthly'}) on{' '}
                <b>{formatDate(subscription.pending_change.effective)}</b>. You keep {subscription.plan_name} until then.{' '}
                <button type="button" className="btn account-btn" disabled={busy} onClick={() => run(cancelPendingChange)}>
                  Keep {subscription.plan_name}
                </button>
              </p>
            )}
            {subscription.status === 'past_due' && (
              <p className="plans-notice">
                Your last payment didn&apos;t go through. Update your payment method under Payment &amp; invoices to keep your plan.
              </p>
            )}
            <div className="account-actions">
              <Link to="/dashboard/plans" className="btn account-btn">Change plan</Link>
              {subscription.cancel_at_period_end ? (
                <button type="button" className="btn account-btn" disabled={busy} onClick={() => run(resumeSubscription)}>
                  {busy ? 'Working…' : 'Keep my plan'}
                </button>
              ) : confirming ? (
                <span className="account-confirm">
                  <span>Cancel at the end of this billing period?</span>
                  <button type="button" className="btn account-btn account-btn-danger" disabled={busy} onClick={() => run(cancelSubscription)}>
                    {busy ? 'Working…' : 'Yes, cancel'}
                  </button>
                  <button type="button" className="btn account-btn" disabled={busy} onClick={() => setConfirming(false)}>
                    Keep plan
                  </button>
                </span>
              ) : (
                <button type="button" className="btn account-btn" onClick={() => setConfirming(true)}>Cancel plan</button>
              )}
            </div>
          </>
        ) : (
          <>
            <div className="account-plan-head">
              <h3>Free plan</h3>
            </div>
            <p className="account-plan-line">
              You get a verdict, confidence and a short explanation for each check. Detailed results come with a plan.
            </p>
            <div className="account-actions">
              <Link to="/dashboard/plans" className="btn analyze-btn account-btn">See plans</Link>
            </div>
          </>
        )}
        {error && <p className="error-message analyze-error">{error}</p>}
      </div>

      {credits && !credits.team && (
        <div className="account-balances" aria-label="Credit balances">
          <div><span>Free</span><b>{credits.free}</b></div>
          <div><span>Plan</span><b>{credits.plan_credits}</b></div>
          <div><span>Top-up</span><b>{credits.topup}</b></div>
          <div className="account-balance-total"><span>Total</span><b>{credits.total}</b></div>
        </div>
      )}
      <p className="plans-hint account-hint">
        Credits are used in this order: free, then plan, then top-up. Top-up credits never expire.
        {' '}<Link to="/dashboard/plans">Buy more credits</Link>
      </p>
    </>
  );
}

function Usage() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    getCreditHistory(100)
      .then((res) => setRows(res.data))
      .catch((err) => setError(getErrorMessage(err, 'Could not load your usage history.')));
  }, []);

  if (error) return <p className="error-message">{error}</p>;
  if (!rows) return <p className="plans-hint">Loading…</p>;
  if (rows.length === 0) return <p className="plans-hint">No credit activity yet.</p>;

  return (
    <div className="account-table-wrap">
      <table className="account-table">
        <thead>
          <tr><th>Date</th><th>Activity</th><th>Credits</th><th>From</th></tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <tr key={row.id}>
              <td>{formatDate(row.created_at)}</td>
              <td>{reasonLabel(row.reason)}</td>
              <td className={row.amount > 0 ? 'account-plus' : 'account-minus'}>
                {row.amount > 0 ? `+${row.amount}` : row.amount}
              </td>
              <td>{bucketLabel(row.bucket)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Payments({ payments, canManageCard }) {
  const [card, setCard] = useState(undefined); // undefined = loading, null = none
  const [error, setError] = useState('');
  const [opening, setOpening] = useState(false);

  useEffect(() => {
    if (!canManageCard) { setCard(null); return; }
    getPaymentMethod()
      .then((res) => setCard(res.data.card))
      .catch(() => setCard(null));
  }, [canManageCard]);

  const openPortal = async () => {
    setError('');
    setOpening(true);
    try {
      const res = await createPortalSession();
      redirectTo(res.data.url);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not open the payment page. Please try again.'));
      setOpening(false);
    }
  };

  return (
    <>
      <h3 className="account-subhead">Payment method</h3>
      {card === undefined && <p className="plans-hint">Loading…</p>}
      {card === null && <p className="plans-hint">No payment method on file.</p>}
      {card && card.last4 && (
        <p className="account-card">
          <b>{cardBrand(card.brand)}</b> ending in <b>{card.last4}</b>
          {card.exp_month && <span> · expires {String(card.exp_month).padStart(2, '0')}/{card.exp_year}</span>}
        </p>
      )}
      {card && !card.last4 && <p className="account-card"><b>{card.label}</b></p>}
      {canManageCard && (
        <button type="button" className="btn account-btn" disabled={opening} onClick={openPortal}>
          {opening ? 'Opening…' : 'Update payment method'}
        </button>
      )}
      {error && <p className="error-message analyze-error">{error}</p>}

      <h3 className="account-subhead">Invoices</h3>
      {payments.length === 0 ? (
        <p className="plans-hint">No payments yet.</p>
      ) : (
        <div className="account-table-wrap">
          <table className="account-table">
            <thead>
              <tr><th>Date</th><th>Description</th><th>Amount</th><th>Receipt</th></tr>
            </thead>
            <tbody>
              {payments.map((p) => (
                <tr key={p.id}>
                  <td>{formatDate(p.created_at)}</td>
                  <td>{p.description}</td>
                  <td>{formatPrice(p.amount_cents, p.currency)}</td>
                  <td>
                    {p.receipt_url
                      ? <a href={p.receipt_url} target="_blank" rel="noreferrer">View</a>
                      : '—'}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </>
  );
}

function Account() {
  const { credits, refreshStats } = useDashboard();
  const [tab, setTab] = useState('overview');
  const [billing, setBilling] = useState(null);
  const [loadError, setLoadError] = useState('');

  const load = useCallback(async () => {
    try {
      const res = await getMyBilling();
      setBilling(res.data);
      setLoadError('');
    } catch (err) {
      setLoadError(getErrorMessage(err, 'Could not load your billing details. Please try again.'));
    }
    refreshStats();
  }, [refreshStats]);

  useEffect(() => { load(); }, [load]);

  const subscription = billing?.subscription || null;
  const live = !!subscription && ['active', 'past_due'].includes(subscription.status);

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <div className="card">
        <h2>Account &amp; Billing</h2>
        <div className="type-toggle account-tabs" role="tablist" aria-label="Account sections">
          {TABS.map((t) => (
            <button
              key={t.id}
              type="button"
              role="tab"
              aria-selected={tab === t.id}
              className={`type-btn ${tab === t.id ? 'active' : ''}`}
              onClick={() => setTab(t.id)}
            >
              {t.label}
            </button>
          ))}
        </div>

        {loadError && <p className="error-message">{loadError}</p>}
        {!billing && !loadError && <p className="plans-hint">Loading…</p>}
        {billing && tab === 'overview' && <Overview subscription={subscription} credits={credits} onChanged={load} />}
        {billing && tab === 'usage' && <Usage />}
        {billing && tab === 'payments' && <Payments payments={billing.payments || []} canManageCard={live} />}
      </div>
    </motion.div>
  );
}

export default Account;
