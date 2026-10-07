import { forwardRef, useEffect, useRef } from 'react';
import { toCanvas as qrToCanvas } from 'qrcode';
import { badgeClass, detectionLabel, verdictLabel } from '../utils/dashboardHelpers';

// A shareable "ticket stub" style certificate, captured to PNG via
// html-to-image (see utils/downloadCertificate.js) and downloaded for
// posting/forwarding outside the app. Deliberately locked to the dark
// brand palette regardless of the viewer's own light/dark theme choice —
// a certificate is a portable artifact, consistency matters more than
// matching whoever happens to be looking at the app right now. Content is
// the same lean, non-identifying field set the public /verify page already
// exposes (no uploader identity, no file_metadata -- EXIF/GPS has no place
// on something meant to be posted publicly).
const VerificationCertificate = forwardRef(function VerificationCertificate(
  { caseId, mediaType, detectionType, verdict, confidence, uploadedAt, fileHash, modelVersion, confirmed },
  ref
) {
  const qrCanvasRef = useRef(null);
  const checkLabel = detectionLabel({ media_type: mediaType, detection_type: detectionType });
  const displayVerdict = verdictLabel(verdict, mediaType);
  const date = new Date(uploadedAt).toLocaleDateString(undefined, {
    year: 'numeric', month: 'short', day: 'numeric',
  });
  const shortHash = fileHash ? `${fileHash.slice(0, 8)}…${fileHash.slice(-4)}` : null;
  // Hero verdict text auto-sizes to its own length -- REAL/FAKE/SPOOF get
  // real hero scale, longer labels (AI-GENERATED, INCONCLUSIVE) shrink to
  // stay on one line rather than overflowing the card.
  const verdictFontSize = displayVerdict.length <= 5 ? 120
    : displayVerdict.length <= 8 ? 92
    : 70;
  const origin = typeof window !== 'undefined' ? window.location.origin : 'https://deepguard.app';
  const verifyPath = `/verify/${caseId}`;
  const verifyUrl = `${origin}${verifyPath}`;
  const verifyUrlDisplay = verifyUrl.replace(/^https?:\/\//, '');

  useEffect(() => {
    if (!qrCanvasRef.current) return;
    // Drawn directly onto a <canvas> (not an <img src="data:...">) -- html-
    // to-image clones a canvas's current bitmap directly, which is both
    // faster and more reliable than having it re-process an embedded data
    // URL image. Generated at exactly its CSS display size (104px, matched
    // in index.css) rather than some larger intrinsic size -- a canvas's
    // pixel buffer is what gets captured, not its CSS box, so any mismatch
    // between the two renders oversized/misaligned; the certificate's own
    // pixelRatio:2 export (see downloadCertificateImage) already upscales
    // everything uniformly, same as the surrounding text. Black-on-white,
    // no margin baked in (the plate around it supplies the quiet zone) --
    // maximum scan reliability over any brand-color cleverness.
    qrToCanvas(qrCanvasRef.current, verifyUrl, {
      width: 104, margin: 0, color: { dark: '#0d0d0c', light: '#ffffff' },
    }).catch(() => {});
  }, [verifyUrl]);

  return (
    <div ref={ref} className={`certificate-card cert-${badgeClass(verdict)}`}>
      <div className="cert-main">
        <div className="cert-brand">DeepGuard</div>
        <div className="cert-verdict" style={{ fontSize: verdictFontSize }}>{displayVerdict}</div>
        {confidence != null && <div className="cert-confidence">{confidence.toFixed(1)}% confidence</div>}
        <div className="cert-check-label">{checkLabel}</div>
        {confirmed && (
          <div className="cert-confirmed-note">Originally uncertain — confirmed by the uploader.</div>
        )}
        <div className="cert-meta-group">
          <div className="cert-meta-line">Checked {date}</div>
          {modelVersion && <div className="cert-meta-line">Model {modelVersion}</div>}
          {shortHash && <div className="cert-meta-line cert-hash">SHA-256 {shortHash}</div>}
        </div>
      </div>
      <div className="cert-stub">
        <div className="cert-qr-plate">
          <canvas ref={qrCanvasRef} role="img" aria-label={`QR code linking to ${verifyUrlDisplay}`} />
        </div>
        <div className="cert-stub-scan">Scan to verify</div>
        <div className="cert-stub-url">{verifyUrlDisplay}</div>
        <div className="cert-stub-caseid">{caseId}</div>
        <div className="cert-stub-disclaimer">Evidence, not proof of truth.</div>
      </div>
    </div>
  );
});

export default VerificationCertificate;
