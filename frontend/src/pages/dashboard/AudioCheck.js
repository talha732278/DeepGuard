import { useState } from 'react';
import { motion, AnimatePresence } from 'framer-motion';
import { UploadCloud, AlertTriangle, RotateCcw } from 'lucide-react';
import { analyzeAudio, getErrorMessage } from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import { useDuplicateCheck } from '../../hooks/useDuplicateCheck';
import { AUDIO_EXTENSIONS } from '../../utils/dashboardHelpers';
import AnalysisResult from '../../components/AnalysisResult';

function AudioCheck() {
  const { refreshHistory, refreshStats } = useDashboard();
  const { pendingDuplicate, checkingDuplicate, checkBeforeAnalyze, cancelDuplicate, clearDuplicate } =
    useDuplicateCheck();
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [result, setResult] = useState(null);
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(false);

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
    if (!AUDIO_EXTENSIONS.includes(ext)) {
      setFile(null);
      setFileName('');
      setError(`That file doesn't look like audio (expected .${AUDIO_EXTENSIONS.join(', .')}).`);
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
      const res = await analyzeAudio(file);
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
    const proceed = await checkBeforeAnalyze(file, 'audio', null);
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
      <h2>Audio Checking</h2>

      <div className="step-block">
        <div className="step-label">What we're checking for</div>
        <div className="detection-pill detection-pill-fixed">Voice Spoof Detection</div>
      </div>

      <div className="step-block">
        <div className="step-label">Upload your file</div>
        <div className="upload-controls">
          <label className={`file-input-label ${fileName ? 'has-file' : ''}`}>
            <UploadCloud size={16} style={{ verticalAlign: -3, marginRight: 8, opacity: 0.7 }} />
            {fileName || `Choose audio file (.${AUDIO_EXTENSIONS.join(', .')})`}
            <input type="file" onChange={handleFileChange} accept="audio/*" />
          </label>
          <button className="analyze-btn" onClick={handleAnalyze} disabled={loading || checkingDuplicate || !file}>
            {(loading || checkingDuplicate) && <span className="spinner" />}
            {loading ? 'Analyzing...' : checkingDuplicate ? 'Checking...' : 'Analyze'}
          </button>
        </div>
        <div className="upload-hint">
          Accepted formats: <b>{AUDIO_EXTENSIONS.map((e) => e.toUpperCase()).join(', ')}</b>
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
              You already analyzed this exact file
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

export default AudioCheck;
