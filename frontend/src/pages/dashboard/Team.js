import { useCallback, useEffect, useState } from 'react';
import { Link } from 'react-router-dom';
import { motion } from 'framer-motion';
import {
  getTeam, createTeam, inviteToTeam, revokeTeamInvitation, acceptTeamInvitation,
  setMemberLimit, removeTeamMember, leaveTeam, getTeamUploads, getErrorMessage,
} from '../../api';
import { useDashboard } from '../../context/DashboardContext';

export const PENDING_INVITE_KEY = 'pendingTeamInvite';

function formatDate(value) {
  if (!value) return '';
  const date = new Date(/[zZ]|[+-]\d\d:\d\d$/.test(value) ? value : `${value}Z`);
  return date.toLocaleDateString(undefined, { year: 'numeric', month: 'short', day: 'numeric' });
}

function UsageBar({ used, limit }) {
  if (limit == null) return <span>{used}</span>;
  const pct = limit === 0 ? 100 : Math.min(100, Math.round((used / limit) * 100));
  const level = pct >= 100 ? 'over' : pct >= 80 ? 'warn' : 'ok';
  return (
    <div className="team-usage">
      <span>{used} / {limit}</span>
      <div
        className="team-bar" role="progressbar" aria-label="Monthly usage"
        aria-valuemin={0} aria-valuemax={limit} aria-valuenow={Math.min(used, limit)}
      >
        <div className={`team-bar-fill team-bar-${level}`} style={{ width: `${pct}%` }} />
      </div>
    </div>
  );
}

function MemberRow({ member, isAdmin, busy, onSaveLimit, onRemove }) {
  const saved = member.monthly_cap == null ? '' : String(member.monthly_cap);
  const [cap, setCap] = useState(saved);
  const [status, setStatus] = useState('');

  // follow the server value after a save or reload
  useEffect(() => { setCap(saved); }, [saved]);

  const trimmed = cap.trim();
  const invalid = trimmed !== '' && !/^\d+$/.test(trimmed);
  const dirty = trimmed !== saved;

  const save = async () => {
    const ok = await onSaveLimit(member.user_id, trimmed === '' ? null : Number(trimmed));
    setStatus(ok ? 'Saved' : '');
  };

  return (
    <tr>
      <td>
        {member.username || member.email}
        {member.is_you && <span className="team-tag">you</span>}
        {member.is_owner && <span className="team-tag">owner</span>}
        <div className="team-email">{member.email}</div>
      </td>
      {isAdmin && (
        <>
          <td><UsageBar used={member.used_this_month} limit={member.monthly_cap} /></td>
          <td>
            {member.is_owner ? (
              <span className="team-email">No limit</span>
            ) : (
              <div className="team-limit-cell">
                <input
                  className="team-cap-input"
                  aria-label={`Monthly limit for ${member.email}`}
                  inputMode="numeric"
                  placeholder="No limit"
                  value={cap}
                  disabled={busy}
                  onChange={(e) => { setCap(e.target.value); setStatus(''); }}
                  onKeyDown={(e) => { if (e.key === 'Enter' && dirty && !invalid) save(); }}
                />
                <button
                  type="button"
                  className="btn account-btn"
                  aria-label={`Save limit for ${member.email}`}
                  disabled={busy || !dirty || invalid}
                  onClick={save}
                >
                  Save
                </button>
                {invalid && <span className="team-limit-note team-limit-error">Whole numbers only</span>}
                {!invalid && status && <span className="team-limit-note">{status}</span>}
              </div>
            )}
          </td>
          <td>
            {!member.is_owner && (
              <button
                type="button"
                className="btn account-btn account-btn-danger"
                disabled={busy}
                onClick={() => onRemove(member)}
              >
                Remove
              </button>
            )}
          </td>
        </>
      )}
    </tr>
  );
}

