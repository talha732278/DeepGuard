import { screen, fireEvent, waitFor } from '@testing-library/react';
import { toPng } from 'html-to-image';
import { toCanvas } from 'qrcode';
import ImageCheck from './ImageCheck';
import { analyzeImage, checkDuplicate, getMyUploads, getMyStats, downloadReport, confirmVerdict, factCheck } from '../../api';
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
  factCheck: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

jest.mock('html-to-image', () => ({
  toPng: jest.fn().mockResolvedValue('data:image/png;base64,mock'),
}));

jest.mock('qrcode', () => ({
  toCanvas: jest.fn().mockResolvedValue(undefined),
}));

beforeEach(() => {
  analyzeImage.mockReset();
  checkDuplicate.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  downloadReport.mockReset();
  confirmVerdict.mockReset();
  checkDuplicate.mockResolvedValue({ data: { is_duplicate: false } });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  // resetMocks (CRA's jest default) wipes mockResolvedValue between every
  // test, not just .mockReset() calls -- these two are called from a
  // useEffect via .then()/.catch() (not awaited), so an undefined return
  // after reset throws synchronously instead of silently resolving.
  toPng.mockResolvedValue('data:image/png;base64,mock');
  toCanvas.mockResolvedValue(undefined);
  window.URL.createObjectURL = jest.fn(() => 'blob:mock-url');
  window.URL.revokeObjectURL = jest.fn();
  window.HTMLAnchorElement.prototype.click = jest.fn();
});

function renderImageCheck() {
  return renderWithProviders(<ImageCheck />);
}

test('shows the fixed AI-Generated Image Detection context and no video-only controls', async () => {
  renderImageCheck();
  await waitFor(() => expect(getMyUploads).toHaveBeenCalled());
  expect(screen.getByText('AI-Generated Image Detection')).toBeInTheDocument();
  expect(screen.queryByText('Deepfake / Face-Swap')).not.toBeInTheDocument();
});

test('uploading a mismatched file type shows a validation error and blocks analysis', async () => {
  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  const videoFile = makeFile('clip.mp4', 'video/mp4');
  fireEvent.change(input, { target: { files: [videoFile] } });

  expect(await screen.findByText(/doesn't look like an image/i)).toBeInTheDocument();
  expect(screen.getByRole('button', { name: /analyze/i })).toBeDisabled();
  expect(analyzeImage).not.toHaveBeenCalled();
});

test('a matching file enables Analyze, and a successful scan renders the real verdict and signal readout', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 1, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });

  const analyzeBtn = screen.getByRole('button', { name: /analyze/i });
  expect(analyzeBtn).not.toBeDisabled();
  fireEvent.click(analyzeBtn);

  expect(await screen.findByText('FAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText(/Confidence 97.5%/)).toBeInTheDocument();
  expect(analyzeImage).toHaveBeenCalledTimes(1);
});

test('a heavily compressed upload shows the compression warning badge and its estimated quality', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 3, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      analysis_meta: { compression: { estimated_jpeg_quality: 22, heavily_compressed: true } },
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('Estimated JPEG Quality');
  expect(document.querySelector('.compression-note')).toHaveTextContent(/heavily compressed/);
  expect(screen.getByText('22% (heavily compressed)')).toBeInTheDocument();
});

test('clicking Download Report fetches the PDF and triggers a real download for that upload', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 7, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });
  downloadReport.mockResolvedValueOnce({ data: new Blob(['%PDF-fake'], { type: 'application/pdf' }) });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  fireEvent.click(screen.getByRole('button', { name: /download report/i }));

  await waitFor(() => expect(downloadReport).toHaveBeenCalledWith(7));
  await waitFor(() => expect(window.URL.createObjectURL).toHaveBeenCalled());
  expect(window.URL.revokeObjectURL).toHaveBeenCalledWith('blob:mock-url');
});

