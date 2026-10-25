import { screen, fireEvent, waitFor } from '@testing-library/react';
import { toCanvas } from 'qrcode';
import VideoCheck from './VideoCheck';
import { analyzeVideo, checkDuplicate, getMyUploads, getMyStats } from '../../api';
import { renderWithProviders, emptyStats, makeFile } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  analyzeImage: jest.fn(),
  analyzeVideo: jest.fn(),
  checkDuplicate: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  changePassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

// The certificate (always mounted off-screen alongside any result) draws a
// QR code on mount -- mocked here even though this file never exercises
// the download flow itself, so jsdom's missing canvas implementation
// doesn't produce console noise from the real library's silently-caught
// rejection on every test.
jest.mock('qrcode', () => ({
  toCanvas: jest.fn().mockResolvedValue(undefined),
}));

beforeEach(() => {
  analyzeVideo.mockReset();
  checkDuplicate.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  checkDuplicate.mockResolvedValue({ data: { is_duplicate: false } });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  // resetMocks (CRA's jest default) wipes mockResolvedValue between tests.
  toCanvas.mockResolvedValue(undefined);
});

function renderVideoCheck() {
  return renderWithProviders(<VideoCheck />);
}

test('defaults to Deepfake / Face-Swap and lets the user switch to AI-Generated Video', async () => {
  renderVideoCheck();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  expect(screen.getByText('Deepfake / Face-Swap')).toBeInTheDocument();
  expect(screen.getByText('AI-Generated Video')).toBeInTheDocument();
});

test('uploading a mismatched file type shows a validation error and blocks analysis', async () => {
  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });

  expect(await screen.findByText(/doesn't look like a video/i)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /analyze/i })).toBeDisabled();
  expect(analyzeVideo).not.toHaveBeenCalled();
});

test('video analysis sends the selected detection_type to the real API', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 2, media_type: 'video', detection_type: 'ai_generated', verdict: 'AI-GENERATED', confidence: 88.1,
      class_scores: { ai_generated: 88.1, real: 11.9 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });

  renderVideoCheck();
  fireEvent.click(screen.getByText('AI-Generated Video'));

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await waitFor(() => expect(analyzeVideo).toHaveBeenCalledWith(expect.any(File), 'ai_generated'));
  expect(await screen.findByText('AI-GENERATED', { selector: '.verdict-badge' })).toBeInTheDocument();
});

test('a video whose audio track is UNCERTAIN (quality-gated or just not confidently spoof) shows no audio section at all', async () => {
  // Real audio scores UNCERTAIN ~99% of the time under the calibrated
  // threshold (REAL is never auto-asserted — see AUDIO_CONFIDENT_SPOOF_
  // THRESHOLD in main.py), so showing this unconditionally would be noise
  // on almost every real video. The section only earns its place when it
  // actually catches a spoofed voice.
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 3, media_type: 'video', detection_type: 'ai_generated', verdict: 'REAL', confidence: 90.0,
      class_scores: { ai_generated: 10.0, real: 90.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      audio_analysis: { verdict: 'UNCERTAIN', confidence: null, class_scores: null, quality_issue: 'too quiet to analyze reliably' },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.queryByText('Audio track analysis')).not.toBeInTheDocument();
});

test('a video with no audio track at all says so explicitly', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 7, media_type: 'video', detection_type: 'ai_generated', verdict: 'REAL', confidence: 90.0,
      class_scores: { ai_generated: 10.0, real: 90.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      audio_analysis: { verdict: 'NO_AUDIO', confidence: null, class_scores: null, quality_issue: null },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Audio track analysis');
  expect(screen.getByText(/no audio track was found/i)).toBeInTheDocument();
});

