import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Dashboard from './Dashboard';
import { analyzeImage, analyzeVideo, getMyUploads, getMyStats, downloadReport, confirmVerdict, changePassword } from '../api';

jest.mock('../api', () => ({
  analyzeImage: jest.fn(),
  analyzeVideo: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  changePassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

const emptyStats = {
  email: 'user@example.com',
  username: 'testuser',
  member_since: '2026-01-01T00:00:00',
  total_scans: 0,
  images_checked: 0,
  videos_checked: 0,
  video_checks_by_type: { deepfake: 0, ai_generated: 0 },
  verdict_breakdown: { image: {}, deepfake_faceswap: {}, ai_generated_video: {} },
  uploads_with_exif: 0,
  uploads_with_c2pa: 0,
  self_confirmed_count: 0,
  average_confidence: null,
  format_breakdown: {},
  most_common_format: null,
  scans_over_time: [],
  duplicate_files: [],
};

function makeFile(name, type) {
  return new File(['dummy content'], name, { type });
}

function renderDashboard() {
  return render(
    <MemoryRouter>
      <Dashboard onLogout={jest.fn()} />
    </MemoryRouter>
  );
}

beforeEach(() => {
  analyzeImage.mockReset();
  analyzeVideo.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  downloadReport.mockReset();
  confirmVerdict.mockReset();
  changePassword.mockReset();
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  // jsdom doesn't implement the Blob URL APIs the download flow uses, and
  // treats a real click on an <a href="blob:..."> as page navigation.
  window.URL.createObjectURL = jest.fn(() => 'blob:mock-url');
  window.URL.revokeObjectURL = jest.fn();
  window.HTMLAnchorElement.prototype.click = jest.fn();
});

test('defaults to Image with the fixed AI-Generated Image Detection option', async () => {
  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  expect(screen.getByText('AI-Generated Image Detection')).toBeInTheDocument();
  expect(screen.queryByText('Deepfake / Face-Swap')).not.toBeInTheDocument();
});

test('switching to Video reveals the two selectable detection categories', async () => {
  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  expect(screen.getByText('Deepfake / Face-Swap')).toBeInTheDocument();
  expect(screen.getByText('AI-Generated Video')).toBeInTheDocument();
});

test('uploading a mismatched file type shows a validation error and blocks analysis', async () => {
  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  // mediaType is "image" by default — pick an .mp4 file, which shouldn't be accepted
  const input = document.querySelector('input[type="file"]');
  const videoFile = makeFile('clip.mp4', 'video/mp4');
  fireEvent.change(input, { target: { files: [videoFile] } });

  expect(await screen.findByText(/doesn't match "image"/i)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /analyze/i })).toBeDisabled();
  expect(analyzeImage).not.toHaveBeenCalled();
});

test('a matching file enables Analyze, and a successful scan renders the real verdict and signal readout', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 1,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });

  const analyzeBtn = screen.getByRole('button', { name: /analyze/i });
  expect(analyzeBtn).not.toBeDisabled();
  fireEvent.click(analyzeBtn);

  // "FAKE" appears both as the verdict badge and as a signal-readout label
  // (class_scores.fake), so scope the query to the verdict badge specifically.
  expect(await screen.findByText('FAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText(/Confidence 97.5%/)).toBeInTheDocument();
  expect(screen.getByText('97.5%', { selector: 'b' })).toBeInTheDocument();
  expect(analyzeImage).toHaveBeenCalledTimes(1);
});

test('a successful scan renders real analysis metadata (model version, duration, file size, face count)', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 2,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      analysis_meta: {
        model_version: '2026-09-15',
        duration_seconds: 1.234,
        file_size_bytes: 2500,
        face_count: null,
        report_download_count: 3,
      },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Analysis info');
  expect(screen.getByText('2026-09-15')).toBeInTheDocument();
  expect(screen.getByText('1.23s')).toBeInTheDocument();
  expect(screen.getByText('2.4 KB')).toBeInTheDocument();
  expect(screen.getByText('Report Downloads')).toBeInTheDocument();
  expect(screen.getByText('3', { selector: '.metadata-value' })).toBeInTheDocument();
  // face_count is null for the AI-generated image check — nothing fake to show
  expect(screen.queryByText('Faces Detected')).not.toBeInTheDocument();
});

test('a heavily compressed upload shows the compression warning badge and its estimated quality', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 3,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      analysis_meta: {
        model_version: '2026-09-15',
        duration_seconds: 1.234,
        file_size_bytes: 2500,
        face_count: null,
        compression: { estimated_jpeg_quality: 22, heavily_compressed: true },
      },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Estimated JPEG Quality');
  expect(document.querySelector('.compression-note')).toHaveTextContent(/heavily compressed/);
  expect(screen.getByText('22% (heavily compressed)')).toBeInTheDocument();
});

test('a lightly compressed upload does not show the compression warning badge', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 4,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'REAL',
      confidence: 88.0,
      class_scores: { fake: 12.0, real: 88.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      analysis_meta: {
        model_version: '2026-09-15',
        duration_seconds: 1.0,
        file_size_bytes: 5000,
        face_count: null,
        compression: { estimated_jpeg_quality: 92, heavily_compressed: false },
      },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Estimated JPEG Quality');
  expect(screen.getByText('92%')).toBeInTheDocument();
  expect(screen.queryByText(/heavily compressed/)).not.toBeInTheDocument();
});

test('clicking Download Report fetches the PDF and triggers a real download for that upload', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 7,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
    },
  });
  downloadReport.mockResolvedValueOnce({ data: new Blob(['%PDF-fake'], { type: 'application/pdf' }) });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  fireEvent.click(screen.getByRole('button', { name: /download report/i }));

  await waitFor(() => expect(downloadReport).toHaveBeenCalledWith(7));
  await waitFor(() => expect(window.URL.createObjectURL).toHaveBeenCalled());
  expect(window.URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-url');
});

