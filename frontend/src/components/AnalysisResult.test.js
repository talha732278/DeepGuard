import { screen, waitFor } from '@testing-library/react';
import AnalysisResult from './AnalysisResult';
import { toCanvas } from 'qrcode';
import { getMyUploads, getMyStats, getMyCredits, createCheckout } from '../api';
import { renderWithProviders, emptyStats } from '../test-utils/renderWithProviders';

jest.mock('../api', () => ({
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  createCheckout: jest.fn(),
  factCheck: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));
jest.mock('../utils/navigation', () => ({ redirectTo: jest.fn() }));
// The certificate's QR/PNG libraries are irrelevant to what is tested here.
jest.mock('html-to-image', () => ({ toPng: jest.fn() }));
jest.mock('qrcode', () => ({ toCanvas: jest.fn() }));

const FREE = { free: 3, plan: 'free', topup: 0, total: 3, costs: {}, features: [] };
const PAID = { ...FREE, features: ['details', 'report', 'certificate', 'geolocation', 'fact_check'] };

const basicImageResult = {
  id: 5, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 93.4,
  class_scores: { fake: 93.4, real: 6.6 }, explanation: 'The image shows signs of synthetic generation.',
  heatmap_path: null, timeline: null, file_metadata: null, provenance: null, file_hash: null,
  analysis_meta: { model_version: 'resnet18-v3' }, uploaded_at: '2026-10-31T10:00:00',
  review_status: 'auto_approved',
  locked_sections: ['visual_evidence', 'metadata', 'provenance', 'fingerprint'],
};

const fullImageResult = {
  ...basicImageResult,
  heatmap_path: '/files/heatmap_a.jpg?exp=9999999999&sig=abc',
  file_hash: 'f'.repeat(64),
  file_metadata: { camera_make: 'Apple' },
  provenance: { claim_generator: 'DALL-E', validated: false, validation_state: 'Invalid' },
  analysis_meta: { model_version: 'resnet18-v3', duration_seconds: 1.5 },
  locked_sections: [],
};

beforeEach(() => {
  [getMyUploads, getMyStats, getMyCredits, createCheckout].forEach((f) => f.mockReset());
  // CRA resets mock return values before every test, so re-arm the QR mock.
  toCanvas.mockResolvedValue(undefined);
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

const renderResult = (result) =>
  renderWithProviders(<AnalysisResult result={result} onResultChange={jest.fn()} onError={jest.fn()} />);

describe('free account (locked result)', () => {
  beforeEach(() => getMyCredits.mockResolvedValue({ data: FREE }));

  test('still shows the verdict, confidence and short explanation', async () => {
    renderResult(basicImageResult);
    await screen.findByRole('button', { name: /PDF Report — upgrade to Starter/ });  // account info has loaded
    expect(screen.getByText('FAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
    expect(screen.getByText(/Confidence 93.4%/)).toBeInTheDocument();
    expect(screen.getByText('The image shows signs of synthetic generation.')).toBeInTheDocument();
  });

  test('shows a wall for each withheld part, each with an upgrade button', async () => {
    renderResult(basicImageResult);
    expect(screen.getByRole('group', { name: 'Heatmap & frame-by-frame view (locked)' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'File metadata & analysis info (locked)' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'Content provenance (C2PA) (locked)' })).toBeInTheDocument();
    expect(screen.getByRole('group', { name: 'File fingerprint (SHA-256) (locked)' })).toBeInTheDocument();
    expect(screen.getAllByRole('button', { name: 'Upgrade to Starter' }).length).toBeGreaterThanOrEqual(4);
  });

  test('does not claim the file has no metadata or no C2PA data (it is just withheld)', async () => {
    renderResult(basicImageResult);
    expect(screen.queryByText(/No embedded metadata found/)).not.toBeInTheDocument();
    expect(screen.queryByText(/No Content Credentials/)).not.toBeInTheDocument();
  });

  test('shows no real evidence anywhere on the page', async () => {
    renderResult(basicImageResult);
    expect(screen.queryByAltText('Detection heatmap')).not.toBeInTheDocument();
    expect(screen.queryByText('f'.repeat(64))).not.toBeInTheDocument();
  });

  test('replaces the PDF and certificate buttons with upgrade buttons', async () => {
    renderResult(basicImageResult);
    await waitFor(() => expect(getMyCredits).toHaveBeenCalled());
    expect(await screen.findByRole('button', { name: /PDF Report — upgrade to Starter/ })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /Certificate — upgrade to Starter/ })).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: 'Download Report (PDF)' })).not.toBeInTheDocument();
  });

  test('walls off the embedded fact-check form', async () => {
    renderResult(basicImageResult);
    expect(await screen.findByRole('group', { name: 'Fact-check a claim about this upload (locked)' })).toBeInTheDocument();
  });

  test('an audio result only walls off what an audio check actually has', async () => {
    renderResult({
      ...basicImageResult, media_type: 'audio', detection_type: null, verdict: 'SPOOF',
      locked_sections: ['metadata', 'fingerprint'],
    });
    expect(screen.getByRole('group', { name: 'File metadata & analysis info (locked)' })).toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Heatmap & frame-by-frame view (locked)' })).not.toBeInTheDocument();
    expect(screen.queryByRole('group', { name: 'Content provenance (C2PA) (locked)' })).not.toBeInTheDocument();
  });

  test('people in a video keep their verdicts but lose the thumbnails', async () => {
    renderResult({
      ...basicImageResult, media_type: 'video', verdict: 'FACESWAP',
      analysis_meta: {
        model_version: 'v', people: [
          { person: 1, verdict: 'REAL', confidence: 90, frames_seen: 10, frames_sampled: 10 },
          { person: 2, verdict: 'FACESWAP', confidence: 80, frames_seen: 9, frames_sampled: 10 },
        ],
      },
    });
    expect(screen.getByText('Person 1')).toBeInTheDocument();
    expect(screen.getByText('FACESWAP', { selector: '.people-list .verdict-badge' })).toBeInTheDocument();
    expect(screen.queryByAltText('Person 1')).not.toBeInTheDocument();
  });
});

describe('paid account (full result)', () => {
  beforeEach(() => getMyCredits.mockResolvedValue({ data: PAID }));

  test('shows the real evidence and no walls', async () => {
    renderResult(fullImageResult);
    expect(screen.getByAltText('Detection heatmap')).toHaveAttribute('src', expect.stringContaining('/files/heatmap_a.jpg?exp='));
    expect(screen.getByText('f'.repeat(64))).toBeInTheDocument();
    expect(screen.getByText('Apple')).toBeInTheDocument();
    expect(screen.getByText('DALL-E')).toBeInTheDocument();
    expect(screen.queryByText(/\(locked\)/)).not.toBeInTheDocument();
  });

  test('offers the real PDF and certificate buttons', async () => {
    renderResult(fullImageResult);
    expect(await screen.findByRole('button', { name: 'Download Report (PDF)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Download Certificate' })).toBeInTheDocument();
  });
});
