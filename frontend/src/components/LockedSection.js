import { Link } from 'react-router-dom';
import { Lock } from 'lucide-react';
import { useUpgrade } from '../hooks/useUpgrade';

const PLAN_NAMES = { starter: 'Starter', pro: 'Pro' };

// A paid panel shown blurred, with an upgrade button on top. The content
// underneath is a decorative placeholder (or the page's own inert UI) --
// the server never sends a free account the real data, so there is nothing
// to recover from the DOM or the network tab.
function LockedSection({ title, description, plan = 'starter', locked = true, compact = false, children }) {
  const { upgrade, busy, error } = useUpgrade();
  if (!locked) return children;

  const planName = PLAN_NAMES[plan] || 'Starter';
  return (
    <div className={`locked-section${compact ? ' locked-section-compact' : ''}`}>
      <div className="locked-section-preview" aria-hidden="true" inert>
        {children}
      </div>
      <div className="locked-section-overlay" role="group" aria-label={`${title} (locked)`}>
        <Lock size={compact ? 16 : 22} aria-hidden="true" />
        <strong>{title}</strong>
        {description && <p>{description}</p>}
        <button type="button" className="btn analyze-btn" onClick={() => upgrade(plan)} disabled={busy}>
          {busy ? 'Redirecting…' : `Upgrade to ${planName}`}
        </button>
        {plan === 'starter' && <Link to="/dashboard/plans" className="locked-section-link">See all plans</Link>}
        {error && <p className="error-message">{error}</p>}
      </div>
    </div>
  );
}

export default LockedSection;