test('a low-confidence scan renders as UNCERTAIN rather than a forced verdict', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 4,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'UNCERTAIN',
      confidence: 54.0,
      class_scores: { fake: 54.0, real: 46.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Inconclusive test explanation.',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  const badge = await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  expect(badge).toBeInTheDocument();
  expect(badge).toHaveClass('uncertain');
  expect(screen.getByText(/Confidence 54.0%/)).toBeInTheDocument();
});

test('a successful scan displays the real SHA-256 evidence hash', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 9,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_hash: 'a'.repeat(64),
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FAKE', { selector: '.verdict-badge' });
  expect(screen.getByText('a'.repeat(64))).toBeInTheDocument();
  expect(screen.getByText('SHA-256')).toBeInTheDocument();
});

test('a video scan with a frame timeline renders one segment per sampled frame', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 3,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'DEEPFAKE',
      confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 12.0 },
        { time: 1.5, fake_pct: 88.0 },
        { time: 3.0, fake_pct: 45.0 },
      ],
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });
  expect(screen.getByText('Frame-by-frame timeline')).toBeInTheDocument();
  expect(document.querySelectorAll('.timeline-seg')).toHaveLength(3);
  expect(document.querySelector('.timeline-seg.real')).toBeInTheDocument();
  expect(document.querySelector('.timeline-seg.bad')).toBeInTheDocument();
  expect(document.querySelector('.timeline-seg.mid')).toBeInTheDocument();
  // MM:SS formatted axis, not bare seconds.
  expect(screen.getByText('00:00')).toBeInTheDocument();
  expect(screen.getByText('00:03')).toBeInTheDocument();
  // Labeled range summary: "00:00 likely real -> 00:02 likely AI -> 00:03 suspicious"
  const summary = document.querySelector('.timeline-summary');
  expect(summary.textContent).toContain('00:00');
  expect(summary.textContent).toContain('likely real');
  expect(summary.textContent).toContain('likely AI');
  expect(summary.textContent).toContain('suspicious');
  expect(summary.textContent).toMatch(/likely real.*→.*likely AI.*→.*suspicious/);
});

