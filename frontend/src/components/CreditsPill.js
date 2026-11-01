import { Link } from 'react-router-dom';
import { Coins } from 'lucide-react';
import { useDashboard } from '../context/DashboardContext';

const COST_LABELS = [
  ['image', 'Image'],
  ['audio', 'Audio'],
  ['video', 'Video'],
  ['fact_check', 'Fact check'],
  ['geolocate', 'Geolocation'],
  ['streetview_verify', 'Street View verify'],
];

// Live credit balance for the topbar. Shows nothing until the balance has
// really loaded (or if it can't), rather than a made-up number.
function CreditsPill() {
  const { credits } = useDashboard();
  if (!credits) return null;

  // A team member can spend the shared pool only up to their own monthly
  // allowance, so the pill shows the lower of the two.
  // null spendable on a team member = no personal limit: no number is shown
  // (the pool figure is the owner's business, not the member's).
  const isTeamMember = !!credits.team;
  const shown = isTeamMember ? credits.spendable : credits.total;
  let tooltip = 'Credits per check: ' + COST_LABELS
    .filter(([key]) => credits.costs?.[key] != null)
    .map(([key, label]) => `${label} ${credits.costs[key]}`)
    .join(' · ');
  if (isTeamMember && credits.team.monthly_limit != null) {
    tooltip = `Your limit: ${credits.team.remaining} left this month. ${tooltip}`;
  } else if (isTeamMember) {
    tooltip = `You're using your team's credits. ${tooltip}`;
  }

  return (
    <Link
      to="/dashboard/plans"
      className={`credits-pill${shown === 0 ? ' credits-pill-empty' : ''}`}
      data-tooltip={tooltip}
    >
      <Coins size={15} aria-hidden="true" />
      {shown == null
        ? <b>Team credits</b>
        : <><b>{shown}</b><span>{shown === 1 ? 'credit' : 'credits'}</span></>}
    </Link>
  );
}

export default CreditsPill;