test('a video whose audio track catches a spoofed voice shows the audio section with its breakdown', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 6, media_type: 'video', detection_type: 'ai_generated', verdict: 'REAL', confidence: 90.0,
      class_scores: { ai_generated: 10.0, real: 90.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      audio_analysis: { verdict: 'SPOOF', confidence: 99.1, class_scores: { bonafide: 0.9, spoof: 99.1 } },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Audio track analysis');
  expect(screen.getByText('SPOOF', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText('99.1%')).toBeInTheDocument();
});

test('a video scan with a frame timeline renders one segment per sampled frame, merged into labeled ranges', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 5, media_type: 'video', detection_type: 'deepfake', verdict: 'DEEPFAKE', confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 5.0 }, { time: 1.0, fake_pct: 10.0 }, { time: 2.0, fake_pct: 15.0 },
        { time: 3.0, fake_pct: 70.0 }, { time: 4.0, fake_pct: 80.0 },
      ],
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });
  expect(document.querySelectorAll('.timeline-seg')).toHaveLength(5);
  const summary = document.querySelector('.timeline-summary').textContent;
  expect(summary).toContain('00:00–00:02 likely real');
  expect(summary).toContain('00:03–00:04 likely AI');
  expect(document.querySelectorAll('.timeline-summary-seg')).toHaveLength(2);
});

test('clicking a frame in the timeline swaps the heatmap to that frame, and a reset link brings back the default', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 4, media_type: 'video', detection_type: 'deepfake', verdict: 'DEEPFAKE', confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 }, heatmap_path: 'uploads/heatmap_test_frame1.jpg', explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 12.0, heatmap_path: 'uploads/heatmap_test_frame0.jpg' },
        { time: 1.5, fake_pct: 88.0, heatmap_path: 'uploads/heatmap_test_frame1.jpg' },
      ],
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });

  const segments = document.querySelectorAll('.timeline-seg');
  fireEvent.click(segments[0]);
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame0.jpg');

  fireEvent.click(screen.getByText(/back to most suspicious frame/));
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame1.jpg');
});

test('the keyframe grid stays in sync with the timeline bar in both directions', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 5, media_type: 'video', detection_type: 'deepfake', verdict: 'DEEPFAKE', confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 }, heatmap_path: 'uploads/heatmap_test_frame1.jpg', explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 12.0, heatmap_path: 'uploads/heatmap_test_frame0.jpg' },
        { time: 1.5, fake_pct: 88.0, heatmap_path: 'uploads/heatmap_test_frame1.jpg' },
      ],
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });

  const thumbs = document.querySelectorAll('.keyframe-thumb');
  expect(thumbs).toHaveLength(2);
  // No click yet -- the default (most-suspicious) frame's thumbnail starts active.
  expect(thumbs[1]).toHaveClass('active');
  expect(thumbs[0]).not.toHaveClass('active');

  // Clicking the OTHER frame in the timeline bar should move the active
  // thumbnail too, not just swap the big heatmap image.
  const segments = document.querySelectorAll('.timeline-seg');
  fireEvent.click(segments[0]);
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame0.jpg');
  expect(thumbs[0]).toHaveClass('active');
  expect(thumbs[1]).not.toHaveClass('active');

  // And clicking a thumbnail directly should swap the big heatmap and the
  // timeline bar's own selection, the other direction of the same sync.
  fireEvent.click(thumbs[1]);
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame1.jpg');
  expect(segments[1]).toHaveClass('selected');
  expect(segments[0]).not.toHaveClass('selected');
});

test('a video scan renders real codec/FPS/resolution and creation-date technical metadata', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 14, media_type: 'video', detection_type: 'deepfake', verdict: 'FACESWAP', confidence: 77.1,
      class_scores: { faceswap: 77.1, real: 21.2, deepfake: 1.7 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      file_metadata: { codec: 'avc1', fps: 25.0, resolution: '1280x720', creation_date: '2023-05-14 10:22:31' },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FACESWAP', { selector: '.verdict-badge' });
  expect(screen.getByText('avc1')).toBeInTheDocument();
  expect(screen.getByText('1280x720')).toBeInTheDocument();
  expect(screen.getByText('2023-05-14 10:22:31')).toBeInTheDocument();
});

