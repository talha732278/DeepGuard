import { screen, waitFor, fireEvent } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { render } from '@testing-library/react';
import { toPng } from 'html-to-image';
import { toCanvas } from 'qrcode';
import Verify from './Verify';
import { verifyReport } from '../api';

jest.mock('../api', () => ({
  verifyReport: jest.fn(),
}));

jest.mock('html-to-image', () => ({
  toPng: jest.fn().mockResolvedValue('data:image/png;base64,mock'),
}));

jest.mock('qrcode', () => ({
  toCanvas: jest.fn().mockResolvedValue(undefined),
}));

beforeEach(() => {
  verifyReport.mockReset();
  localStorage.clear();
  // resetMocks (CRA's jest default) wipes mockResolvedValue between every
  // test -- these two are called from a useEffect via .then()/.catch() (not
  // awaited), so an undefined return after reset throws synchronously.
  toPng.mockResolvedValue('data:image/png;base64,mock');
  toCanvas.mockResolvedValue(undefined);
  window.HTMLAnchorElement.prototype.click = jest.fn();
});

function renderVerify(caseId = 'DG-00042') {
  return render(
    <MemoryRouter initialEntries={[`/verify/${caseId}`]}>
      <Routes>
        <Route path="/verify/:caseId" element={<Verify />} />
      </Routes>
    </MemoryRouter>
  );
}

test('fetches by the case ID from the URL and renders the real verdict and metadata', async () => {
  verifyReport.mockResolvedValueOnce({
    data: {
      case_id: 'DG-00042', media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE',
      confidence: 91.2, uploaded_at: '2026-10-01T12:00:00', file_hash: 'a'.repeat(64),
      review_status: 'auto_approved', model_version: '2026-09-14',
    },
  });

  renderVerify('DG-00042');

  expect(await screen.findByText('FAKE', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(verifyReport).toHaveBeenCalledWith('DG-00042');
  expect(screen.getByText(/Case DG-00042/)).toBeInTheDocument();
  expect(screen.getByText(/Confidence 91.2%/)).toBeInTheDocument();
  expect(screen.getByText('a'.repeat(64))).toBeInTheDocument();
  expect(screen.getByText('2026-09-14')).toBeInTheDocument();
  expect(screen.getByText(/not independent proof/i)).toBeInTheDocument();
});

test('clicking Download Certificate renders a full certificate (QR, confidence, model version) and triggers a PNG download', async () => {
  verifyReport.mockResolvedValueOnce({
    data: {
      case_id: 'DG-00042', media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE',
      confidence: 91.2, uploaded_at: '2026-10-01T12:00:00', file_hash: 'a'.repeat(64),
      review_status: 'auto_approved', model_version: '2026-09-14',
    },
  });

  renderVerify('DG-00042');
  await screen.findByText('FAKE', { selector: '.verdict-badge' });

  await waitFor(() => expect(toCanvas).toHaveBeenCalledWith(
    expect.anything(), expect.stringContaining('/verify/DG-00042'), expect.any(Object)
  ));

  fireEvent.click(screen.getByRole('button', { name: /download certificate/i }));

  await waitFor(() => expect(toPng).toHaveBeenCalled());
  expect(document.querySelector('.certificate-card.cert-fake')).toBeInTheDocument();
  expect(document.querySelector('.cert-stub-caseid')).toHaveTextContent('DG-00042');
  expect(document.querySelector('.cert-confidence')).toHaveTextContent('91.2% confidence');
  expect(document.querySelector('.cert-meta-group')).toHaveTextContent('Model 2026-09-14');
  expect(document.querySelector('.cert-qr-plate canvas')).toBeInTheDocument();
  expect(document.querySelector('.cert-confirmed-note')).not.toBeInTheDocument();
});

test('a confirmed verdict shows the confirmation note', async () => {
  verifyReport.mockResolvedValueOnce({
    data: {
      case_id: 'DG-00043', media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL',
      confidence: 54.0, uploaded_at: '2026-10-01T12:00:00', file_hash: null,
      review_status: 'confirmed', model_version: null,
    },
  });

  renderVerify('DG-00043');

  await screen.findByText('REAL', { selector: '.verdict-badge' });
  expect(document.querySelector('.verify-meta')).toHaveTextContent(/confirmed by the uploader/i);
  // The certificate (always mounted, off-screen) gets its own matching note.
  expect(document.querySelector('.cert-confirmed-note')).toHaveTextContent(/confirmed by the uploader/i);
});

test('an unknown case ID shows a clear not-found state, not a crash', async () => {
  verifyReport.mockRejectedValueOnce({ response: { status: 404 } });

  renderVerify('DG-99999');

  expect(await screen.findByText(/no report found for this case id/i)).toBeInTheDocument();
});

test('a server error shows a generic retry message, distinct from not-found', async () => {
  verifyReport.mockRejectedValueOnce({ response: { status: 500 } });

  renderVerify('DG-00042');

  expect(await screen.findByText(/could not reach the verification server/i)).toBeInTheDocument();
  expect(screen.queryByText(/no report found/i)).not.toBeInTheDocument();
});

test('links back to the public home page when logged out', async () => {
  verifyReport.mockResolvedValueOnce({ data: { case_id: 'DG-00042', media_type: 'image', verdict: 'REAL', confidence: 90, uploaded_at: '2026-10-01T12:00:00' } });
  renderVerify();
  await waitFor(() => expect(verifyReport).toHaveBeenCalled());
  const back = screen.getByText(/back home/i).closest('a');
  expect(back).toHaveAttribute('href', '/');
});

test('links back to the dashboard instead when logged in', async () => {
  localStorage.setItem('token', 'fake-token');
  verifyReport.mockResolvedValueOnce({ data: { case_id: 'DG-00042', media_type: 'image', verdict: 'REAL', confidence: 90, uploaded_at: '2026-10-01T12:00:00' } });
  renderVerify();
  await waitFor(() => expect(verifyReport).toHaveBeenCalled());
  const back = screen.getByText(/back to dashboard/i).closest('a');
  expect(back).toHaveAttribute('href', '/dashboard');
});
