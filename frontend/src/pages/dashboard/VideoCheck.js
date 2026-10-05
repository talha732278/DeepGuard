import { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { UploadCloud, AlertTriangle, RotateCcw } from 'lucide-react';
import { analyzeVideo, getErrorMessage } from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import { useDuplicateCheck } from '../../hooks/useDuplicateCheck';
import { VIDEO_EXTENSIONS } from '../../utils/dashboardHelpers';
import AnalysisResult from '../../components/AnalysisResult';

function VideoCheck() {
  const { refreshHistory, refreshStats } = useDashboard();
  const { pendingDuplicate, checkingDuplicate, checkBeforeAnalyze, cancelDuplicate, clearDuplicate } =
    useDuplicateCheck();
  const [detectionType, setDetectionType] = useState('deepfake');
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

  const handleDetectionTypeChange = (type) => {
    setDetectionType(type);
    setResult(null);
    setError('');
    cancelDuplicate();
  };

  const handleFileChange = (e) => {
    const f = e.target.files[0];
    setResult(null);
    setError('');
    cancelDuplicate();
    if (!f) {
      setFile(null);
      setFileName('');
      return;
    }
    const ext = f.name.split('.').pop().toLowerCase();
    if (!VIDEO_EXTENSIONS.includes(ext)) {
      setFile(null);
      setFileName('');
      setError(`That file doesn't look like a video (expected .${VIDEO_EXTENSIONS.join(', .')}).`);
      return;
    }
    setFile(f);
    setFileName(f.name);
  };

  const runAnalysis = async () => {
    setLoading(true);
    setResult(null);
    setError('');
    try {
      const res = await analyzeVideo(file, detectionType);
      setResult(res.data);
      refreshHistory();
      refreshStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Analysis failed. Please try again.'));
    }
    setLoading(false);
  };

  const handleAnalyze = async () => {
    if (!file) return;
    setError('');
    const proceed = await checkBeforeAnalyze(file, 'video', detectionType);
    if (proceed) await runAnalysis();
  };

  const handleAnalyzeAnyway = async () => {
    clearDuplicate();
    await runAnalysis();
  };

  return (
    <motion.div
      className="card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <h2>Video Checking</h2>

      <div className="step-block">
        <div className="step-label"><span className="step-num">1</span> What should we check for?</div>
        <div className="detection-options">
          <button
            type="button"
            className={`detection-pill ${detectionType === 'deepfake' ? 'active' : ''}`}
            onClick={() => handleDetectionTypeChange('deepfake')}
          >
            Deepfake / Face-Swap
          </button>
          <button
            type="button"
            className={`detection-pill ${detectionType === 'ai_generated' ? 'active' : ''}`}
            onClick={() => handleDetectionTypeChange('ai_generated')}
          >
            AI-Generated Video
          </button>
        </div>
      </div>

      <div className="step-block">
        <div className="step-label"><span className="step-num">2</span> Upload your file</div>
        <div className="upload-controls">
          <label className={`file-input-label ${fileName ? 'has-file' : ''}`}>
            <UploadCloud size={16} style={{ verticalAlign: -3, marginRight: 8, opacity: 0.7 }} />
            {fileName || `Choose video file (.${VIDEO_EXTENSIONS.join(', .')})`}
            <input type="file" onChange={handleFileChange} accept="video/*" />
          </label>
          <button className="analyze-btn" onClick={handleAnalyze} disabled={loading || checkingDuplicate || !file}>
            {(loading || checkingDuplicate) && <span className="spinner" />}
            {loading ? 'Analyzing...' : checkingDuplicate ? 'Checking...' : 'Analyze'}
          </button>
        </div>
        <div className="upload-hint">
          Accepted formats: <b>{VIDEO_EXTENSIONS.map((e) => e.toUpperCase()).join(', ')}</b>
        </div>
      </div>

      <AnimatePresence>
        {pendingDuplicate && (
          <motion.div
            className="confirm-prompt"
            initial={{ opacity: 0, height: 0 }}
            animate={{ opacity: 1, height: 'auto' }}
            exit={{ opacity: 0, height: 0 }}
            transition={{ duration: 0.25 }}
          >
            <div className="confirm-prompt-label">
              <RotateCcw size={12} style={{ verticalAlign: -2, marginRight: 6 }} />
              You already analyzed this exact file for this check
              {pendingDuplicate.existingUploadedAt
                ? ` on ${new Date(pendingDuplicate.existingUploadedAt).toLocaleString()}`
                : ''}
              {pendingDuplicate.existingVerdict ? ` — verdict was ${pendingDuplicate.existingVerdict}.` : '.'} Check
              your History to see it, or re-run the analysis.
            </div>
            <div className="confirm-options">
              <button type="button" className="confirm-option-btn" onClick={cancelDuplicate}>
                Cancel
              </button>
              <button type="button" className="confirm-option-btn" onClick={handleAnalyzeAnyway}>
                Analyze Anyway
              </button>
            </div>
          </motion.div>
        )}
      </AnimatePresence>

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

      <AnalysisResult result={result} onResultChange={setResult} onError={setError} />
    </motion.div>
  );
}

export default VideoCheck;