test('clicking Download Certificate renders a full certificate (QR, confidence, model version) and triggers a PNG download', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 8, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      file_hash: 'a'.repeat(64), uploaded_at: '2026-10-07T12:00:00Z',
      analysis_meta: { model_version: '2026-09-14' },
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  await waitFor(() => expect(toCanvas).toHaveBeenCalledWith(
    expect.anything(), expect.stringContaining('/verify/DG-00008'), expect.any(Object)
  ));

  fireEvent.click(screen.getByRole('button', { name: /download certificate/i }));

  await waitFor(() => expect(toPng).toHaveBeenCalled());
  expect(document.querySelector('.certificate-card.cert-fake')).toBeInTheDocument();
  expect(document.querySelector('.cert-stub-caseid')).toHaveTextContent('DG-00008');
  expect(document.querySelector('.cert-confidence')).toHaveTextContent('97.5% confidence');
  expect(document.querySelector('.cert-meta-group')).toHaveTextContent('Model 2026-09-14');
  expect(document.querySelector('.cert-qr-plate canvas')).toBeInTheDocument();
});

test('a quality-gated scan renders as UNCERTAIN with no confidence or breakdown shown', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 4, media_type: 'image', detection_type: 'ai_generated', verdict: 'UNCERTAIN', confidence: null,
      class_scores: null, heatmap_path: null, explanation: "This file was flagged UNCERTAIN because it's too blurry to analyze reliably.",
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  const badge = await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  expect(badge).toHaveClass('uncertain');
  expect(screen.queryByText(/Confidence/i)).not.toBeInTheDocument();
  expect(screen.queryByAltText('Detection heatmap')).not.toBeInTheDocument();
});

test('an UNCERTAIN scan shows a "which is it, really?" prompt, and picking an option updates the result', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 13, media_type: 'image', detection_type: 'ai_generated', verdict: 'UNCERTAIN', confidence: null,
      class_scores: null, heatmap_path: null, explanation: 'Inconclusive.',
      review_status: 'needs_confirmation',
    },
  });
  confirmVerdict.mockResolvedValueOnce({
    data: {
      id: 13, media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL', confidence: null,
      class_scores: null, heatmap_path: null, explanation: 'Inconclusive.',
      review_status: 'confirmed', original_verdict: 'UNCERTAIN',
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });

  expect(screen.getByText(/which is it, really/i)).toBeInTheDocument();
  fireEvent.click(screen.getByRole('button', { name: 'REAL' }));

  await waitFor(() => expect(confirmVerdict).toHaveBeenCalledWith(13, 'REAL'));
  expect(await screen.findByText('REAL', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText(/originally flagged this uncertain/i)).toBeInTheDocument();
});

test('an image scan with EXIF data renders the real file metadata', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 10, media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL', confidence: 88.0,
      class_scores: { fake: 12.0, real: 88.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      file_metadata: {
        camera_make: 'Apple', camera_model: 'iPhone 13 Pro', datetime_original: '2023:05:14 10:22:31',
        gps_latitude: 31.520094, gps_longitude: 74.365772,
      },
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(screen.getByText('Apple')).toBeInTheDocument();
  expect(screen.getByRole('link', { name: /view on map/i })).toHaveAttribute(
    'href', 'https://www.google.com/maps?q=31.520094,74.365772'
  );
});

test('an image with a present but untrusted C2PA manifest shows it honestly, not as verified', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 17, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 88.0,
      class_scores: { fake: 88.0, real: 12.0 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      provenance: {
        present: true, validated: false, validation_state: 'Invalid',
        claim_generator: 'SomeAITool/2.0', signer: 'Some Signer',
        digital_source_type: 'http://cv.iptc.org/newscodes/digitalsourcetype/trainedAlgorithmicMedia',
      },
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FAKE', { selector: '.verdict-badge' });
  const status = screen.getByText(/present, not verified \(invalid\)/i);
  expect(status).toHaveClass('untrusted');
  expect(status).not.toHaveClass('trusted');
});