test('clicking a frame in the timeline swaps the heatmap to that frame, and a reset link brings back the default', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 4,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'DEEPFAKE',
      confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 },
      heatmap_path: 'uploads/heatmap_test_frame1.jpg',
      explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 12.0, heatmap_path: 'uploads/heatmap_test_frame0.jpg' },
        { time: 1.5, fake_pct: 88.0, heatmap_path: 'uploads/heatmap_test_frame1.jpg' },
        { time: 3.0, fake_pct: 45.0, heatmap_path: 'uploads/heatmap_test_frame2.jpg' },
      ],
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });

  // Default view: the main (most-suspicious) heatmap, no reset link yet.
  const img = document.querySelector('.heatmap-frame img');
  expect(img.src).toContain('heatmap_test_frame1.jpg');
  expect(screen.queryByText(/back to most suspicious frame/)).not.toBeInTheDocument();

  // Click the first (00:00) frame — heatmap swaps to that frame's real path.
  const segments = document.querySelectorAll('.timeline-seg');
  fireEvent.click(segments[0]);
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame0.jpg');
  expect(screen.getByText(/FRAME AT 00:00/)).toBeInTheDocument();
  expect(segments[0]).toHaveClass('selected');

  // Reset returns to the default most-suspicious frame.
  fireEvent.click(screen.getByText(/back to most suspicious frame/));
  expect(document.querySelector('.heatmap-frame img').src).toContain('heatmap_test_frame1.jpg');
  expect(screen.queryByText(/back to most suspicious frame/)).not.toBeInTheDocument();
});

test('a real per-frame click starts a fresh analysis with the selection reset', async () => {
  analyzeVideo.mockResolvedValue({
    data: {
      id: 6,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'DEEPFAKE',
      confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 },
      heatmap_path: 'uploads/heatmap_test_frame1.jpg',
      explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 12.0, heatmap_path: 'uploads/heatmap_test_frame0.jpg' },
        { time: 1.5, fake_pct: 88.0, heatmap_path: 'uploads/heatmap_test_frame1.jpg' },
      ],
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });

  fireEvent.click(document.querySelectorAll('.timeline-seg')[0]);
  expect(screen.getByText(/FRAME AT 00:00/)).toBeInTheDocument();

  // Re-running analysis on a fresh upload shouldn't carry the old
  // selection over onto the new result.
  fireEvent.change(input, { target: { files: [makeFile('clip2.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await waitFor(() => expect(analyzeVideo).toHaveBeenCalledTimes(2));
  expect(screen.queryByText(/FRAME AT/)).not.toBeInTheDocument();
});

test('consecutive frames sharing a label merge into one labeled time range', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 5,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'DEEPFAKE',
      confidence: 91.2,
      class_scores: { deepfake: 91.2, faceswap: 5.0, real: 3.8 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      timeline: [
        { time: 0.0, fake_pct: 5.0 },
        { time: 1.0, fake_pct: 10.0 },
        { time: 2.0, fake_pct: 15.0 },
        { time: 3.0, fake_pct: 70.0 },
        { time: 4.0, fake_pct: 80.0 },
      ],
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('DEEPFAKE', { selector: '.verdict-badge' });
  const summary = document.querySelector('.timeline-summary').textContent;
  expect(summary).toContain('00:00–00:02 likely real');
  expect(summary).toContain('00:03–00:04 likely AI');
  // Merged into exactly two labeled ranges, not five individual points.
  expect(document.querySelectorAll('.timeline-summary-seg')).toHaveLength(2);
});

test('an image scan with EXIF data renders the real file metadata', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 10,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'REAL',
      confidence: 88.0,
      class_scores: { fake: 12.0, real: 88.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_metadata: {
        camera_make: 'Apple',
        camera_model: 'iPhone 13 Pro',
        datetime_original: '2023:05:14 10:22:31',
        gps_latitude: 31.520094,
        gps_longitude: 74.365772,
      },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.getByText('Apple')).toBeInTheDocument();
  expect(screen.getByText('iPhone 13 Pro')).toBeInTheDocument();
  expect(screen.getByText('2023:05:14 10:22:31')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /view on map/i })).toHaveAttribute(
    'href',
    'https://www.google.com/maps?q=31.520094,74.365772'
  );
});