test('a video scan with no readable technical metadata shows the honest video-specific message', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 15, media_type: 'video', detection_type: 'deepfake', verdict: 'REAL', confidence: 90.0,
      class_scores: { faceswap: 2.0, real: 90.0, deepfake: 8.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      file_metadata: null,
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.getByText(/no technical metadata could be read/i)).toBeInTheDocument();
});

test('video analysis checks for a duplicate scoped to the selected detection_type', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: false } });

  renderVideoCheck();
  fireEvent.click(screen.getByText('AI-Generated Video'));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await waitFor(() =>
    expect(checkDuplicate).toHaveBeenCalledWith(expect.any(String), 'video', 'ai_generated')
  );
});

test('a duplicate video shows the interrupt prompt, and switching detection type clears it', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: true, existing_verdict: 'DEEPFAKE' } });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  expect(await screen.findByText(/already analyzed this exact file/i)).toBeInTheDocument();
  expect(analyzeVideo).not.toHaveBeenCalled();

  fireEvent.click(screen.getByText('AI-Generated Video'));
  await waitFor(() => expect(screen.queryByText(/already analyzed this exact file/i)).not.toBeInTheDocument());
});

test('Analyze Anyway on a duplicate video prompt proceeds with the real analysis', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: true, existing_verdict: 'DEEPFAKE' } });
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 22, media_type: 'video', detection_type: 'deepfake', verdict: 'DEEPFAKE', confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText(/already analyzed this exact file/i);

  fireEvent.click(screen.getByRole('button', { name: 'Analyze Anyway' }));

  expect(await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(analyzeVideo).toHaveBeenCalledTimes(1);
});

test('a deepfake scan with several people lists each person with their own verdict', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 21, media_type: 'video', detection_type: 'deepfake', verdict: 'FACESWAP', confidence: 63.9,
      class_scores: { deepfake: 24.1, faceswap: 63.9, real: 12.0 }, heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: '2 people were analyzed separately; Person 2 was flagged.',
      analysis_meta: {
        face_count: 2,
        people: [
          { person: 1, verdict: 'REAL', confidence: 90.5, frames_seen: 10, frames_sampled: 10, thumbnail_path: 'uploads/person_clip.mp4_1.jpg' },
          { person: 2, verdict: 'FACESWAP', confidence: 63.9, frames_seen: 9, frames_sampled: 10, thumbnail_path: 'uploads/person_clip.mp4_2.jpg' },
        ],
      },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('People in this video');
  const rows = document.querySelectorAll('.person-row');
  expect(rows).toHaveLength(2);
  expect(rows[0]).toHaveTextContent('Person 1');
  expect(rows[0]).toHaveTextContent('REAL');
  expect(rows[0]).toHaveTextContent('90.5%');
  expect(rows[1]).toHaveTextContent('Person 2');
  expect(rows[1]).toHaveTextContent('FACESWAP');
  expect(rows[1]).toHaveTextContent('seen in 9 of 10 sampled frames');
  expect(screen.getByAltText('Person 2')).toHaveAttribute('src', expect.stringMatching(/\/uploads\/person_clip\.mp4_2\.jpg$/));
});

test('a deepfake scan with a single person shows no separate people list', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 22, media_type: 'video', detection_type: 'deepfake', verdict: 'REAL', confidence: 91.0,
      class_scores: { deepfake: 5.0, faceswap: 4.0, real: 91.0 }, heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      analysis_meta: {
        face_count: 1,
        people: [{ person: 1, verdict: 'REAL', confidence: 91.0, frames_seen: 10, frames_sampled: 10, thumbnail_path: 'uploads/p.jpg' }],
      },
    },
  });

  renderVideoCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.queryByText('People in this video')).not.toBeInTheDocument();
});
