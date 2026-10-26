import { screen, fireEvent, waitFor } from '@testing-library/react';
import FactCheck from './FactCheck';
import { factCheck, getRecentFactChecks, getMyUploads, getMyStats } from '../../api';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  factCheck: jest.fn(),
  getRecentFactChecks: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderPage() {
  return renderWithProviders(<FactCheck />);
}

beforeEach(() => {
  factCheck.mockReset();
  getRecentFactChecks.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  getRecentFactChecks.mockResolvedValue({ data: [] });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

describe('FactCheck standalone page', () => {
  it('submits a typed claim with no media and renders the result', async () => {
    factCheck.mockResolvedValueOnce({
      data: { verdict: 'CONTRADICTED', explanation: 'Debunked.', sources: [] },
    });
    renderPage();

    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'the moon is made of cheese' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    await waitFor(() => expect(screen.getByText('CONTRADICTED')).toBeInTheDocument());
    expect(factCheck).toHaveBeenCalledWith('the moon is made of cheese', undefined, undefined);
  });

  it('includes an uploaded file in the request when one is attached', async () => {
    factCheck.mockResolvedValueOnce({ data: { verdict: 'UNCLEAR', explanation: 'e', sources: [] } });
    renderPage();

    const file = new File(['fake-bytes'], 'photo.jpg', { type: 'image/jpeg' });
    fireEvent.change(screen.getByLabelText(/attach an image or video/i), { target: { files: [file] } });
    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'claim about the photo' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    await waitFor(() => expect(factCheck).toHaveBeenCalledWith('claim about the photo', undefined, file));
  });

  it('loads and renders recent standalone checks on mount', async () => {
    getRecentFactChecks.mockResolvedValue({
      data: [{ id: 5, claim: 'an earlier claim', verdict: 'SUPPORTED', explanation: 'e', sources: [] }],
    });
    renderPage();
    expect(await screen.findByText('an earlier claim')).toBeInTheDocument();
  });

  it('prepends a new check to the recent list after submitting', async () => {
    factCheck.mockResolvedValueOnce({
      data: { id: 9, claim: 'brand new claim', verdict: 'SUPPORTED', explanation: 'e', sources: [] },
    });
    renderPage();

    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'brand new claim' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    expect(await screen.findByText('brand new claim', { selector: '.recent-fact-check-claim' })).toBeInTheDocument();
  });

  it('refreshes dashboard stats after a successful check, so the daily counter updates without a page reload', async () => {
    factCheck.mockResolvedValueOnce({ data: { verdict: 'SUPPORTED', explanation: 'e', sources: [] } });
    renderPage();
    await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(1)); // the initial dashboard-mount fetch

    fireEvent.change(screen.getByPlaceholderText(/enter a claim/i), { target: { value: 'a claim' } });
    fireEvent.click(screen.getByRole('button', { name: /check claim/i }));

    await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(2)); // re-fetched after the check completes
  });
});
