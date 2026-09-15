import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import { MemoryRouter } from 'react-router-dom';
import Review from './Review';
import { getReviewQueue, submitReviewDecision } from '../api';

jest.mock('../api', () => ({
  getReviewQueue: jest.fn(),
  submitReviewDecision: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

function renderReview() {
  return render(
    <MemoryRouter>
      <Review onLogout={jest.fn()} />
    </MemoryRouter>
  );
}

const PENDING_ITEM = {
  id: 30,
  media_type: 'image',
  detection_type: 'ai_generated',
  verdict: 'UNCERTAIN',
  confidence: 55.0,
  explanation: 'The model was not confident either way.',
  heatmap_path: 'uploads/heatmap_test.jpg',
  uploader_email: 'someuser@example.com',
  review_status: 'needs_review',
};

beforeEach(() => {
  getReviewQueue.mockReset();
  submitReviewDecision.mockReset();
});

test('renders real pending items from the queue', async () => {
  getReviewQueue.mockResolvedValueOnce({ data: [PENDING_ITEM] });
  renderReview();

  expect(await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' })).toBeInTheDocument();
  expect(screen.getByText(/someuser@example.com/)).toBeInTheDocument();
  expect(screen.getByText(/not confident either way/)).toBeInTheDocument();
});

test('shows an empty state when nothing is pending', async () => {
  getReviewQueue.mockResolvedValueOnce({ data: [] });
  renderReview();

  expect(await screen.findByText(/nothing waiting on a human/i)).toBeInTheDocument();
});

test('shows the real backend error when a non-admin loads the page', async () => {
  getReviewQueue.mockRejectedValueOnce({ response: { data: { detail: 'Admin access required' } } });
  renderReview();

  expect(await screen.findByText('Admin access required')).toBeInTheDocument();
});

test('approving an item submits the decision and removes it from the list', async () => {
  getReviewQueue.mockResolvedValueOnce({ data: [PENDING_ITEM] });
  submitReviewDecision.mockResolvedValueOnce({ data: { id: 30, review_status: 'approved' } });
  renderReview();

  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  fireEvent.click(screen.getByRole('button', { name: /^approve$/i }));

  await waitFor(() => expect(submitReviewDecision).toHaveBeenCalledWith(30, 'approved', undefined));
  await waitFor(() => expect(screen.queryByText('UNCERTAIN', { selector: '.verdict-badge' })).not.toBeInTheDocument());
});

test('rejecting an item with a note passes the note through', async () => {
  getReviewQueue.mockResolvedValueOnce({ data: [PENDING_ITEM] });
  submitReviewDecision.mockResolvedValueOnce({ data: { id: 30, review_status: 'rejected' } });
  renderReview();

  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  fireEvent.change(screen.getByPlaceholderText(/optional note/i), { target: { value: 'Clearly a real photo.' } });
  fireEvent.click(screen.getByRole('button', { name: /^reject$/i }));

  await waitFor(() =>
    expect(submitReviewDecision).toHaveBeenCalledWith(30, 'rejected', 'Clearly a real photo.')
  );
});

test('a failed decision shows the real backend error and keeps the item in the queue', async () => {
  getReviewQueue.mockResolvedValueOnce({ data: [PENDING_ITEM] });
  submitReviewDecision.mockRejectedValueOnce({ response: { data: { detail: 'Upload not found' } } });
  renderReview();

  await screen.findByText('UNCERTAIN', { selector: '.verdict-badge' });
  fireEvent.click(screen.getByRole('button', { name: /^approve$/i }));

  expect(await screen.findByText('Upload not found')).toBeInTheDocument();
  expect(screen.getByText('UNCERTAIN', { selector: '.verdict-badge' })).toBeInTheDocument();
});
