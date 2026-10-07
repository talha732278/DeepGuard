import { useEffect, useRef, useState } from 'react';
import { Link, useParams } from 'react-router-dom';
import { motion } from 'framer-motion';
import { Award, ShieldCheck, ArrowLeft, XCircle } from 'lucide-react';
import { verifyReport } from '../api';
import { badgeClass, detectionLabel, verdictLabel } from '../utils/dashboardHelpers';
import VerificationCertificate from '../components/VerificationCertificate';
import { downloadCertificateImage } from '../utils/downloadCertificate';

// Public, no-login page a QR code on a downloaded report links to —
// reached by a stranger who scanned a printed/forwarded report, never by
// someone browsing the app itself. Same "back" pattern as Transparency.js:
// whoever's logged in on *this* browser sees a dashboard link, but most
// visitors here will be logged out entirely, which is fine — the page
// works either way.
function Verify() {
  const { caseId } = useParams();
  const [data, setData] = useState(null);
  const [notFound, setNotFound] = useState(false);
  const [error, setError] = useState('');
  const [generatingCertificate, setGeneratingCertificate] = useState(false);
  const certificateRef = useRef(null);
  const isLoggedIn = !!localStorage.getItem('token');

  const onDownloadCertificate = async () => {
    setGeneratingCertificate(true);
    try {
      await downloadCertificateImage(certificateRef.current, `${data.case_id}-certificate.png`);
    } catch {
      setError('Could not generate the certificate. Please try again.');
    }
    setGeneratingCertificate(false);
  };

  useEffect(() => {
    setData(null);
    setNotFound(false);
    setError('');
    verifyReport(caseId)
      .then((res) => setData(res.data))
      .catch((err) => {
        if (err.response?.status === 404) setNotFound(true);
        else setError('Could not reach the verification server. Please try again shortly.');
      });
  }, [caseId]);

  return (
    <div className="transparency-page">
      <div className="wrap transparency-inner verify-inner">
        <Link to={isLoggedIn ? '/dashboard' : '/'} className="transparency-back">
          <ArrowLeft size={15} /> {isLoggedIn ? 'Back to Dashboard' : 'Back home'}
        </Link>

        <motion.div
          className="transparency-hero"
          initial={{ opacity: 0, y: 12 }}
          animate={{ opacity: 1, y: 0 }}
          transition={{ duration: 0.5 }}
        >
          <div className="kick">
            <ShieldCheck size={14} style={{ marginRight: 6, verticalAlign: -2 }} />Report Verification
          </div>
          <h1>Case {caseId}</h1>
        </motion.div>

        {error && <div className="error-message">{error}</div>}
        {!data && !notFound && !error && <div className="transparency-loading">Checking this case ID…</div>}

        {notFound && (
          <div className="verify-not-found">
            <XCircle size={18} />
            <div>
              <div className="verify-not-found-title">No report found for this case ID</div>
              <div className="verify-not-found-sub">
                Double-check the link or QR code — it may be mistyped, or the report it points to no longer exists.
              </div>
            </div>
          </div>
        )}

        {data && (
          <motion.div
            className="card verify-card"
            initial={{ opacity: 0, y: 10 }}
            animate={{ opacity: 1, y: 0 }}
            transition={{ duration: 0.4 }}
          >
            <div className="verify-check-label">{detectionLabel(data)}</div>
            <div className={`verdict-badge ${badgeClass(data.verdict)}`}>{verdictLabel(data.verdict, data.media_type)}</div>
            {data.confidence != null && (
              <div className="confidence-text">Confidence {data.confidence.toFixed(1)}%</div>
            )}

            <div className="verify-meta">
              <div>
                <span className="verify-meta-label">Analyzed</span>
                {new Date(data.uploaded_at).toLocaleString()}
              </div>
              {data.model_version && (
                <div>
                  <span className="verify-meta-label">Model Version</span>
                  {data.model_version}
                </div>
              )}
              {data.review_status === 'confirmed' && (
                <div>
                  <span className="verify-meta-label">Status</span>
                  Confirmed by the uploader after the model flagged it UNCERTAIN
                </div>
              )}
              {data.file_hash && (
                <div className="verify-hash">
                  <span className="verify-meta-label">SHA-256</span>
                  {data.file_hash}
                </div>
              )}
            </div>

            <div className="verify-disclaimer">
              This confirms a genuine DeepGuard analysis exists for this case and restates its
              result exactly as produced. It is evidence from our analysis — not independent proof
              of what the original content actually shows.
            </div>

            <button
              type="button"
              className="download-report-btn"
              onClick={onDownloadCertificate}
              disabled={generatingCertificate}
            >
              <Award size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
              {generatingCertificate ? 'Preparing…' : 'Download Certificate'}
            </button>
            <div style={{ position: 'fixed', left: -99999, top: 0 }} aria-hidden="true">
              <VerificationCertificate
                ref={certificateRef}
                caseId={data.case_id}
                mediaType={data.media_type}
                detectionType={data.detection_type}
                verdict={data.verdict}
                confidence={data.confidence}
                uploadedAt={data.uploaded_at}
                fileHash={data.file_hash}
                modelVersion={data.model_version}
                confirmed={data.review_status === 'confirmed'}
              />
            </div>
          </motion.div>
        )}
      </div>
    </div>
  );
}

export default Verify;