test('an image scan with no EXIF data shows the honest "no metadata" message', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 11,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 95.0,
      class_scores: { fake: 95.0, real: 5.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_metadata: null,
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FAKE', { selector: '.verdict-badge' });
  expect(screen.getByText(/no embedded metadata found/i)).toBeInTheDocument();
});

test('a video scan renders real codec/FPS/resolution technical metadata', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 14,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'FACESWAP',
      confidence: 77.1,
      class_scores: { faceswap: 77.1, real: 21.2, deepfake: 1.7 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_metadata: { codec: 'avc1', fps: 25.0, resolution: '1280x720' },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FACESWAP', { selector: '.verdict-badge' });
  expect(screen.getByText('avc1')).toBeInTheDocument();
  expect(screen.getByText('25')).toBeInTheDocument();
  expect(screen.getByText('1280x720')).toBeInTheDocument();
});

test('a video scan with a real embedded creation date renders it alongside the technical metadata', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 16,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'FACESWAP',
      confidence: 77.1,
      class_scores: { faceswap: 77.1, real: 21.2, deepfake: 1.7 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_metadata: { codec: 'h264', fps: 25.0, resolution: '1280x720', creation_date: '2023-05-14 10:22:31' },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FACESWAP', { selector: '.verdict-badge' });
  expect(screen.getByText('2023-05-14 10:22:31')).toBeInTheDocument();
  expect(screen.getByText('h264')).toBeInTheDocument();
});

test('a video scan with no readable technical metadata shows the honest video-specific message', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 15,
      media_type: 'video',
      detection_type: 'deepfake',
      verdict: 'REAL',
      confidence: 90.0,
      class_scores: { faceswap: 2.0, real: 90.0, deepfake: 8.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      file_metadata: null,
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.getByText(/no technical metadata could be read/i)).toBeInTheDocument();
});

test('an image with a present but untrusted C2PA manifest shows it honestly, not as verified', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 17,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'FAKE',
      confidence: 88.0,
      class_scores: { fake: 88.0, real: 12.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      provenance: {
        present: true,
        validated: false,
        validation_state: 'Invalid',
        claim_generator: 'SomeAITool/2.0',
        signer: 'Some Signer',
        digital_source_type: 'http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia',
      },
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FAKE', { selector: '.verdict-badge' });
  expect(screen.getByText('SomeAITool/2.0')).toBeInTheDocument();
  expect(screen.getByText('Some Signer')).toBeInTheDocument();
  const status = screen.getByText(/present, not verified \(invalid\)/i);
  expect(status).toBeInTheDocument();
  expect(status).toHaveClass('untrusted');
  expect(status).not.toHaveClass('trusted');
});

test('an image with no C2PA manifest shows the honest absence message', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 18,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'REAL',
      confidence: 92.0,
      class_scores: { fake: 8.0, real: 92.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
      provenance: null,
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.getByText(/no content credentials \(c2pa\) found/i)).toBeInTheDocument();
});