function TeamHistory() {
  const [rows, setRows] = useState(null);
  const [error, setError] = useState('');

  useEffect(() => {
    getTeamUploads()
      .then((res) => setRows(res.data))
      .catch((err) => setError(getErrorMessage(err, 'Could not load the team history.')));
  }, []);

  if (error) return <p className="error-message">{error}</p>;
  if (!rows) return <p className="plans-hint">Loading…</p>;
  if (rows.length === 0) return <p className="plans-hint">No checks yet.</p>;
  return (
    <div className="account-table-wrap">
      <table className="account-table">
        <thead>
          <tr><th>Date</th><th>Who</th><th>File</th><th>Verdict</th><th>Confidence</th></tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.id}>
              <td>{formatDate(r.uploaded_at)}</td>
              <td>{r.owner_username || r.owner_email}</td>
              <td>{r.filename}</td>
              <td>{r.verdict}</td>
              <td>{r.confidence != null ? `${Math.round(r.confidence)}%` : '—'}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Team() {
  const { credits, refreshStats } = useDashboard();
  const [data, setData] = useState(null);
  const [loadError, setLoadError] = useState('');
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [busy, setBusy] = useState(false);
  const [name, setName] = useState('');
  const [inviteEmail, setInviteEmail] = useState('');
  const [tab, setTab] = useState('members');

  const load = useCallback(async () => {
    try {
      const res = await getTeam();
      setData(res.data);
      setLoadError('');
    } catch (err) {
      setLoadError(getErrorMessage(err, 'Could not load your team. Please try again.'));
    }
  }, []);

  // An invitation link visited while logged out is parked in sessionStorage
  // by the accept page; finish it here once the person has logged in.
  useEffect(() => {
    let pending = null;
    try { pending = sessionStorage.getItem(PENDING_INVITE_KEY); } catch (e) { /* storage blocked */ }
    if (!pending) { load(); return; }
    // Cleared BEFORE the request so a second run of this effect (React
    // StrictMode in development) can't send the one-time token again and
    // turn a successful join into an "invalid invitation" error.
    try { sessionStorage.removeItem(PENDING_INVITE_KEY); } catch (e) { /* ignore */ }
    acceptTeamInvitation(pending)
      .then((res) => { setData(res.data); setNotice('You joined the workspace.'); refreshStats(); })
      .catch((err) => { setError(getErrorMessage(err, 'Could not accept the invitation.')); load(); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const act = async (fn, success) => {
    setError('');
    setNotice('');
    setBusy(true);
    try {
      const res = await fn();
      setData(res.data);
      if (success) setNotice(success);
      refreshStats();
      return true;
    } catch (err) {
      setError(getErrorMessage(err, 'Something went wrong. Please try again.'));
      return false;
    } finally {
      setBusy(false);
    }
  };

  const submitCreate = (e) => {
    e.preventDefault();
    act(() => createTeam(name));
  };

  const submitInvite = async (e) => {
    e.preventDefault();
    const ok = await act(() => inviteToTeam(inviteEmail), `Invitation sent to ${inviteEmail.trim()}.`);
    if (ok) setInviteEmail('');
  };

  const removeMember = (member) => {
    if (window.confirm(`Remove ${member.username || member.email} from the workspace?`)) {
      act(() => removeTeamMember(member.user_id), 'Member removed.');
    }
  };

  const doLeave = () => {
    if (window.confirm('Leave this workspace? You will go back to your own account.')) {
      act(() => leaveTeam(), 'You left the workspace.');
    }
  };

  if (loadError) return <div className="card"><h2>Team</h2><p className="error-message">{loadError}</p></div>;
  if (!data) return <div className="card empty-state">Loading…</div>;

  const team = data.team;

  return (
    <motion.div
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <div className="card">
        <h2>Team</h2>
        {notice && <p className="plans-notice plans-notice-ok">{notice}</p>}
        {error && <p className="error-message analyze-error">{error}</p>}

        {!team && data.can_create && (
          <form onSubmit={submitCreate} className="team-form">
            <p className="plans-hint">
              Your Team plan includes a shared workspace for up to 5 people with one shared credit pool.
            </p>
            <label htmlFor="team-name">Workspace name</label>
            <input
              id="team-name" value={name} maxLength={60} placeholder="e.g. Acme Newsroom"
              onChange={(e) => setName(e.target.value)}
            />
            <button type="submit" className="btn analyze-btn account-btn" disabled={busy || !name.trim()}>
              {busy ? 'Creating…' : 'Create workspace'}
            </button>
          </form>
        )}

        {!team && !data.can_create && (
          <>
            <p className="plans-hint">
              Team workspaces share one credit pool between up to 5 people, and admins can see everyone&apos;s history.
              Get started with the Team plan, or ask your admin for an invitation.
            </p>
            <Link to="/dashboard/plans" className="btn analyze-btn account-btn">See the Team plan</Link>
          </>
        )}

        {team && (
          <>
            <div className="account-plan-head">
              <h3>{team.name}</h3>
              <span className="account-badge account-badge-active">{team.is_owner ? 'Owner' : 'Member'}</span>
            </div>
            <p className="account-plan-line">
              {team.members.length} of {team.seats} seats used
              {team.invitations.length > 0 && <> ({team.invitations.length} pending)</>}.
              {team.is_owner && credits && <> Shared credits: <b>{credits.total}</b>.</>}
            </p>
            {!team.is_admin && team.me && (
              <p className="account-plan-line" data-testid="my-allowance">
                {team.me.monthly_limit == null
                  ? 'You have no personal monthly limit.'
                  : <>Your monthly limit: <b>{team.me.monthly_limit}</b> credits. Used: <b>{team.me.used_this_month}</b>
                    . Resets on <b>{formatDate(team.me.resets_on)}</b>.</>}
              </p>
            )}
            {!team.plan_active && (
              <p className="plans-notice">
                This workspace&apos;s Team plan isn&apos;t active, so members are back on their own accounts until the owner resubscribes.
              </p>
            )}

            {team.is_admin && (
              <div className="type-toggle account-tabs" role="tablist" aria-label="Team sections">
                <button type="button" role="tab" aria-selected={tab === 'members'} className={`type-btn ${tab === 'members' ? 'active' : ''}`} onClick={() => setTab('members')}>Members</button>
                <button type="button" role="tab" aria-selected={tab === 'history'} className={`type-btn ${tab === 'history' ? 'active' : ''}`} onClick={() => setTab('history')}>Team history</button>
              </div>
            )}

            {tab === 'members' && (
              <>
                <div className="account-table-wrap">
                  <table className="account-table">
                    <thead>
                      <tr>
                        <th>Person</th>
                        {team.is_admin && <><th>Used this month</th><th>Monthly limit</th><th /></>}
                      </tr>
                    </thead>
                    <tbody>
                      {team.members.map((m) => (
                        <MemberRow
                          key={m.user_id}
                          member={m}
                          isAdmin={team.is_admin}
                          busy={busy}
                          onSaveLimit={(id, cap) => act(() => setMemberLimit(id, cap))}
                          onRemove={removeMember}
                        />
                      ))}
                    </tbody>
                  </table>
                </div>

                {team.is_admin && team.invitations.length > 0 && (
                  <>
                    <h3 className="account-subhead">Pending invitations</h3>
                    <ul className="team-invites">
                      {team.invitations.map((i) => (
                        <li key={i.id}>
                          <span>{i.email} · expires {formatDate(i.expires_at)}</span>
                          <button
                            type="button" className="btn account-btn" disabled={busy}
                            onClick={() => act(() => revokeTeamInvitation(i.id), 'Invitation revoked.')}
                          >
                            Revoke
                          </button>
                        </li>
                      ))}
                    </ul>
                  </>
                )}

                {team.is_admin && (
                  <form onSubmit={submitInvite} className="team-form team-invite-form">
                    <h3 className="account-subhead">Invite someone</h3>
                    <div className="team-invite-row">
                      <input
                        type="email" aria-label="Email to invite" placeholder="name@company.com"
                        value={inviteEmail} onChange={(e) => setInviteEmail(e.target.value)}
                      />
                      <button type="submit" className="btn analyze-btn account-btn" disabled={busy || !inviteEmail.trim()}>
                        Send invitation
                      </button>
                    </div>
                  </form>
                )}

                {!team.is_owner && (
                  <div className="account-actions">
                    <button type="button" className="btn account-btn" disabled={busy} onClick={doLeave}>Leave workspace</button>
                  </div>
                )}
              </>
            )}

            {tab === 'history' && team.is_admin && <TeamHistory />}
          </>
        )}
      </div>
    </motion.div>
  );
}

export default Team;
