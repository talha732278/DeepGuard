import { screen, fireEvent, waitFor } from '@testing-library/react';
import ActivityCalendar from './ActivityCalendar';
import { getMyUploads, getMyStats } from '../api';
import { renderWithProviders, emptyStats } from '../test-utils/renderWithProviders';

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

beforeEach(() => {
  getMyUploads.mockReset();
  getMyStats.mockReset();
  getMyStats.mockResolvedValue({ data: emptyStats });
});

function isoAt(date, hour, minute) {
  const d = new Date(date);
  d.setHours(hour, minute, 0, 0);
  return d.toISOString();
}

test("defaults to today, selected, and lists today's real checks grouped by date", async () => {
  const today = new Date();
  getMyUploads.mockResolvedValue({
    data: [
      {
        id: 1, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE',
        confidence: 90, uploaded_at: isoAt(today, 9, 30), review_status: 'auto_approved',
      },
      {
        id: 2, media_type: 'video', detection_type: 'deepfake', verdict: 'REAL',
        confidence: 80, uploaded_at: isoAt(today, 14, 5), review_status: 'auto_approved',
      },
    ],
  });

  const onClose = jest.fn();
  renderWithProviders(<ActivityCalendar onClose={onClose} />);

  expect(await screen.findByText('AI-Generated Image Check')).toBeInTheDocument();
  expect(screen.getByText('Deepfake / Face-Swap Check')).toBeInTheDocument();
  expect(screen.getByText('FAKE')).toBeInTheDocument();
  expect(screen.getByText('REAL')).toBeInTheDocument();
});

test('shows "No checks on this day" for a day with no uploads', async () => {
  getMyUploads.mockResolvedValue({ data: [] });
  renderWithProviders(<ActivityCalendar onClose={jest.fn()} />);
  expect(await screen.findByText('No checks on this day.')).toBeInTheDocument();
});

test('clicking a different day in the grid shows that day instead', async () => {
  const today = new Date();
  const firstOfMonth = new Date(today.getFullYear(), today.getMonth(), 1);
  getMyUploads.mockResolvedValue({
    data: [
      {
        id: 3, media_type: 'image', detection_type: 'ai_generated', verdict: 'REAL',
        confidence: 70, uploaded_at: isoAt(firstOfMonth, 8, 0), review_status: 'auto_approved',
      },
    ],
  });

  renderWithProviders(<ActivityCalendar onClose={jest.fn()} />);
  await screen.findByText('No checks on this day.');

  const dayButtons = document.querySelectorAll('.activity-calendar-day:not(.empty)');
  fireEvent.click(dayButtons[0]); // the 1st of the current month

  expect(await screen.findByText('AI-Generated Image Check')).toBeInTheDocument();
});

test('dates outside [account creation, today] are shown but not clickable', async () => {
  getMyUploads.mockResolvedValue({ data: [] });
  const today = new Date();
  const todayMidnight = new Date(today.getFullYear(), today.getMonth(), today.getDate());
  // Account created exactly today -- every other day in the displayed
  // (current) month, before or after, must be out of range.
  getMyStats.mockResolvedValue({ data: { ...emptyStats, member_since: todayMidnight.toISOString() } });

  renderWithProviders(<ActivityCalendar onClose={jest.fn()} />);

  const daysInMonth = new Date(today.getFullYear(), today.getMonth() + 1, 0).getDate();
  await waitFor(() => {
    const clickableDays = document.querySelectorAll('.activity-calendar-day:not(.empty):not(.out-of-range)');
    expect(clickableDays).toHaveLength(1); // only today
    expect(clickableDays[0].tagName).toBe('BUTTON');
  });

  const outOfRangeDays = document.querySelectorAll('.activity-calendar-day.out-of-range');
  expect(outOfRangeDays).toHaveLength(daysInMonth - 1);
  // Out-of-range cells render as inert markup, not interactive buttons.
  outOfRangeDays.forEach((el) => expect(el.tagName).not.toBe('BUTTON'));
});

test('the close button calls onClose', async () => {
  getMyUploads.mockResolvedValue({ data: [] });
  const onClose = jest.fn();
  renderWithProviders(<ActivityCalendar onClose={onClose} />);
  await screen.findByText('Activity Calendar');
  fireEvent.click(screen.getByRole('button', { name: /close/i }));
  expect(onClose).toHaveBeenCalled();
});