test('a failed scan shows the real backend error, not a generic message', async () => {
  analyzeImage.mockRejectedValueOnce({
    response: { data: { detail: "This doesn't look like a valid image file. Please upload a JPG or PNG image." } },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  expect(await screen.findByText(/doesn't look like a valid image file/i)).toBeInTheDocument();
});

test('a successful scan displays the real SHA-256 evidence hash', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 9, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
      file_hash: 'a'.repeat(64),
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('FAKE', { selector: '.verdict-badge' });
  expect(screen.getByText('a'.repeat(64))).toBeInTheDocument();
});

test('a duplicate file shows an interrupt prompt instead of analyzing immediately', async () => {
  checkDuplicate.mockResolvedValueOnce({
    data: { is_duplicate: true, existing_verdict: 'FAKE', existing_uploaded_at: '2026-09-01T12:00:00' },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  expect(await screen.findByText(/already analyzed this exact file/i)).toBeInTheDocument();
  expect(screen.getByText(/verdict was FAKE/i)).toBeInTheDocument();
  expect(analyzeImage).not.toHaveBeenCalled();
});

test('Cancel on a duplicate prompt backs out without analyzing', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: true, existing_verdict: 'REAL' } });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText(/already analyzed this exact file/i);

  fireEvent.click(screen.getByRole('button', { name: 'Cancel' }));

  await waitFor(() => expect(screen.queryByText(/already analyzed this exact file/i)).not.toBeInTheDocument());
  expect(analyzeImage).not.toHaveBeenCalled();
});

test('Analyze Anyway on a duplicate prompt proceeds with the real analysis', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: true, existing_verdict: 'REAL' } });
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 21, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText(/already analyzed this exact file/i);

  fireEvent.click(screen.getByRole('button', { name: 'Analyze Anyway' }));

  expect(await screen.findByText('FAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(analyzeImage).toHaveBeenCalledTimes(1);
  await waitFor(() => expect(screen.queryByText(/already analyzed this exact file/i)).not.toBeInTheDocument());
});

test('selecting a new file clears a pending duplicate prompt from a previous selection', async () => {
  checkDuplicate.mockResolvedValueOnce({ data: { is_duplicate: true, existing_verdict: 'REAL' } });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText(/already analyzed this exact file/i);

  fireEvent.change(input, { target: { files: [makeFile('other.jpg', 'image/jpeg')] } });

  await waitFor(() => expect(screen.queryByText(/already analyzed this exact file/i)).not.toBeInTheDocument());
});

test('a result can be fact-checked, and the verdict renders inline', async () => {
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 1, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: 'Test explanation.',
    },
  });
  factCheck.mockResolvedValueOnce({
    data: { verdict: 'SUPPORTED', explanation: 'Confirmed by multiple sources.', sources: [] },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  const claimBox = screen.getByPlaceholderText(/claim about this/i);
  fireEvent.change(claimBox, { target: { value: 'this is AI-generated' } });
  fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

  expect(await screen.findByText('SUPPORTED')).toBeInTheDocument();
  expect(factCheck).toHaveBeenCalledWith('this is AI-generated', 1, undefined);
});

test('the fact-check section renders even when the result has no explanation', async () => {
  // explanation deliberately omitted — the fact-check section must be a
  // sibling of the report-detail block, not nested inside it, so it still
  // shows up when there's no explanation text to render a report-detail for.
  analyzeImage.mockResolvedValueOnce({
    data: {
      id: 1, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 97.5,
      class_scores: { fake: 97.5, real: 2.5 }, heatmap_path: 'uploads/heatmap_test.jpg', explanation: null,
    },
  });

  renderImageCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('photo.jpg', 'image/jpeg')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  expect(screen.getByPlaceholderText(/claim about this/i)).toBeInTheDocument();
});
