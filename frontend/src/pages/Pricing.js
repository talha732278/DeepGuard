import { useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import { ShieldCheck, ArrowLeft, Check, Minus } from 'lucide-react';
import { getBillingPlans } from '../api';
import { formatPrice } from '../utils/money';

// Public pricing page. Everything shown comes from the same server-side
// catalogue that checkout validates against, so it can't drift from what
// is actually charged.
function Pricing({ isLoggedIn }) {
  const [catalogue, setCatalogue] = useState(null);
  const [error, setError] = useState('');
  const [interval, setInterval_] = useState('month');

  useEffect(() => {
    getBillingPlans()
      .then((res) => setCatalogue(res.data))
      .catch(() => setError('Could not load pricing from the server. Please try again.'));
  }, []);

  const cta = isLoggedIn ? '/dashboard/plans' : '/signup';
  const ctaLabel = (plan) => {
    if (!plan.available) return 'Coming soon';
    return isLoggedIn ? `Choose ${plan.name}` : 'Sign up to choose';
  };

  const featureRows = catalogue
    ? [...new Set(catalogue.plans.flatMap((p) => p.features || []))]
    : [];

  return (
    <div className="transparency-page">
      <div className="wrap transparency-inner pricing-inner">
        <Link to={isLoggedIn ? '/dashboard' : '/'} className="transparency-back">
          <ArrowLeft size={15} /> {isLoggedIn ? 'Back to Dashboard' : 'Back home'}
        </Link>

        <motion.div
          className="transparency-hero"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
        >
          <div className="kick"><ShieldCheck size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Pricing</div>
          <h1>Start free. Pay when you need the detail.</h1>
          <p className="transparency-subtitle">
            Every account gets 3 free credits and a verdict, confidence and short explanation for each check.
            A plan unlocks the full evidence: heatmaps, metadata, C2PA, PDF reports and more.
            Unused plan credits roll over.
          </p>
        </motion.div>

        {error && <div className="error-message">{error}</div>}
        {!catalogue && !error && <div className="transparency-loading">Loading pricing…</div>}

        {catalogue && (
          <>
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
                return (
                  <div key={plan.id} className="plan-card">
                    <h3>{plan.name}</h3>
                    <div className="plan-price">
                      {formatPrice(price, catalogue.currency)}
                      <span>/{interval === 'year' ? 'year' : 'month'}</span>
                    </div>
                    {interval === 'year' && (
                      <div className="plan-price-note">
                        {formatPrice(Math.round(plan.annual_cents / 12), catalogue.currency)}/month, billed yearly
                      </div>
                    )}
                    <ul className="plan-features">
                      <li><b>{plan.credits_per_month}</b> credits every month</li>
                      <li>Unused credits roll over, up to {plan.rollover_cap}</li>
                      {plan.seats > 1 && <li>{plan.seats} team seats, shared credits</li>}
                    </ul>
                    {plan.available ? (
                      <Link to={cta} className="btn analyze-btn pricing-cta">{ctaLabel(plan)}</Link>
                    ) : (
                      <button type="button" className="btn analyze-btn pricing-cta" disabled>{ctaLabel(plan)}</button>
                    )}
                  </div>
                );
              })}
            </div>

            <section className="transparency-section">
              <div className="kick">Compare</div>
              <h2>What each plan includes</h2>
              <div className="transparency-table-wrap">
                <table className="pricing-table">
                  <thead>
                    <tr>
                      <th>Feature</th>
                      <th>Free</th>
                      {catalogue.plans.map((p) => <th key={p.id}>{p.name}</th>)}
                    </tr>
                  </thead>
                  <tbody>
                    <tr>
                      <td>Credits</td>
                      <td>3 (one-time)</td>
                      {catalogue.plans.map((p) => <td key={p.id}>{p.credits_per_month} / month</td>)}
                    </tr>
                    <tr>
                      <td>Verdict, confidence, short explanation</td>
                      <td><Check size={16} aria-label="Included" /></td>
                      {catalogue.plans.map((p) => <td key={p.id}><Check size={16} aria-label="Included" /></td>)}
                    </tr>
                    {featureRows.map((label) => (
                      <tr key={label}>
                        <td>{label}</td>
                        <td><Minus size={16} aria-label="Not included" /></td>
                        {catalogue.plans.map((p) => (
                          <td key={p.id}>
                            {(p.features || []).includes(label)
                              ? <Check size={16} aria-label="Included" />
                              : <Minus size={16} aria-label="Not included" />}
                          </td>
                        ))}
                      </tr>
                    ))}
                    <tr>
                      <td>Unused credits roll over</td>
                      <td><Minus size={16} aria-label="Not included" /></td>
                      {catalogue.plans.map((p) => <td key={p.id}>up to {p.rollover_cap}</td>)}
                    </tr>
                    <tr>
                      <td>Seats</td>
                      <td>1</td>
                      {catalogue.plans.map((p) => <td key={p.id}>{p.seats}</td>)}
                    </tr>
                  </tbody>
                </table>
              </div>
            </section>

            <section className="transparency-section">
              <div className="kick">Top-ups</div>
              <h2>Need a few more credits?</h2>
              <p className="transparency-note">
                One-time packs that never expire. They add credits but don&apos;t unlock the detailed results; that comes with a plan.
              </p>
              <div className="plans-grid">
                {catalogue.packs.map((pack) => (
                  <div key={pack.id} className="plan-card">
                    <h3>{pack.credits} credits</h3>
                    <div className="plan-price">{formatPrice(pack.price_cents, catalogue.currency)}</div>
                    <div className="plan-price-note">
                      {formatPrice(Math.round(pack.price_cents / pack.credits), catalogue.currency)} per credit
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </>
        )}
      </div>
    </div>
  );
}

export default Pricing;
