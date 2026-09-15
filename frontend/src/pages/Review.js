import { useState, useEffect } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { Link } from 'react-router-dom';
import { ShieldAlert, LogOut, Check, X } from 'lucide-react';
import { getReviewQueue, submitReviewDecision, getErrorMessage } from '../api';

function detectionLabel(item) {
  if (item.media_type === 'image') return 'AI-Generated Image Check';
  if (item.detection_type === 'ai_generated') return 'AI-Generated Video Check';
  return 'Deepfake / Face-Swap Check';
}

function heatmapUrl(path) {
  if (!path) return null;
  const filename = path.split(/[/\\]/).pop();
  return `http://localhost:8000/uploads/${filename}`;
}

function ReviewQueue({ onLogout }) {
  const [queue, setQueue] = useState(null);
  const [error, setError] = useState('');
  const [actingId, setActingId] = useState(null);
  const [notes, setNotes] = useState({});

  const loadQueue = async () => {
    try {
      const res = await getReviewQueue();
      setQueue(res.data);
      setError('');
    } catch (err) {
      setQueue(null);
      setError(getErrorMessage(err, 'Could not load the review queue.'));
    }
  };

  useEffect(() => { loadQueue(); }, []);

  const handleDecision = async (id, decision) => {
    setActingId(id);
    setError('');
    try {
      await submitReviewDecision(id, decision, notes[id] || undefined);
      setQueue((prev) => prev.filter((item) => item.id !== id));
    } catch (err) {
      setError(getErrorMessage(err, 'Could not submit that decision. Please try again.'));
    }
    setActingId(null);
  };

  const handleLogout = () => {
    localStorage.removeItem('token');
    onLogout();
    window.location.href = '/login';
  };

  return (
    <div className="dashboard-wrapper review-page">
      <div className="console-statusbar">
        <span>DEEPGUARD CONSOLE // ADMIN</span>
        <span>HUMAN REVIEW QUEUE</span>
      </div>

      <motion.div
        className="dashboard-header"
        initial={{ opacity: 0, y: -12 }}
        animate={{ opacity: 1, y: 0 }}
        transition={{ duration: 0.5 }}
      >
        <div>
          <h1>Review Queue</h1>
          <div className="tagline">Verdicts the model flagged as uncertain — a human makes the final call</div>
        </div>
        <div className="dashboard-header-actions">
          <Link to="/dashboard" className="logout-btn">Back to Dashboard</Link>
          <button className="logout-btn" onClick={handleLogout}>
            <LogOut size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Log Out
          </button>
        </div>
      </motion.div>

      <AnimatePresence>
        {error && (
          <motion.div
            className="card"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.25 }}
          >
            <div className="error-message analyze-error">
              <ShieldAlert size={14} style={{ verticalAlign: -2, marginRight: 6 }} />{error}
            </div>
          </motion.div>
        )}
      </AnimatePresence>

      {queue && (
        <motion.div
          className="card"
          initial={{ opacity: 0, y: 20 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5, delay: 0.1 }}
        >
          <h2>Pending Review ({queue.length})</h2>
          {queue.length === 0 ? (
            <div className="empty-state">Nothing waiting on a human right now.</div>
          ) : (
            <div className="review-list">
              {queue.map((item) => (
                <div className="review-item" key={item.id}>
                  <div className="review-item-header">
                    <div>
                      <div className="result-check-label">{detectionLabel(item)}</div>
                      <div className="verdict-badge uncertain">{item.verdict}</div>
                      <div className="confidence-text">
                        Confidence {item.confidence.toFixed(1)}% &middot; Uploaded by {item.uploader_email}
                      </div>
                    </div>
                    {item.heatmap_path && (
                      <img className="review-thumb" src={heatmapUrl(item.heatmap_path)} alt="Detection heatmap" />
                    )}
                  </div>

                  {item.explanation && <p className="review-explanation">{item.explanation}</p>}

                  <textarea
                    className="review-note-input"
                    placeholder="Optional note for this decision..."
                    value={notes[item.id] || ''}
                    onChange={(e) => setNotes((prev) => ({ ...prev, [item.id]: e.target.value }))}
                  />

                  <div className="review-actions">
                    <button
                      type="button"
                      className="review-approve-btn"
                      disabled={actingId === item.id}
                      onClick={() => handleDecision(item.id, 'approved')}
                    >
                      <Check size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Approve
                    </button>
                    <button
                      type="button"
                      className="review-reject-btn"
                      disabled={actingId === item.id}
                      onClick={() => handleDecision(item.id, 'rejected')}
                    >
                      <X size={14} style={{ verticalAlign: -2, marginRight: 6 }} />Reject
                    </button>
                  </div>
                </div>
              ))}
            </div>
          )}
        </motion.div>
      )}
    </div>
  );
}

export default ReviewQueue;
