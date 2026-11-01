import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { UploadCloud } from 'lucide-react';
import { factCheck, getRecentFactChecks, getErrorMessage } from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import FactCheckResult from '../../components/FactCheckResult';
import LockedSection from '../../components/LockedSection';
import { badgeClass } from '../../utils/dashboardHelpers';

function FactCheck() {
  const { refreshStats, hasFeature } = useDashboard();
  const [claim, setClaim] = useState('');
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [recent, setRecent] = useState([]);

  useEffect(() => {
    getRecentFactChecks().then((res) => setRecent(res.data)).catch(() => {});
  }, []);

  const handleFileChange = (e) => {
    const f = e.target.files[0] || null;
    setFile(f);
    setFileName(f ? f.name : '');
  };

  const onSubmit = async () => {
    setError('');
    setSubmitting(true);
    try {
      const res = await factCheck(claim, undefined, file || undefined);
      setResult(res.data);
      if (res.data && res.data.id !== undefined) {
        setRecent((prev) => [res.data, ...prev]);
      }
      refreshStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not check this claim. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <LockedSection
      locked={!hasFeature('fact_check')}
      title="Fact-check assistant"
      description="Check a claim against live web sources and get a sourced verdict."
    >
    <motion.div
      className="card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <h2>Fact Check</h2>

      <div className="step-block">
        <div className="step-label">Your claim</div>
        <textarea
          className="fact-check-claim-input"
          placeholder="Enter a claim to fact-check"
          value={claim}
          onChange={(e) => setClaim(e.target.value)}
        />
      </div>

      <div className="step-block">
        <div className="step-label">Attach media (optional)</div>
        <div className="upload-controls">
          <label className={`file-input-label ${fileName ? 'has-file' : ''}`}>
            <UploadCloud size={16} style={{ verticalAlign: -3, marginRight: 8, opacity: 0.7 }} />
            {fileName || 'Attach an image or video'}
            <input type="file" accept="image/*,video/*" onChange={handleFileChange} />
          </label>
          <button
            className="btn analyze-btn"
            onClick={onSubmit}
            disabled={!claim.trim() || submitting}
          >
            {submitting ? 'Checking…' : 'Check Claim'}
          </button>
        </div>
      </div>

      {error && <p className="error-message analyze-error">{error}</p>}
      <FactCheckResult result={result} />

      {recent.length > 0 && (
        <div className="recent-fact-checks">
          <h3>Your recent checks</h3>
          <ul>
            {recent.map((fc) => (
              <li key={fc.id} className="recent-fact-check-row">
                <span className={`badge ${badgeClass(fc.verdict)}`}>{fc.verdict}</span>
                <span className="recent-fact-check-claim">{fc.claim}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </motion.div>
    </LockedSection>
  );
}

export default FactCheck;
