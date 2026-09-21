import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Image as ImageIcon, Film, UploadCloud, LogOut, AlertTriangle, FileDown, HelpCircle, ShieldCheck, Lock } from 'lucide-react';
import { analyzeImage, analyzeVideo, getMyUploads, getMyStats, downloadReport, confirmVerdict, changePassword, getErrorMessage, API_URL } from '../api';

const IMAGE_EXTENSIONS = ['jpg', 'jpeg', 'png', 'webp'];
const VIDEO_EXTENSIONS = ['mp4', 'mov', 'avi', 'webm'];

// Generated (not uploaded) avatar — an initial on a deterministic color
// pulled from the app's own accent palette, so no photo upload/storage is
// needed and every user still gets a visually distinct badge.
const AVATAR_COLORS = ['var(--pink)', 'var(--green)', 'var(--amber)'];
const avatarFor = (email) => {
  const letter = (email || '?').charAt(0).toUpperCase();
  let hash = 0;
  for (let i = 0; i < (email || '').length; i++) hash = email.charCodeAt(i) + ((hash << 5) - hash);
  return { letter, color: AVATAR_COLORS[Math.abs(hash) % AVATAR_COLORS.length] };
};

function Dashboard({ onLogout }) {
  const [mediaType, setMediaType] = useState('image');
  const [detectionType, setDetectionType] = useState('deepfake'); // video only
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [result, setResult] = useState(null);
  const [selectedFrame, setSelectedFrame] = useState(null);
  const [error, setError] = useState('');
  const [history, setHistory] = useState([]);
  const [stats, setStats] = useState(null);
  const [loading, setLoading] = useState(false);
  const [downloadingId, setDownloadingId] = useState(null);
  const [confirmingId, setConfirmingId] = useState(null);
  const [showPasswordForm, setShowPasswordForm] = useState(false);
  const [currentPassword, setCurrentPassword] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmNewPassword, setConfirmNewPassword] = useState('');
  const [passwordChangeLoading, setPasswordChangeLoading] = useState(false);
  const [passwordChangeError, setPasswordChangeError] = useState('');
  const [passwordChangeSuccess, setPasswordChangeSuccess] = useState('');

  const loadHistory = async () => {
    try {
      const res = await getMyUploads();
      setHistory(res.data);
    } catch (err) {}
  };

  const loadStats = async () => {
    try {
      const res = await getMyStats();
      setStats(res.data);
    } catch (err) {}
  };

  useEffect(() => { loadHistory(); loadStats(); }, []);

  const resetSelection = () => {
    setFile(null);
    setFileName('');
    setResult(null);
    setSelectedFrame(null);
    setError('');
  };

  const handleMediaTypeChange = (type) => {
    setMediaType(type);
    resetSelection();
    if (type === 'video') setDetectionType('deepfake');
  };

  const handleFileChange = (e) => {
    const f = e.target.files[0];
    setResult(null);
    setError('');
    if (!f) {
      setFile(null);
      setFileName('');
      return;
    }

    const ext = f.name.split('.').pop().toLowerCase();
    const allowed = mediaType === 'image' ? IMAGE_EXTENSIONS : VIDEO_EXTENSIONS;
    if (!allowed.includes(ext)) {
      setFile(null);
      setFileName('');
      setError(
        `That file doesn't match "${mediaType}" (expected .${allowed.join(', .')}). ` +
        `Choose a matching file, or switch the media type above if you meant to upload a ${mediaType === 'image' ? 'video' : 'image'}.`
      );
      return;
    }
    setFile(f);
    setFileName(f.name);
  };

  const handleAnalyze = async () => {
    if (!file) return;
    setLoading(true);
    setResult(null);
    setSelectedFrame(null);
    setError('');
    try {
      const res = mediaType === 'image'
        ? await analyzeImage(file)
        : await analyzeVideo(file, detectionType);
      setResult(res.data);
      loadHistory();
      loadStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Analysis failed. Please try again.'));
    }
    setLoading(false);
  };

  const handleDownloadReport = async (id) => {
    setDownloadingId(id);
    setError('');
    try {
      const res = await downloadReport(id);
      const url = window.URL.createObjectURL(new Blob([res.data], { type: 'application/pdf' }));
      const link = document.createElement('a');
      link.href = url;
      link.download = `deepguard_report_${id}.pdf`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      window.URL.revokeObjectURL(url);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not download the report. Please try again.'));
    }
    setDownloadingId(null);
  };

  const handleConfirmVerdict = async (id, verdict) => {
    setConfirmingId(id);
    setError('');
    try {
      const res = await confirmVerdict(id, verdict);
      if (result && result.id === id) setResult(res.data);
      loadHistory();
      loadStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save your confirmation. Please try again.'));
    }
    setConfirmingId(null);
  };

  const handleChangePassword = async () => {
    setPasswordChangeError('');
    setPasswordChangeSuccess('');
    if (newPassword !== confirmNewPassword) {
      setPasswordChangeError("New password and confirmation don't match.");
      return;
    }
    setPasswordChangeLoading(true);
    try {
      await changePassword(currentPassword, newPassword);
      setPasswordChangeSuccess('Password updated successfully.');
      setCurrentPassword('');
      setNewPassword('');
      setConfirmNewPassword('');
    } catch (err) {
      setPasswordChangeError(getErrorMessage(err, 'Could not update your password. Please try again.'));
    }
    setPasswordChangeLoading(false);
  };

  const handleLogout = () => {
    localStorage.removeItem('token');
    onLogout();
    window.location.href = '/login';
  };

  const badgeClass = (verdict) => {
    if (!verdict) return '';
    const v = verdict.toLowerCase();
    if (v === 'real') return 'real';
    if (v === 'deepfake') return 'deepfake';
    if (v === 'faceswap') return 'faceswap';
    if (v === 'ai-generated') return 'ai-generated';
    if (v === 'fake') return 'fake';
    if (v === 'uncertain') return 'uncertain';
    return '';
  };

  const detectionLabel = (item) => {
    if (item.media_type === 'image') return 'AI-Generated Image Check';
    if (item.detection_type === 'ai_generated') return 'AI-Generated Video Check';
    return 'Deepfake / Face-Swap Check';
  };

  const heatmapUrl = (path) => {
    if (!path) return null;
    const filename = path.split(/[/\\]/).pop();
    return `${API_URL}/uploads/${filename}`;
  };

  const sigKind = (key) => {
    if (key === 'real') return 'real';
    if (key === 'ai_generated') return 'mid';
    return 'bad'; // deepfake, faceswap, fake
  };

  const sigLabel = (key) => key.replace('_', '-').toUpperCase();

  const formatFileSize = (bytes) => {
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
  };

  const verdictOptionsFor = (item) => {
    if (item.media_type === 'image') return ['REAL', 'FAKE'];
    if (item.detection_type === 'ai_generated') return ['REAL', 'AI-GENERATED'];
    return ['REAL', 'DEEPFAKE', 'FACESWAP'];
  };

  const timelineBucket = (pct) => {
    if (pct >= 60) return 'bad';
    if (pct >= 30) return 'mid';
    return 'real';
  };

  const timelineLabel = (pct) => {
    if (pct >= 60) return 'likely AI';
    if (pct >= 30) return 'suspicious';
    return 'likely real';
  };

  const formatTimestamp = (seconds) => {
    const total = Math.round(seconds);
    const mins = Math.floor(total / 60);
    const secs = total % 60;
    return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
  };

  // Merges consecutive sampled frames that share the same likely-real /
  // suspicious / likely-AI bucket into labeled time ranges, e.g.
  // "00:00–00:04 likely real -> 00:05–00:11 suspicious" — a per-frame point
  // reading isn't as readable as a real forensic timeline should be.
  const buildTimelineSegments = (timeline) => {
    if (!timeline || timeline.length === 0) return [];
    const segments = [];
    let current = {
      start: timeline[0].time, end: timeline[0].time,
      label: timelineLabel(timeline[0].fake_pct), bucket: timelineBucket(timeline[0].fake_pct),
    };
    for (let i = 1; i < timeline.length; i++) {
      const label = timelineLabel(timeline[i].fake_pct);
      if (label === current.label) {
        current.end = timeline[i].time;
      } else {
        segments.push(current);
        current = { start: timeline[i].time, end: timeline[i].time, label, bucket: timelineBucket(timeline[i].fake_pct) };
      }
    }
    segments.push(current);
    return segments;
  };

  const METADATA_LABELS = {
    camera_make: 'Camera Make',
    camera_model: 'Camera Model',
    lens_model: 'Lens',
    software: 'Software',
    datetime_original: 'Captured',
    orientation: 'Orientation',
    image_width: 'Width (px)',
    image_height: 'Height (px)',
    gps_latitude: 'GPS Latitude',
    gps_longitude: 'GPS Longitude',
    codec: 'Codec',
    fps: 'Frame Rate (FPS)',
    resolution: 'Resolution',
    creation_date: 'Created',
  };

  return (
    <div className="dashboard-wrapper">
      <div className="console-statusbar">
        <span>DEEPGUARD CONSOLE</span>
        <span>IMAGE MODEL <b>ONLINE</b> &nbsp;//&nbsp; DEEPFAKE/FACE-SWAP MODEL <b>ONLINE</b> &nbsp;//&nbsp; AI-GENERATED VIDEO MODEL <b>ONLINE</b></span>
      </div>

      <motion.div
        className="dashboard-header"
        initial={{ opacity: 0, y: -12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div>
          <h1>DeepGuard</h1>
          <div className="tagline">Detect AI-generated images and videos</div>
        </div>
        <button className="logout-btn" onClick={handleLogout}>
          <LogOut size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Log Out
        </button>
      </motion.div>

      {stats && (
        <motion.div
          className="card profile-card"
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.05 }}
        >
          <h2>Your Profile</h2>

          <div className="profile-header-row">
            <div className="profile-avatar" style={{ background: avatarFor(stats.email).color }}>
              {avatarFor(stats.email).letter}
            </div>
            <div className="profile-meta">
              <span>@{stats.username}</span>
              <span className="profile-meta-dot">·</span>
              <span>{stats.email}</span>
              <span className="profile-meta-dot">·</span>
              <span>Member since {new Date(stats.member_since).toLocaleDateString(undefined, { month: 'long', year: 'numeric' })}</span>
              <button
                type="button"
                className="profile-password-toggle"
                onClick={() => {
                  setShowPasswordForm(!showPasswordForm);
                  setPasswordChangeError('');
                  setPasswordChangeSuccess('');
                }}
              >
                <Lock size={12} style={{ verticalAlign: -1, marginRight: 4 }} />
                {showPasswordForm ? 'Cancel' : 'Change Password'}
              </button>
            </div>
          </div>

          <AnimatePresence>
            {showPasswordForm && (
              <motion.div
                className="profile-password-form"
                initial={{ opacity: 0, height: 0 }}
                animate={{ opacity: 1, height: 'auto' }}
                exit={{ opacity: 0, height: 0 }}
              >
                <input
                  type="password"
                  placeholder="Current password"
                  value={currentPassword}
                  onChange={(e) => setCurrentPassword(e.target.value)}
                />
                <input
                  type="password"
                  placeholder="New password (min 8 characters)"
                  value={newPassword}
                  onChange={(e) => setNewPassword(e.target.value)}
                />
                <input
                  type="password"
                  placeholder="Confirm new password"
                  value={confirmNewPassword}
                  onChange={(e) => setConfirmNewPassword(e.target.value)}
                />
                {passwordChangeError && <div className="error-message">{passwordChangeError}</div>}
                {passwordChangeSuccess && <div className="profile-password-success">{passwordChangeSuccess}</div>}
                <button
                  type="button"
                  className="btn"
                  onClick={handleChangePassword}
                  disabled={passwordChangeLoading || !currentPassword || !newPassword || !confirmNewPassword}
                >
                  {passwordChangeLoading && <span className="spinner" />}
                  {passwordChangeLoading ? 'Updating...' : 'Update Password'}
                </button>
              </motion.div>
            )}
          </AnimatePresence>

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
          </div>

          {stats.total_scans > 0 && (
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
              <div className="profile-breakdown-label">Recent activity</div>
              <div className="profile-activity-bars">
                {stats.scans_over_time.slice(-14).map((d) => {
                  const max = Math.max(...stats.scans_over_time.map((x) => x.count));
                  return (
                    <div
                      key={d.date}
                      className="profile-activity-bar"
                      title={`${d.date}: ${d.count} scan${d.count > 1 ? 's' : ''}`}
                      style={{ height: `${Math.max(10, (d.count / max) * 100)}%` }}
                    />
                  );
                })}
              </div>
            </div>
          )}
        </motion.div>
      )}

      <motion.div
        className="card"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, delay: 0.1 }}
      >
        <h2>Analyze new content</h2>

        <div className="step-block">
          <div className="step-label"><span className="step-num">1</span> What are you checking?</div>
          <div className="type-toggle">
            <button
              type="button"
              className={`type-btn ${mediaType === 'image' ? 'active' : ''}`}
              onClick={() => handleMediaTypeChange('image')}
            >
              <ImageIcon size={17} /> Image
            </button>
            <button
              type="button"
              className={`type-btn ${mediaType === 'video' ? 'active' : ''}`}
              onClick={() => handleMediaTypeChange('video')}
            >
              <Film size={17} /> Video
            </button>
          </div>
        </div>

        <div className="step-block">
          <div className="step-label"><span className="step-num">2</span> What should we check for?</div>
          {mediaType === 'image' ? (
            <div className="detection-pill detection-pill-fixed">AI-Generated Image Detection</div>
          ) : (
            <div className="detection-options">
              <button
                type="button"
                className={`detection-pill ${detectionType === 'deepfake' ? 'active' : ''}`}
                onClick={() => { setDetectionType('deepfake'); setResult(null); setError(''); }}
              >
                Deepfake / Face-Swap
              </button>
              <button
                type="button"
                className={`detection-pill ${detectionType === 'ai_generated' ? 'active' : ''}`}
                onClick={() => { setDetectionType('ai_generated'); setResult(null); setError(''); }}
              >
                AI-Generated Video
              </button>
            </div>
          )}
        </div>

        <div className="step-block">
          <div className="step-label"><span className="step-num">3</span> Upload your file</div>
          <div className="upload-controls">
            <label className={`file-input-label ${fileName ? 'has-file' : ''}`}>
              <UploadCloud size={16} style={{ verticalAlign: -3, marginRight: 8, opacity: 0.7 }} />
              {fileName || `Choose ${mediaType} file (.${(mediaType === 'image' ? IMAGE_EXTENSIONS : VIDEO_EXTENSIONS).join(', .')})`}
              <input
                type="file"
                onChange={handleFileChange}
                accept={mediaType === 'image' ? 'image/*' : 'video/*'}
              />
            </label>
            <button className="analyze-btn" onClick={handleAnalyze} disabled={loading || !file}>
              {loading && <span className="spinner" />}
              {loading ? 'Analyzing...' : 'Analyze'}
            </button>
          </div>
          <div className="upload-hint">
            Accepted formats: <b>{(mediaType === 'image' ? IMAGE_EXTENSIONS : VIDEO_EXTENSIONS).map((e) => e.toUpperCase()).join(', ')}</b>
          </div>
        </div>

        <AnimatePresence>
          {error && (
            <motion.div
              className="error-message analyze-error"
              initial={{ opacity: 0, height: 0 }}
              animate={{ opacity: 1, height: 'auto' }}
              exit={{ opacity: 0, height: 0 }}
              transition={{ duration: 0.25 }}
            >
              <AlertTriangle size={14} style={{ verticalAlign: -2, marginRight: 6 }} />{error}
            </motion.div>
          )}
        </AnimatePresence>

        <AnimatePresence>
          {result && (
            <motion.div
              initial={{ opacity: 0, y: 12, scale: 0.98 }}
              animate={{ opacity: 1, y: 0, scale: 1 }}
              transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
            >
              <div className={`result-banner ${badgeClass(result.verdict)}`}>
                <div>
                  <div className="result-check-label">{detectionLabel(result)}</div>
                  <div className={`verdict-badge ${badgeClass(result.verdict)}`}>{result.verdict}</div>
                  <div className="confidence-text">Confidence {result.confidence.toFixed(1)}%</div>
                  {result.review_status === 'needs_confirmation' && (
                    <div className="confirm-prompt">
                      <div className="confirm-prompt-label">
                        <HelpCircle size={12} style={{ verticalAlign: -2, marginRight: 6 }} />
                        We couldn't get a clear enough look at this file to call it — which is it, really?
                      </div>
                      <div className="confirm-options">
                        {verdictOptionsFor(result).map((opt) => (
                          <button
                            key={opt}
                            type="button"
                            className="confirm-option-btn"
                            onClick={() => handleConfirmVerdict(result.id, opt)}
                            disabled={confirmingId === result.id}
                          >
                            {opt}
                          </button>
                        ))}
                      </div>
                    </div>
                  )}
                  {result.review_status === 'confirmed' && result.original_verdict && (
                    <div className="confirmed-note">
                      The model originally flagged this UNCERTAIN — you confirmed it as {result.verdict}.
                    </div>
                  )}
                  {result.analysis_meta?.compression?.heavily_compressed && (
                    <div className="compression-note">
                      <AlertTriangle size={12} style={{ verticalAlign: -2, marginRight: 6 }} />
                      This file appears heavily compressed (common after WhatsApp, Instagram, or repeated
                      re-sharing) — detection accuracy may be reduced.
                    </div>
                  )}
                  <button
                    type="button"
                    className="download-report-btn"
                    onClick={() => handleDownloadReport(result.id)}
                    disabled={downloadingId === result.id}
                  >
                    <FileDown size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
                    {downloadingId === result.id ? 'Preparing…' : 'Download Report (PDF)'}
                  </button>
                  {result.file_hash && (
                    <div className="evidence-hash">
                      <span className="evidence-hash-label">SHA-256</span>
                      <span className="evidence-hash-value">{result.file_hash}</span>
                    </div>
                  )}
                </div>

                {result.class_scores && (
                  <div className="signal-readout">
                    {Object.entries(result.class_scores)
                      .sort((a, b) => b[1] - a[1])
                      .map(([key, pct]) => (
                        <div className="sig-row" key={key}>
                          <div className="sig-top">
                            <span>{sigLabel(key)}</span>
                            <b>{pct.toFixed(1)}%</b>
                          </div>
                          <div className="sig-track">
                            <div
                              className={`sig-fill ${sigKind(key)}`}
                              style={{ width: `${pct}%` }}
                            />
                          </div>
                        </div>
                      ))}
                  </div>
                )}

                {result.explanation && (
                  <div className="report-detail">
                    <h3>Detection Report</h3>
                    <p>{result.explanation}</p>
                    {result.timeline && result.timeline.length > 0 && (
                      <div className="frame-timeline">
                        <div className="frame-timeline-label">
                          Frame-by-frame timeline
                          <span className="frame-timeline-hint">click a frame to inspect it below</span>
                        </div>
                        <div className="timeline-track">
                          {result.timeline.map((entry, i) => (
                            <div
                              key={i}
                              className={`timeline-seg ${timelineBucket(entry.fake_pct)} ${selectedFrame === entry ? 'selected' : ''}`}
                              title={`${formatTimestamp(entry.time)} — ${timelineLabel(entry.fake_pct)} (${entry.fake_pct}% fake signal) — click to inspect`}
                              onClick={() => entry.heatmap_path && setSelectedFrame(entry)}
                              role={entry.heatmap_path ? 'button' : undefined}
                            />
                          ))}
                        </div>
                        <div className="timeline-axis">
                          <span>{formatTimestamp(result.timeline[0].time)}</span>
                          <span>{formatTimestamp(result.timeline[result.timeline.length - 1].time)}</span>
                        </div>
                        <div className="timeline-summary">
                          {buildTimelineSegments(result.timeline).map((seg, i, arr) => (
                            <span key={i} className={`timeline-summary-seg ${seg.bucket}`}>
                              {formatTimestamp(seg.start)}
                              {seg.end !== seg.start ? `–${formatTimestamp(seg.end)}` : ''} {seg.label}
                              {i < arr.length - 1 ? ' → ' : ''}
                            </span>
                          ))}
                        </div>
                      </div>
                    )}
                    <div className="file-metadata">
                      <div className="frame-timeline-label">File metadata</div>
                      {result.file_metadata ? (
                        <ul className="metadata-list">
                          {Object.entries(METADATA_LABELS)
                            .filter(([key]) => result.file_metadata[key] !== undefined)
                            .map(([key, label]) => (
                              <li key={key}>
                                <span className="metadata-key">{label}</span>
                                <span className="metadata-value">{result.file_metadata[key]}</span>
                              </li>
                            ))}
                          {result.file_metadata.gps_latitude && result.file_metadata.gps_longitude && (
                            <li>
                              <span className="metadata-key">Location</span>
                              <a
                                className="metadata-value metadata-map-link"
                                href={`https://www.google.com/maps?q=${result.file_metadata.gps_latitude},${result.file_metadata.gps_longitude}`}
                                target="_blank"
                                rel="noopener noreferrer"
                              >
                                View on map
                              </a>
                            </li>
                          )}
                        </ul>
                      ) : (
                        <p className="metadata-empty">
                          {result.media_type === 'image'
                            ? 'No embedded metadata found in this file — common for AI-generated images and photos shared through apps that strip EXIF data.'
                            : 'No technical metadata could be read from this file.'}
                        </p>
                      )}
                    </div>
                    <div className="provenance-block">
                      <div className="frame-timeline-label">Content provenance (C2PA)</div>
                      {result.provenance ? (
                        <ul className="metadata-list">
                          {result.provenance.claim_generator && (
                            <li>
                              <span className="metadata-key">Created With</span>
                              <span className="metadata-value">{result.provenance.claim_generator}</span>
                            </li>
                          )}
                          {result.provenance.signer && (
                            <li>
                              <span className="metadata-key">Signed By</span>
                              <span className="metadata-value">{result.provenance.signer}</span>
                            </li>
                          )}
                          {result.provenance.digital_source_type && (
                            <li>
                              <span className="metadata-key">Declared Source</span>
                              <span className="metadata-value">{result.provenance.digital_source_type}</span>
                            </li>
                          )}
                          <li>
                            <span className="metadata-key">Status</span>
                            <span className={`metadata-value provenance-status ${result.provenance.validated ? 'trusted' : 'untrusted'}`}>
                              {result.provenance.validated
                                ? 'Verified (trusted signer)'
                                : `Present, not verified (${result.provenance.validation_state})`}
                            </span>
                          </li>
                        </ul>
                      ) : (
                        <p className="metadata-empty">
                          No Content Credentials (C2PA) found in this file — most images and videos today don't carry one; adoption is still early.
                        </p>
                      )}
                    </div>
                    {result.analysis_meta && (
                      <div className="analysis-meta-block">
                        <div className="frame-timeline-label">Analysis info</div>
                        <ul className="metadata-list">
                          {result.analysis_meta.model_version && (
                            <li>
                              <span className="metadata-key">Model Version</span>
                              <span className="metadata-value">{result.analysis_meta.model_version}</span>
                            </li>
                          )}
                          {result.analysis_meta.duration_seconds != null && (
                            <li>
                              <span className="metadata-key">Processing Time</span>
                              <span className="metadata-value">{result.analysis_meta.duration_seconds.toFixed(2)}s</span>
                            </li>
                          )}
                          {result.analysis_meta.file_size_bytes != null && (
                            <li>
                              <span className="metadata-key">File Size</span>
                              <span className="metadata-value">{formatFileSize(result.analysis_meta.file_size_bytes)}</span>
                            </li>
                          )}
                          {result.analysis_meta.face_count != null && (
                            <li>
                              <span className="metadata-key">Faces Detected</span>
                              <span className="metadata-value">{result.analysis_meta.face_count}</span>
                            </li>
                          )}
                          {result.analysis_meta.compression?.estimated_jpeg_quality != null && (
                            <li>
                              <span className="metadata-key">Estimated JPEG Quality</span>
                              <span className="metadata-value">
                                {result.analysis_meta.compression.estimated_jpeg_quality}%
                                {result.analysis_meta.compression.heavily_compressed ? ' (heavily compressed)' : ''}
                              </span>
                            </li>
                          )}
                          {result.analysis_meta.compression?.bits_per_pixel != null && (
                            <li>
                              <span className="metadata-key">Video Compression</span>
                              <span className="metadata-value">
                                {result.analysis_meta.compression.bits_per_pixel} bits/pixel
                                {result.analysis_meta.compression.heavily_compressed ? ' (heavily compressed)' : ''}
                              </span>
                            </li>
                          )}
                          {result.analysis_meta.report_download_count > 0 && (
                            <li>
                              <span className="metadata-key">Report Downloads</span>
                              <span className="metadata-value">{result.analysis_meta.report_download_count}</span>
                            </li>
                          )}
                        </ul>
                      </div>
                    )}
                    {result.heatmap_path && (
                      <>
                        <div className="heatmap-frame">
                          <div className="heatmap-frame-header">
                            <span>
                              GRAD-CAM &middot; {selectedFrame ? `FRAME AT ${formatTimestamp(selectedFrame.time)}` : 'FOCUS REGION'}
                            </span>
                            {selectedFrame ? (
                              <button type="button" className="heatmap-frame-reset" onClick={() => setSelectedFrame(null)}>
                                &larr; back to most suspicious frame
                              </button>
                            ) : (
                              <span className="rec"><span className="rec-dot" />ANALYZED</span>
                            )}
                          </div>
                          <img
                            src={heatmapUrl(selectedFrame ? selectedFrame.heatmap_path : result.heatmap_path)}
                            alt="Detection heatmap"
                          />
                        </div>
                        <p className="heatmap-caption">
                          {selectedFrame
                            ? `Showing what the model focused on at ${formatTimestamp(selectedFrame.time)} (${timelineLabel(selectedFrame.fake_pct)}, ${selectedFrame.fake_pct}% fake signal). Click another frame above, or reset to the most suspicious one.`
                            : 'Highlighted (warm-colored) regions show where the model focused most when making its decision. Click any frame above to inspect it individually.'}
                        </p>
                      </>
                    )}
                  </div>
                )}
              </div>
            </motion.div>
          )}
        </AnimatePresence>
      </motion.div>

      <motion.div
        className="card"
        initial={{ opacity: 0, y: 20 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5, delay: 0.2 }}
      >
        <h2>Your Upload History</h2>
        {history.length === 0 ? (
          <div className="empty-state">No uploads yet — analyze something above to get started.</div>
        ) : (
          <table>
            <thead>
              <tr><th>Check</th><th>Verdict</th><th>Confidence</th><th>Status</th><th>Date</th><th>Report</th></tr>
            </thead>
            <tbody>
              {history.map(item => (
                <tr key={item.id}>
                  <td>{detectionLabel(item)}</td>
                  <td><span className={`badge ${badgeClass(item.verdict)}`}>{item.verdict}</span></td>
                  <td>{item.confidence.toFixed(1)}%</td>
                  <td>
                    {item.review_status === 'needs_confirmation' ? (
                      <div className="confirm-options-inline">
                        {verdictOptionsFor(item).map((opt) => (
                          <button
                            key={opt}
                            type="button"
                            className="confirm-option-btn-sm"
                            onClick={() => handleConfirmVerdict(item.id, opt)}
                            disabled={confirmingId === item.id}
                          >
                            {opt}
                          </button>
                        ))}
                      </div>
                    ) : item.review_status === 'confirmed' ? (
                      <span className="badge confirmed" title="Confirmed by you after the model flagged it UNCERTAIN">
                        Confirmed
                      </span>
                    ) : (
                      <span className="review-status-plain">Auto-Approved</span>
                    )}
                  </td>
                  <td>{new Date(item.uploaded_at).toLocaleString()}</td>
                  <td>
                    <button
                      type="button"
                      className="download-report-icon-btn"
                      onClick={() => handleDownloadReport(item.id)}
                      disabled={downloadingId === item.id}
                      aria-label="Download PDF report"
                      title="Download PDF report"
                    >
                      <FileDown size={15} />
                    </button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </motion.div>
    </div>
  );
}

export default Dashboard;
