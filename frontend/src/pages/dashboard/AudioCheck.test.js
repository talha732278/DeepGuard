import { screen, fireEvent, waitFor } from '@testing-library/react';
import { toCanvas } from 'qrcode';
import AudioCheck from './AudioCheck';
import { analyzeAudio, checkDuplicate, getMyUploads, getMyStats } from '../../api';
import { renderWithProviders, emptyStats, makeFile } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  analyzeAudio: jest.fn(),
  checkDuplicate: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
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
  analyzeAudio.mockReset();
  checkDuplicate.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  checkDuplicate.mockResolvedValue({ data: { is_duplicate: false } });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
  // resetMocks (CRA's jest default) wipes mockResolvedValue between tests.
  toCanvas.mockResolvedValue(undefined);
});

function renderAudioCheck() {
  return renderWithProviders(<AudioCheck />);
}

test('an UNCERTAIN audio verdict is shown as INCONCLUSIVE, not the raw word UNCERTAIN', async () => {
  analyzeAudio.mockResolvedValueOnce({
    data: {
      id: 1, media_type: 'audio', detection_type: null, verdict: 'UNCERTAIN', confidence: null,
      class_scores: null, heatmap_path: null,
      explanation: "This result is inconclusive because it's too close a call to resolve reliably. Try a clearer recording for a reliable verdict.",
    },
  });

  renderAudioCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('voice.wav', 'audio/wav')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('INCONCLUSIVE', { selector: '.verdict-badge' });
  expect(screen.queryByText('UNCERTAIN', { selector: '.verdict-badge' })).not.toBeInTheDocument();
});

test('a confident SPOOF verdict is shown as-is', async () => {
  analyzeAudio.mockResolvedValueOnce({
    data: {
      id: 2, media_type: 'audio', detection_type: null, verdict: 'SPOOF', confidence: 99.1,
      class_scores: { bonafide: 0.9, spoof: 99.1 }, heatmap_path: null,
      explanation: 'Synthetic voice characteristics found.',
    },
  });

  renderAudioCheck();
  const input = document.querySelector('input[type="file"]');
  fireEvent.change(input, { target: { files: [makeFile('voice.wav', 'audio/wav')] } });
  fireEvent.click(screen.getByRole('button', { name: /analyze/i }));

  await screen.findByText('SPOOF', { selector: '.verdict-badge' });
});
