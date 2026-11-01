import { useState } from 'react';
import { motion } from 'framer-motion';
import { Link } from 'react-router-dom';
import { FileDown, Lock } from 'lucide-react';
import { useDashboard } from '../../context/DashboardContext';
import { getErrorMessage } from '../../api';
import { badgeClass, detectionLabel, verdictOptionsFor, verdictLabel } from '../../utils/dashboardHelpers';

function History() {
  const {
    history, confirmingId, handleConfirmVerdict, downloadingId, handleDownloadReport, hasFeature,
  } = useDashboard();
  const [error, setError] = useState('');

  const onConfirm = async (id, verdict) => {
    setError('');
    try {
      await handleConfirmVerdict(id, verdict);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not save your confirmation. Please try again.'));
    }
  };

  const onDownload = async (id) => {
    setError('');
    try {
      await handleDownloadReport(id);
    } catch (err) {
      setError(getErrorMessage(err, 'Could not download the report. Please try again.'));
    }
  };

  return (
    <motion.div
      className="card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <h2>Your Upload History</h2>
      {error && <div className="error-message">{error}</div>}
      {history.length === 0 ? (
        <div className="empty-state">No uploads yet — analyze something to get started.</div>
      ) : (
        <table>
          <thead>
            <tr><th>Check</th><th>Verdict</th><th>Confidence</th><th>Status</th><th>Date</th><th>Report</th></tr>
          </thead>
          <tbody>
            {history.map(item => (
              <tr key={item.id}>
                <td>{detectionLabel(item)}</td>
                <td><span className={`badge ${badgeClass(item.verdict)}`}>{verdictLabel(item.verdict, item.media_type)}</span></td>
                <td>{item.confidence != null ? `${item.confidence.toFixed(1)}%` : '—'}</td>
                <td>
                  {item.review_status === 'needs_confirmation' ? (
                    <div className="confirm-options-inline">
                      {verdictOptionsFor(item).map((opt) => (
                        <button
                          key={opt}
                          type="button"
                          className="confirm-option-btn-sm"
                          onClick={() => onConfirm(item.id, opt)}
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
                  {hasFeature('report') ? (
                    <button
                      type="button"
                      className="download-report-icon-btn"
                      onClick={() => onDownload(item.id)}
                      disabled={downloadingId === item.id}
                      aria-label="Download PDF report"
                      title="Download PDF report"
                    >
                      <FileDown size={15} />
                    </button>
                  ) : (
                    <Link
                      to="/dashboard/plans"
                      className="download-report-icon-btn"
                      aria-label="Upgrade to Starter to download PDF reports"
                      title="Upgrade to Starter to download PDF reports"
                    >
                      <Lock size={15} />
                    </Link>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </motion.div>
  );
}

export default History;
