import { useState } from 'react';
import { createCheckout, getErrorMessage } from '../api';
import { redirectTo } from '../utils/navigation';

// Starts a Stripe checkout for a plan straight from a locked panel, so a
// free user is one click from paying instead of hunting through menus.
// Defaults to Starter monthly -- the plan that unlocks everything a free
// account sees walled off (the Plans page offers annual and the others).
export function useUpgrade() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');

  const upgrade = async (plan = 'starter', interval = 'month') => {
    setError('');
    setBusy(true);
    try {
      const res = await createCheckout({ kind: 'subscription', plan, interval });
      redirectTo(res.data.url);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not start checkout. Please try again.'));
      setBusy(false);
    }
  };

  return { upgrade, busy, error };
}