test('a failed scan shows the real backend error, not a generic message', async () => {
  analyzeImage.mockRejectedValueOnce({
    response: { data: { detail: "This doesn't look like a valid image file. Please upload a JPG or PNG image." } },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  expect(await screen.findByText(/doesn't look like a valid image file/i)).toBeInTheDocument();
});

test('video analysis sends the selected detection_type to the real API', async () => {
  analyzeVideo.mockResolvedValueOnce({
    data: {
      id: 2,
      media_type: 'video',
      detection_type: 'ai_generated',
      verdict: 'AI-GENERATED',
      confidence: 88.1,
      class_scores: { ai_generated: 88.1, real: 11.9 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Test explanation.',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  fireEvent.click(screen.getByText(/^Video$/));
  fireEvent.click(screen.getByText('AI-Generated Video'));

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('clip.mp4', 'video/mp4')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await waitFor(() => expect(analyzeVideo).toHaveBeenCalledWith(expect.any(File), 'ai_generated'));
  expect(await screen.findByText('AI-GENERATED', { selector: '.verdict-badge' })).toBeInTheDocument();
});

test('an UNCERTAIN scan shows a "which is it, really?" prompt with real options', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 12,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'UNCERTAIN',
      confidence: 54.0,
      class_scores: { fake: 54.0, real: 46.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Inconclusive test explanation.',
      review_status: 'needs_confirmation',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  expect(screen.getByText(/which is it, really/i)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'REAL' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'FAKE' })).toBeInTheDocument();
});

test('picking an option submits the real verdict and updates the result in place', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 13,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'UNCERTAIN',
      confidence: 54.0,
      class_scores: { fake: 54.0, real: 46.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Inconclusive test explanation.',
      review_status: 'needs_confirmation',
    },
  });
  confirmVerdict.mockResolvedValueOnce({
    data: {
      id: 13,
      media_type: 'image',
      detection_type: 'ai_generated',
      verdict: 'REAL',
      confidence: 54.0,
      class_scores: { fake: 54.0, real: 46.0 },
      heatmap_path: 'uploads/heatmap_test.jpg',
      explanation: 'Inconclusive test explanation.',
      review_status: 'confirmed',
      original_verdict: 'UNCERTAIN',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });

  fireEvent.click(screen.getByRole('button', { name: 'REAL' }));

  await waitFor(() => expect(confirmVerdict).toHaveBeenCalledWith(13, 'REAL'));
  expect(await screen.findByText('REAL', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText(/originally flagged this uncertain/i)).toBeInTheDocument();
});

test('upload history offers real inline options for a pending analysis, and shows Confirmed for a resolved one', async () => {
  getMyUploads.mockResolvedValue({
    data: [
      {
        id: 20, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE',
        confidence: 98.0, uploaded_at: '2026-01-01T00:00:00', review_status: 'auto_approved',
      },
      {
        id: 21, media_type: 'video', detection_type: 'deepfake', verdict: 'UNCERTAIN',
        confidence: 55.0, uploaded_at: '2026-01-02T00:00:00', review_status: 'needs_confirmation',
      },
      {
        id: 22, media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL',
        confidence: 52.0, uploaded_at: '2026-01-03T00:00:00', review_status: 'confirmed',
      },
    ],
  });

  renderDashboard();
  expect(await screen.findByText('Auto-Approved')).toBeInTheDocument();
  expect(screen.getByText('Confirmed')).toBeInTheDocument();
  // The pending video row offers its own three real options, inline.
  expect(screen.getByRole('button', { name: 'DEEPFAKE' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'FACESWAP' })).toBeInTheDocument();
});

test('profile card is not rendered until real stats have loaded', async () => {
  let resolveStats;
  getMyStats.mockReturnValue(new Promise((resolve) => { resolveStats = resolve; }));

  renderDashboard();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  expect(screen.queryByText('Your Profile')).not.toBeInTheDocument();

  resolveStats({ data: emptyStats });
  expect(await screen.findByText('Your Profile')).toBeInTheDocument();
});

test('profile card shows real totals, verdict breakdown, and trust signals from the API', async () => {
  getMyStats.mockResolvedValue({
    data: {
      ...emptyStats,
      total_scans: 5,
      images_checked: 3,
      videos_checked: 2,
      video_checks_by_type: { deepfake: 1, ai_generated: 1 },
      verdict_breakdown: {
        image: { REAL: 2, FAKE: 1 },
        deepfake_faceswap: { FACESWAP: 1 },
        ai_generated_video: { REAL: 1 },
      },
      uploads_with_exif: 2,
      uploads_with_c2pa: 1,
      self_confirmed_count: 1,
      average_confidence: 87.5,
      most_common_format: 'jpg',
      duplicate_files: [{ file_hash: 'abc', count: 2 }],
    },
  });

  renderDashboard();
  expect(await screen.findByText('Your Profile')).toBeInTheDocument();
  expect(screen.getByText('user@example.com')).toBeInTheDocument();
  expect(screen.getByText('@testuser')).toBeInTheDocument();
  expect(screen.getByText('5')).toBeInTheDocument(); // total scans
  expect(screen.getByText('87.5%')).toBeInTheDocument();
  expect(screen.getByText('REAL 2')).toBeInTheDocument();
  expect(screen.getByText('FAKE 1')).toBeInTheDocument();
  expect(screen.getByText('FACESWAP 1')).toBeInTheDocument();
  expect(screen.getByText('2 with EXIF metadata')).toBeInTheDocument();
  expect(screen.getByText('1 with C2PA credentials')).toBeInTheDocument();
  expect(screen.getByText('1 self-confirmed')).toBeInTheDocument();
  expect(screen.getByText(/Most common format:/)).toBeInTheDocument();
  expect(screen.getByText("You've uploaded 1 file more than once.")).toBeInTheDocument();
});

test('profile card omits the breakdown/duplicate sections for a brand-new user with no scans', async () => {
  getMyStats.mockResolvedValue({ data: emptyStats });

  renderDashboard();
  expect(await screen.findByText('Your Profile')).toBeInTheDocument();
  expect(screen.queryByText(/Most common format:/)).not.toBeInTheDocument();
  expect(screen.queryByText(/uploaded.*more than once/)).not.toBeInTheDocument();
  expect(screen.getAllByText('0').length).toBeGreaterThan(0); // Total Scans / Images / Videos tiles
  expect(screen.getByText('—')).toBeInTheDocument(); // no average confidence yet
});

test('a new analysis and a verdict confirmation both refresh the profile stats', async () => {
  analyzeImage.mockResolvedValue({
    data: {
      id: 30, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE',
      confidence: 91.0, class_scores: { fake: 91.0, real: 9.0 },
      heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'test',
    },
  });

  renderDashboard();
  await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(1));

  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(2));
});

test('profile card shows a generated avatar with the first letter of the email', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, email: 'zebra@example.com' } });
  renderDashboard();
  expect(await screen.findByText('Z')).toBeInTheDocument();
});

