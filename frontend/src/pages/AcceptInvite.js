import { useEffect, useState } from 'react';
import { Link, useNavigate, useSearchParams } from 'react-router-dom';
import { ShieldCheck } from 'lucide-react';
import { previewTeamInvitation, acceptTeamInvitation, getErrorMessage } from '../api';
import { PENDING_INVITE_KEY } from './dashboard/Team';

// Public landing page for the link in an invitation email. Logged-in
// visitors can accept straight away; everyone else is asked to log in or
// sign up with the invited address, and the token is kept for the Team
// page to finish accepting afterwards.
function AcceptInvite({ isLoggedIn }) {
  const [searchParams] = useSearchParams();
  const token = searchParams.get('token');
  const navigate = useNavigate();
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!token) { setError('This invitation link is incomplete.'); return; }
    previewTeamInvitation(token)
      .then((res) => setPreview(res.data))
      .catch((err) => setError(getErrorMessage(err, 'This invitation is invalid or has expired.')));
  }, [token]);

  const rememberToken = () => {
    try { sessionStorage.setItem(PENDING_INVITE_KEY, token); } catch (e) { /* storage blocked */ }
  };

  const accept = async () => {
    setBusy(true);
    setError('');
    try {
      await acceptTeamInvitation(token);
      navigate('/dashboard/team');
    } catch (err) {
      setError(getErrorMessage(err, 'Could not accept the invitation.'));
      setBusy(false);
    }
  };

  return (
    <div className="transparency-page">
      <div className="wrap transparency-inner" style={{ maxWidth: 560 }}>
        <div className="kick"><ShieldCheck size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Team invitation</div>
        {error && <div className="error-message">{error}</div>}
        {!preview && !error && <p className="transparency-loading">Checking your invitation…</p>}
        {preview && (
          <>
            <h1>Join {preview.team}</h1>
            <p className="transparency-subtitle">
              You&apos;ve been invited to the <b>{preview.team}</b> workspace on DeepGuard.
              Use the account for <b>{preview.email}</b>.
            </p>
            {isLoggedIn ? (
              <button type="button" className="btn analyze-btn" disabled={busy} onClick={accept}>
                {busy ? 'Joining…' : 'Accept invitation'}
              </button>
            ) : (
              <div className="account-actions">
                <Link to="/login" className="btn analyze-btn account-btn" onClick={rememberToken}>Log in to accept</Link>
                <Link to="/signup" className="btn account-btn" onClick={rememberToken}>Create an account</Link>
              </div>
            )}
          </>
        )}
      </div>
    </div>
  );
}

export default AcceptInvite;
