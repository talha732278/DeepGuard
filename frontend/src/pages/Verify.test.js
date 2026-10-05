import { screen, waitFor } from '@testing-library/react';
import { MemoryRouter, Routes, Route } from 'react-router-dom';
import { render } from '@testing-library/react';
import Verify from './Verify';
import { verifyReport } from '../api';

jest.mock('../api', () => ({
  verifyReport: jest.fn(),
}));

beforeEach(() => {
  verifyReport.mockReset();
  localStorage.clear();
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
  expect(screen.getByText(/confirmed by the uploader/i)).toBeInTheDocument();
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
