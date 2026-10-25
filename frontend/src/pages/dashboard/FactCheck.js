import { useEffect, useState } from 'react';
import { factCheck, getRecentFactChecks, getErrorMessage } from '../../api';
import FactCheckResult from '../../components/FactCheckResult';
import { badgeClass } from '../../utils/dashboardHelpers';

function FactCheck() {
  const [claim, setClaim] = useState('');
  const [file, setFile] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [recent, setRecent] = useState([]);

  useEffect(() => {
    getRecentFactChecks().then((res) => setRecent(res.data)).catch(() => {});
  }, []);

  const onSubmit = async () => {
    setError('');
    setSubmitting(true);
    try {
      const res = await factCheck(claim, undefined, file || undefined);
      setResult(res.data);
      if (res.data && res.data.id !== undefined) {
        setRecent((prev) => [res.data, ...prev]);
      }
    } catch (err) {
      setError(getErrorMessage(err, 'Could not check this claim. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  return (
    <div className="card">
      <h1>Fact Check</h1>
      <textarea
        className="fact-check-claim-input"
        placeholder="Enter a claim to fact-check"
        value={claim}
        onChange={(e) => setClaim(e.target.value)}
      />
      <label htmlFor="fact-check-file">Attach an image or video (optional)</label>
      <input
        id="fact-check-file"
        type="file"
        accept="image/*,video/*"
        onChange={(e) => setFile(e.target.files[0] || null)}
      />
      <button
        className="btn analyze-btn"
        onClick={onSubmit}
        disabled={!claim.trim() || submitting}
      >
        {submitting ? 'Checking…' : 'Check Claim'}
      </button>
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
    </div>
  );
}

export default FactCheck;
