import { useEffect, useRef, useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { AlertTriangle, Award, FileDown, HelpCircle, Lock } from 'lucide-react';
import { useDashboard } from '../context/DashboardContext';
import { getErrorMessage, factCheck } from '../api';
import {
  badgeClass, detectionLabel, heatmapUrl, sigKind, sigLabel, formatFileSize,
  verdictOptionsFor, timelineBucket, timelineLabel, formatTimestamp,
  buildTimelineSegments, METADATA_LABELS, verdictLabel, caseIdFor,
} from '../utils/dashboardHelpers';
import VerificationCertificate from './VerificationCertificate';
import { downloadCertificateImage } from '../utils/downloadCertificate';
import FactCheckResult from './FactCheckResult';
import LockedSection from './LockedSection';
import {
  EvidencePlaceholder, MetadataPlaceholder, ProvenancePlaceholder, HashPlaceholder,
} from './LockedPlaceholders';
import { useUpgrade } from '../hooks/useUpgrade';

// Shared "here's what we found" block — the verdict banner, confirm-verdict
// prompt, PDF download, evidence hash, signal readout, and the expandable
// report detail (timeline / metadata / C2PA / Grad-CAM). Used by both
// ImageCheck and VideoCheck so this logic isn't duplicated per page.
function AnalysisResult({ result, onResultChange, onError }) {
  const { confirmingId, handleConfirmVerdict, downloadingId, handleDownloadReport, hasFeature } = useDashboard();
  const { upgrade, busy: upgrading, error: upgradeError } = useUpgrade();
  const [selectedFrame, setSelectedFrame] = useState(null);
  const [generatingCertificate, setGeneratingCertificate] = useState(false);
  const certificateRef = useRef(null);
  const [claimText, setClaimText] = useState('');
  const [factCheckResult, setFactCheckResult] = useState(null);
  const [factCheckSubmitting, setFactCheckSubmitting] = useState(false);
  const [factCheckError, setFactCheckError] = useState('');

  useEffect(() => {
    setSelectedFrame(null);
    setClaimText('');
    setFactCheckResult(null);
    setFactCheckError('');
  }, [result?.id]);

  if (!result) return null;

  // Parts of this result the server withheld because the account's plan
  // doesn't include them (empty for paid accounts). The data is genuinely
  // absent; each locked part is shown as a blurred placeholder with an
  // upgrade button instead.
  const locked = result.locked_sections || [];

  const onConfirm = async (verdict) => {
    onError('');
    try {
      const updated = await handleConfirmVerdict(result.id, verdict);
      onResultChange(updated);
    } catch (err) {
      onError(getErrorMessage(err, 'Could not save your confirmation. Please try again.'));
    }
  };

  const onDownload = async () => {
    onError('');
    try {
      await handleDownloadReport(result.id);
    } catch (err) {
      onError(getErrorMessage(err, 'Could not download the report. Please try again.'));
    }
  };

  const onFactCheck = async () => {
    setFactCheckError('');
    setFactCheckSubmitting(true);
    try {
      const res = await factCheck(claimText, result.id, undefined);
      setFactCheckResult(res.data);
    } catch (err) {
      setFactCheckError(getErrorMessage(err, 'Could not check this claim. Please try again.'));
    } finally {
      setFactCheckSubmitting(false);
    }
  };

  const onDownloadCertificate = async () => {
    onError('');
    setGeneratingCertificate(true);
    try {
      await downloadCertificateImage(certificateRef.current, `deepguard-${result.id}-certificate.png`);
    } catch (err) {
      onError('Could not generate the certificate. Please try again.');
    }
    setGeneratingCertificate(false);
  };

  return (
    <AnimatePresence>
      <motion.div
        initial={{ opacity: 0, y: 12, scale: 0.98 }}
        animate={{ opacity: 1, y: 0, scale: 1 }}
        transition={{ duration: 0.4, ease: [0.16, 1, 0.3, 1] }}
      >
        <div className={`result-banner ${badgeClass(result.verdict)}`}>
          <div>
            <div className="result-check-label">{detectionLabel(result)}</div>
            <div className={`verdict-badge ${badgeClass(result.verdict)}`}>
              {verdictLabel(result.verdict, result.media_type)}
            </div>
            {result.confidence != null && (
              <div className="confidence-text">Confidence {result.confidence.toFixed(1)}%</div>
            )}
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
                      onClick={() => onConfirm(opt)}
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
                The model originally flagged this {verdictLabel(result.original_verdict, result.media_type)} —
                you confirmed it as {result.verdict}.
              </div>
            )}
            {result.analysis_meta?.compression?.heavily_compressed && (
              <div className="compression-note">
                <AlertTriangle size={12} style={{ verticalAlign: -2, marginRight: 6 }} />
                This file appears heavily compressed (common after WhatsApp, Instagram, or repeated
                re-sharing) — detection accuracy may be reduced.
              </div>
            )}
            <div className="result-actions">
              {hasFeature('report') ? (
                <button
                  type="button"
                  className="download-report-btn"
                  onClick={onDownload}
                  disabled={downloadingId === result.id}
                >
                  <FileDown size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
                  {downloadingId === result.id ? 'Preparing…' : 'Download Report (PDF)'}
                </button>
              ) : (
                <button
                  type="button"
                  className="download-report-btn download-report-btn-locked"
                  onClick={() => upgrade()}
                  disabled={upgrading}
                >
                  <Lock size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
                  PDF Report — upgrade to Starter
                </button>
              )}
              {hasFeature('certificate') ? (
                <button
                  type="button"
                  className="download-report-btn"
                  onClick={onDownloadCertificate}
                  disabled={generatingCertificate}
                >
                  <Award size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
                  {generatingCertificate ? 'Preparing…' : 'Download Certificate'}
                </button>
              ) : (
                <button
                  type="button"
                  className="download-report-btn download-report-btn-locked"
                  onClick={() => upgrade()}
                  disabled={upgrading}
                >
                  <Lock size={13} style={{ verticalAlign: -2, marginRight: 6 }} />
                  Certificate — upgrade to Starter
                </button>
              )}
              {upgradeError && <p className="error-message">{upgradeError}</p>}
            </div>
            <div style={{ position: 'fixed', left: -99999, top: 0 }} aria-hidden="true">
              <VerificationCertificate
                ref={certificateRef}
                caseId={caseIdFor(result.id)}
                mediaType={result.media_type}
                detectionType={result.detection_type}
                verdict={result.verdict}
                confidence={result.confidence}
                uploadedAt={result.uploaded_at}
                fileHash={result.file_hash}
                modelVersion={result.analysis_meta?.model_version}
                confirmed={result.review_status === 'confirmed'}
              />
            </div>
            {locked.includes('fingerprint') && (
              <LockedSection
                compact
                title="File fingerprint (SHA-256)"
                description="A unique fingerprint proving this exact file was checked."
              >
                <HashPlaceholder />
              </LockedSection>
            )}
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
                      <div className={`sig-fill ${sigKind(key)}`} style={{ width: `${pct}%` }} />
                    </div>
                  </div>
                ))}
            </div>
          )}

          {result.analysis_meta?.people?.length > 1 && (
            <div className="people-block">
              <div className="frame-timeline-label">
                People in this video
                <span className="frame-timeline-hint">each person was checked separately</span>
              </div>
              <ul className="people-list">
                {result.analysis_meta.people.map((p) => (
                  <li className="person-row" key={p.person}>
                    {p.thumbnail_path ? (
                      <img className="person-thumb" src={heatmapUrl(p.thumbnail_path)} alt={`Person ${p.person}`} />
                    ) : (
                      <div className="person-thumb person-thumb-locked" aria-hidden="true"><Lock size={14} /></div>
                    )}
                    <div className="person-info">
                      <span className="person-name">Person {p.person}</span>
                      <span className="person-seen">seen in {p.frames_seen} of {p.frames_sampled} sampled frames</span>
                    </div>
                    <div className={`verdict-badge ${badgeClass(p.verdict)}`}>{p.verdict}</div>
                    <b className="person-confidence">{p.confidence.toFixed(1)}%</b>
                  </li>
                ))}
              </ul>
            </div>
          )}

          {result.explanation && (
            <div className="report-detail">
              <h3>Detection Report</h3>
              <p>{result.explanation}</p>
              {locked.includes('visual_evidence') && (
                <LockedSection
                  title="Heatmap & frame-by-frame view"
                  description="See exactly where the model looked, and which moments of a video looked manipulated."
                >
                  <EvidencePlaceholder />
                </LockedSection>
              )}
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
                        data-tooltip={`${formatTimestamp(entry.time)}${entry.person ? ` — Person ${entry.person}` : ''} — ${timelineLabel(entry.fake_pct)} (${entry.fake_pct}% fake signal) — click to inspect`}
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
                  <div className="frame-timeline-label keyframe-grid-label">Keyframes</div>
                  <div className="keyframe-grid">
                    {result.timeline.map((entry, i) => {
                      const isActive = selectedFrame
                        ? selectedFrame === entry
                        : entry.heatmap_path === result.heatmap_path;
                      return (
                        <button
                          type="button"
                          key={i}
                          className={`keyframe-thumb ${isActive ? 'active' : ''}`}
                          onClick={() => entry.heatmap_path && setSelectedFrame(entry)}
                          disabled={!entry.heatmap_path}
                          data-tooltip={`${formatTimestamp(entry.time)}${entry.person ? ` — Person ${entry.person}` : ''} — ${timelineLabel(entry.fake_pct)} (${entry.fake_pct}% fake signal)`}
                        >
                          {entry.heatmap_path && (
                            <img src={heatmapUrl(entry.heatmap_path)} alt={`Frame at ${formatTimestamp(entry.time)}`} />
                          )}
                        </button>
                      );
                    })}
                  </div>
                </div>
              )}
              {locked.includes('metadata') ? (
                <LockedSection
                  title="File metadata & analysis info"
                  description="Camera and EXIF details, video codec and technical details of how this file was analysed."
                >
                  <MetadataPlaceholder />
                </LockedSection>
              ) : (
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
              )}
              {locked.includes('provenance') ? (
                <LockedSection
                  title="Content provenance (C2PA)"
                  description="Whether this file carries signed Content Credentials, and who made it."
                >
                  <ProvenancePlaceholder />
                </LockedSection>
              ) : (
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
              )}
              {!locked.includes('metadata') && result.analysis_meta && (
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
          <LockedSection
            locked={!hasFeature('fact_check')}
            title="Fact-check a claim about this upload"
            description="Check a claim against live web sources with the fact-check assistant."
          >
          <div className="fact-check-section">
            <h3>Fact-check a claim about this {result.media_type}</h3>
            <textarea
              className="fact-check-claim-input"
              placeholder="e.g. 'this video shows yesterday's flooding in Karachi' — claim about this upload"
              value={claimText}
              onChange={(e) => setClaimText(e.target.value)}
            />
            <button
              className="btn analyze-btn"
              onClick={onFactCheck}
              disabled={!claimText.trim() || factCheckSubmitting}
            >
              {factCheckSubmitting ? 'Checking…' : 'Check Claim'}
            </button>
            {factCheckError && <p className="error-message analyze-error">{factCheckError}</p>}
            <FactCheckResult result={factCheckResult} />
          </div>
          </LockedSection>
        </div>
      </motion.div>
    </AnimatePresence>
  );
}

export default AnalysisResult;
