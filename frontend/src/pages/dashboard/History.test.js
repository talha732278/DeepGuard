import { screen, fireEvent, waitFor } from '@testing-library/react';
import History from './History';
import { getMyUploads, getMyStats, downloadReport, confirmVerdict } from '../../api';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  analyzeImage: jest.fn(),
  analyzeVideo: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  changePassword: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

beforeEach(() => {
  getMyUploads.mockReset();
  getMyStats.mockReset();
  downloadReport.mockReset();
  confirmVerdict.mockReset();
  getMyStats.mockResolvedValue({ data: emptyStats });
  window.URL.createObjectURL = jest.fn(() => 'blob:mock-url');
  window.URL.revokeObjectURL = jest.fn();
  window.HTMLAnchorElement.prototype.click = jest.fn();
});

test('shows an empty state with no uploads yet', async () => {
  getMyUploads.mockResolvedValue({ data: [] });
  renderWithProviders(<History />);
  expect(await screen.findByText(/no uploads yet/i)).toBeInTheDocument();
});

test('offers real inline confirm options for a pending analysis, and shows Confirmed for a resolved one', async () => {
  getMyUploads.mockResolvedValue({
    data: [
      { id: 20, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 98.0, uploaded_at: '2026-01-01T00:00:00', review_status: 'auto_approved' },
      { id: 21, media_type: 'video', detection_type: 'deepfake', verdict: 'UNCERTAIN', confidence: null, uploaded_at: '2026-01-02T00:00:00', review_status: 'needs_confirmation' },
      { id: 22, media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL', confidence: 52.0, uploaded_at: '2026-01-03T00:00:00', review_status: 'confirmed' },
    ],
  });

  renderWithProviders(<History />);
  expect(await screen.findByText('Auto-Approved')).toBeInTheDocument();
  expect(screen.getByText('Confirmed')).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'DEEPFAKE' })).toBeInTheDocument();
  expect(screen.getByRole('button', { name: 'FACESWAP' })).toBeInTheDocument();
  expect(screen.getByText('—')).toBeInTheDocument();
});

test('picking an inline option confirms the real verdict via the API', async () => {
  getMyUploads.mockResolvedValue({
    data: [{ id: 21, media_type: 'video', detection_type: 'deepfake', verdict: 'UNCERTAIN', confidence: null, uploaded_at: '2026-01-02T00:00:00', review_status: 'needs_confirmation' }],
  });
  confirmVerdict.mockResolvedValueOnce({ data: {} });

  renderWithProviders(<History />);
  const btn = await screen.findByRole('button', { name: 'DEEPFAKE' });
  fireEvent.click(btn);

  await waitFor(() => expect(confirmVerdict).toHaveBeenCalledWith(21, 'DEEPFAKE'));
});

test('clicking the download icon fetches the real PDF for that upload', async () => {
  getMyUploads.mockResolvedValue({
    data: [{ id: 5, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 90.0, uploaded_at: '2026-01-01T00:00:00', review_status: 'auto_approved' }],
  });
  downloadReport.mockResolvedValueOnce({ data: new Blob(['%PDF-fake'], { type: 'application/pdf' }) });

  renderWithProviders(<History />);
  const btn = await screen.findByRole('button', { name: /download pdf report/i });
  fireEvent.click(btn);

  await waitFor(() => expect(downloadReport).toHaveBeenCalledWith(5));
});