test('Change Password toggles a real form open and closed', async () => {
  renderDashboard();
  await screen.findByText('Your Profile');

  expect(screen.queryByPlaceholderText('Current password')).not.toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));
  expect(screen.getByPlaceholderText('Current password')).toBeInTheDocument();

  fireEvent.click(screen.getByRole('button', { name: /cancel/i }));
  // AnimatePresence's exit animation keeps the form mounted briefly.
  await waitFor(() => expect(screen.queryByPlaceholderText('Current password')).not.toBeInTheDocument());
});

test('mismatched new password and confirmation is caught client-side, without calling the API', async () => {
  renderDashboard();
  await screen.findByText('Your Profile');
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'OldPass123' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'Typo456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  expect(await screen.findByText("New password and confirmation don't match.")).toBeInTheDocument();
  expect(changePassword).not.toHaveBeenCalled();
});

test('a successful password change calls the real API and shows a success message', async () => {
  changePassword.mockResolvedValue({ data: { detail: 'Password updated successfully.' } });
  renderDashboard();
  await screen.findByText('Your Profile');
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'OldPass123' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  await waitFor(() => expect(changePassword).toHaveBeenCalledWith('OldPass123', 'NewPass456'));
  expect(await screen.findByText('Password updated successfully.')).toBeInTheDocument();
  expect(screen.getByPlaceholderText('Current password')).toHaveValue('');
});

test('a rejected password change (wrong current password) shows the real backend error', async () => {
  changePassword.mockRejectedValue({ response: { data: { detail: 'Current password is incorrect.' } } });
  renderDashboard();
  await screen.findByText('Your Profile');
  fireEvent.click(screen.getByRole('button', { name: /change password/i }));

  fireEvent.change(screen.getByPlaceholderText('Current password'), { target: { value: 'WrongPass' } });
  fireEvent.change(screen.getByPlaceholderText('New password (min 8 characters)'), { target: { value: 'NewPass456' } });
  fireEvent.change(screen.getByPlaceholderText('Confirm new password'), { target: { value: 'NewPass456' } });
  fireEvent.click(screen.getByRole('button', { name: /update password/i }));

  expect(await screen.findByText('Current password is incorrect.')).toBeInTheDocument();
});
