import { useState } from 'react';
import { motion } from 'framer-motion';
import { ShieldCheck, CalendarDays } from 'lucide-react';
import { useDashboard } from '../../context/DashboardContext';
import { badgeClass } from '../../utils/dashboardHelpers';
import ActivityCalendar from '../../components/ActivityCalendar';

function Overview() {
  const { stats, statsError } = useDashboard();
  const [calendarOpen, setCalendarOpen] = useState(false);

  if (!stats) {
    return (
      <motion.div
        className="card"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        {statsError ? (
          <>
            <h2>Your Dashboard</h2>
            <div className="error-message">{statsError}</div>
          </>
        ) : (
          <div className="empty-state">
            <span className="spinner spinner-on-panel" style={{ verticalAlign: -2, marginRight: 8 }} />
            Loading your dashboard…
          </div>
        )}
      </motion.div>
    );
  }

  return (
    <motion.div
      className="card profile-card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <h2>Your Dashboard</h2>

      <div className="profile-meta profile-overview-meta">
        <span>@{stats.username}</span>
        <span className="profile-meta-dot">·</span>
        <span>{stats.email}</span>
        <span className="profile-meta-dot">·</span>
        <span>Member since {new Date(stats.member_since).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</span>
      </div>

      <div className="profile-stat-grid">
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.total_scans}</div>
          <div className="profile-stat-label">Total Scans</div>
        </div>
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.images_checked}</div>
          <div className="profile-stat-label">Images</div>
        </div>
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.videos_checked}</div>
          <div className="profile-stat-label">Videos</div>
        </div>
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.average_confidence !== null ? `${stats.average_confidence}%` : '—'}</div>
          <div className="profile-stat-label">Avg. Confidence</div>
        </div>
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.fact_checks_today}/{stats.fact_checks_daily_limit}</div>
          <div className="profile-stat-label">Fact-checks today</div>
        </div>
        <div className="profile-stat">
          <div className="profile-stat-value">{stats.verifications_today}/{stats.verifications_daily_limit}</div>
          <div className="profile-stat-label">Street View verifications today</div>
        </div>
      </div>

      {(stats.total_scans > 0 || stats.fact_checks_total > 0 || stats.geolocations_total > 0) && (
        <div className="profile-breakdown">
          {stats.images_checked > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">Images</span>
              <span className="profile-breakdown-values">
                {Object.entries(stats.verdict_breakdown.image).map(([v, c]) => (
                  <span key={v} className={`badge ${badgeClass(v)}`}>{v} {c}</span>
                ))}
              </span>
            </div>
          )}
          {stats.video_checks_by_type.deepfake > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">Deepfake / Face-Swap</span>
              <span className="profile-breakdown-values">
                {Object.entries(stats.verdict_breakdown.deepfake_faceswap).map(([v, c]) => (
                  <span key={v} className={`badge ${badgeClass(v)}`}>{v} {c}</span>
                ))}
              </span>
            </div>
          )}
          {stats.video_checks_by_type.ai_generated > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">AI-Generated Video</span>
              <span className="profile-breakdown-values">
                {Object.entries(stats.verdict_breakdown.ai_generated_video).map(([v, c]) => (
                  <span key={v} className={`badge ${badgeClass(v)}`}>{v} {c}</span>
                ))}
              </span>
            </div>
          )}
          {stats.fact_checks_total > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">Fact Checks</span>
              <span className="profile-breakdown-values">
                {Object.entries(stats.verdict_breakdown.fact_check).map(([v, c]) => (
                  <span key={v} className={`badge ${badgeClass(v)}`}>{v} {c}</span>
                ))}
              </span>
            </div>
          )}
          {stats.geolocations_total > 0 && (
            <div className="profile-breakdown-row">
              <span className="profile-breakdown-label">Geolocations</span>
              <span className="profile-breakdown-values">
                <span className="badge real">{stats.geolocations_total - stats.geolocation_mismatches} consistent</span>
                {stats.geolocation_mismatches > 0 && (
                  <span className="badge fake">{stats.geolocation_mismatches} mismatch{stats.geolocation_mismatches !== 1 ? 'es' : ''}</span>
                )}
              </span>
            </div>
          )}
        </div>
      )}

      <div className="profile-trust-row">
        <span><ShieldCheck size={13} style={{ verticalAlign: -2, marginRight: 5 }} />{stats.uploads_with_exif} with EXIF metadata</span>
        <span><ShieldCheck size={13} style={{ verticalAlign: -2, marginRight: 5 }} />{stats.uploads_with_c2pa} with C2PA credentials</span>
        <span><ShieldCheck size={13} style={{ verticalAlign: -2, marginRight: 5 }} />{stats.self_confirmed_count} self-confirmed</span>
        {stats.most_common_format && <span>Most common format: <b>{stats.most_common_format.toUpperCase()}</b></span>}
      </div>

      {stats.duplicate_files.length > 0 && (
        <div className="profile-duplicate-note">
          You've uploaded {stats.duplicate_files.length} file{stats.duplicate_files.length > 1 ? 's' : ''} more than once.
        </div>
      )}

      {stats.scans_over_time.length > 1 && (
        <div className="profile-activity">
          <div className="profile-activity-header">
            <div className="profile-breakdown-label">Recent activity (last 14 days)</div>
            <button
              type="button"
              className="activity-calendar-trigger"
              onClick={() => setCalendarOpen(true)}
            >
              <CalendarDays size={14} />
              Calendar view
            </button>
          </div>
          <div className="profile-activity-bars">
            {stats.scans_over_time.slice(-14).map((d) => {
              const max = Math.max(...stats.scans_over_time.map((x) => x.count));
              const label = new Date(`${d.date}T00:00:00`).toLocaleDateString(undefined, {
                weekday: 'short', month: 'short', day: 'numeric',
              });
              return (
                <div
                  key={d.date}
                  className="profile-activity-bar"
                  data-tooltip={`${label} — ${d.count} scan${d.count !== 1 ? 's' : ''}`}
                  style={{ height: `${Math.max(10, (d.count / max) * 100)}%` }}
                />
              );
            })}
          </div>
        </div>
      )}

      {calendarOpen && <ActivityCalendar onClose={() => setCalendarOpen(false)} />}
    </motion.div>
  );
}

export default Overview;
