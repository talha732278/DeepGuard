// Shared pure helpers for the dashboard pages (History, ImageCheck,
// VideoCheck via AnalysisResult) — extracted from the old single-file
// Dashboard.js so they aren't duplicated across the split-out pages.
import { API_URL } from '../api';

export const IMAGE_EXTENSIONS = ['jpg', 'jpeg', 'png', 'webp'];
export const VIDEO_EXTENSIONS = ['mp4', 'mov', 'avi', 'webm'];
export const AUDIO_EXTENSIONS = ['wav', 'flac', 'mp3', 'm4a', 'ogg'];

export const badgeClass = (verdict) => {
  if (!verdict) return '';
  const v = verdict.toLowerCase();
  if (v === 'real') return 'real';
  if (v === 'deepfake') return 'deepfake';
  if (v === 'faceswap') return 'faceswap';
  if (v === 'ai-generated') return 'ai-generated';
  if (v === 'fake') return 'fake';
  if (v === 'spoof') return 'fake';
  if (v === 'uncertain') return 'uncertain';
  if (v === 'supported') return 'real';
  if (v === 'contradicted') return 'fake';
  if (v === 'unclear') return 'uncertain';
  return '';
};

// Audio's UNCERTAIN case is ~99% of genuine (non-spoofed) clips (see
// AUDIO_CONFIDENT_SPOOF_THRESHOLD in backend/main.py) — relabeled so it
// doesn't read as a failure/error state for the common case. Image/video
// UNCERTAIN is unaffected (that one really is a quality-gate failure, not
// the expected common outcome).
export const verdictLabel = (verdict, mediaType) => {
  if (mediaType === 'audio' && verdict === 'UNCERTAIN') return 'INCONCLUSIVE';
  return verdict;
};

// Mirrors report.py's _case_id_for exactly (same "DG-00042" format, pure
// function of the existing int PK, no new backend field needed) -- the
// private result object only ever has the raw id, while the public
// /verify/{case_id} response already carries the formatted case_id.
export const caseIdFor = (id) => `DG-${String(id).padStart(5, '0')}`;

export const detectionLabel = (item) => {
  if (item.media_type === 'image') return 'AI-Generated Image Check';
  if (item.media_type === 'audio') return 'Voice Spoof Check';
  if (item.detection_type === 'ai_generated') return 'AI-Generated Video Check';
  return 'Deepfake / Face-Swap Check';
};

// Heatmaps and thumbnails come back as server-signed, expiring /files/ links
// (the old public /uploads folder is gone), so they only need the API origin
// prefixed.
export const heatmapUrl = (path) => {
  if (!path) return null;
  if (path.startsWith('/files/')) return `${API_URL}${path}`;
  const filename = path.split(/[/\\]/).pop();
  return `${API_URL}/files/${filename}`;
};

export const sigKind = (key) => {
  if (key === 'real' || key === 'bonafide') return 'real';
  if (key === 'ai_generated') return 'mid';
  return 'bad'; // deepfake, faceswap, fake, spoof
};

export const sigLabel = (key) => key.replace('_', '-').toUpperCase();

export const formatFileSize = (bytes) => {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
};

export const verdictOptionsFor = (item) => {
  if (item.media_type === 'image') return ['REAL', 'FAKE'];
  if (item.media_type === 'audio') return ['REAL', 'SPOOF'];
  if (item.detection_type === 'ai_generated') return ['REAL', 'AI-GENERATED'];
  return ['REAL', 'DEEPFAKE', 'FACESWAP'];
};

export const timelineBucket = (pct) => {
  if (pct >= 60) return 'bad';
  if (pct >= 30) return 'mid';
  return 'real';
};

export const timelineLabel = (pct) => {
  if (pct >= 60) return 'likely AI';
  if (pct >= 30) return 'suspicious';
  return 'likely real';
};

export const formatTimestamp = (seconds) => {
  const total = Math.round(seconds);
  const mins = Math.floor(total / 60);
  const secs = total % 60;
  return `${String(mins).padStart(2, '0')}:${String(secs).padStart(2, '0')}`;
};

// Merges consecutive sampled frames that share the same likely-real /
// suspicious / likely-AI bucket into labeled time ranges, e.g.
// "00:00–00:04 likely real -> 00:05–00:11 suspicious" — a per-frame point
// reading isn't as readable as a real forensic timeline should be.
export const buildTimelineSegments = (timeline) => {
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

export const METADATA_LABELS = {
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
