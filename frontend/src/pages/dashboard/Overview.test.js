import { screen, fireEvent } from '@testing-library/react';
import Overview from './Overview';
import { getMyUploads, getMyStats } from '../../api';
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
  getMyUploads.mockResolvedValue({ data: [] });
});

test('is not rendered until real stats have loaded', async () => {
  let resolveStats;
  getMyStats.mockReturnValue(new Promise((resolve) => { resolveStats = resolve; }));

  renderWithProviders(<Overview />);
  expect(screen.queryByText('Your Dashboard')).not.toBeInTheDocument();

  resolveStats({ data: emptyStats });
  expect(await screen.findByText('Your Dashboard')).toBeInTheDocument();
});

test('shows the real error message instead of a blank page when stats fails to load', async () => {
  getMyStats.mockRejectedValue({ response: { data: { detail: 'Could not validate credentials' } } });

  renderWithProviders(<Overview />);
  expect(await screen.findByText('Your Dashboard')).toBeInTheDocument();
  expect(screen.getByText('Could not validate credentials')).toBeInTheDocument();
});

test('shows real totals, verdict breakdown, and trust signals from the API', async () => {
  getMyStats.mockResolvedValue({
    data: {
      ...emptyStats,
      total_scans: 5, images_checked: 3, videos_checked: 2,
      video_checks_by_type: { deepfake: 1, ai_generated: 1 },
      verdict_breakdown: {
        image: { REAL: 2, FAKE: 1 },
        deepfake_faceswap: { FACESWAP: 1 },
        ai_generated_video: { REAL: 1 },
      },
      uploads_with_exif: 2, uploads_with_c2pa: 1, self_confirmed_count: 1,
      average_confidence: 87.5, most_common_format: 'jpg',
      duplicate_files: [{ file_hash: 'abc', count: 2 }],
    },
  });

  renderWithProviders(<Overview />);
  expect(await screen.findByText('Your Dashboard')).toBeInTheDocument();
  expect(screen.getByText('user@example.com')).toBeInTheDocument();
  expect(screen.getByText('@testuser')).toBeInTheDocument();
  expect(screen.getByText('5')).toBeInTheDocument();
  expect(screen.getByText('87.5%')).toBeInTheDocument();
  expect(screen.getByText('REAL 2')).toBeInTheDocument();
  expect(screen.getByText('FACESWAP 1')).toBeInTheDocument();
  expect(screen.getByText('2 with EXIF metadata')).toBeInTheDocument();
  expect(screen.getByText("You've uploaded 1 file more than once.")).toBeInTheDocument();
});

test('shows the activity bar chart with real per-day counts, and the Calendar view button opens the calendar', async () => {
  getMyStats.mockResolvedValue({
    data: {
      ...emptyStats,
      scans_over_time: [
        { date: '2026-09-10', count: 2 },
        { date: '2026-09-11', count: 5 },
      ],
    },
  });

  renderWithProviders(<Overview />);
  expect(await screen.findByText('Recent activity (last 14 days)')).toBeInTheDocument();
  expect(document.querySelectorAll('.profile-activity-bar')).toHaveLength(2);

  fireEvent.click(screen.getByRole('button', { name: /calendar view/i }));
  expect(await screen.findByText('Activity Calendar')).toBeInTheDocument();
});

test('omits the breakdown/duplicate sections for a brand-new user with no scans', async () => {
  getMyStats.mockResolvedValue({ data: emptyStats });

  renderWithProviders(<Overview />);
  expect(await screen.findByText('Your Dashboard')).toBeInTheDocument();
  expect(screen.queryByText(/Most common format:/)).not.toBeInTheDocument();
  expect(screen.queryByText(/uploaded.*more than once/)).not.toBeInTheDocument();
  expect(screen.getAllByText('0').length).toBeGreaterThan(0);
  expect(screen.getByText('—')).toBeInTheDocument();
});

test('shows the daily fact-check usage counter', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, fact_checks_today: 3, fact_checks_daily_limit: 10 } });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('3/10')).toBeInTheDocument();
  expect(screen.getByText(/fact-checks today/i)).toBeInTheDocument();
});

test('shows the Fact Checks row only when at least one exists', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, fact_checks_total: 0 } });
  renderWithProviders(<Overview />);
  await screen.findByText(/fact-checks today/i);  // wait for stats to finish loading
  expect(screen.queryByText('Fact Checks')).not.toBeInTheDocument();
});

test('renders fact-check verdict badges when checks exist', async () => {
  getMyStats.mockResolvedValue({
    data: {
      ...emptyStats, total_scans: 1, fact_checks_total: 2,
      verdict_breakdown: { ...emptyStats.verdict_breakdown, fact_check: { SUPPORTED: 1, UNCLEAR: 1 } },
    },
  });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('Fact Checks')).toBeInTheDocument();
  expect(screen.getByText('SUPPORTED 1')).toBeInTheDocument();
  expect(screen.getByText('UNCLEAR 1')).toBeInTheDocument();
});

test('shows the daily Street View verification usage counter', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, verifications_today: 2, verifications_daily_limit: 10 } });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('2/10')).toBeInTheDocument();
  expect(screen.getByText(/street view verifications today/i)).toBeInTheDocument();
});

test('shows the Geolocations row only when at least one exists', async () => {
  getMyStats.mockResolvedValue({ data: { ...emptyStats, geolocations_total: 0 } });
  renderWithProviders(<Overview />);
  await screen.findByText(/street view verifications today/i);
  expect(screen.queryByText('Geolocations')).not.toBeInTheDocument();
});

test('renders geolocation consistent/mismatch badges when checks exist', async () => {
  getMyStats.mockResolvedValue({
    data: { ...emptyStats, geolocations_total: 5, geolocation_mismatches: 2 },
  });
  renderWithProviders(<Overview />);
  expect(await screen.findByText('Geolocations')).toBeInTheDocument();
  expect(screen.getByText('3 consistent')).toBeInTheDocument();
  expect(screen.getByText('2 mismatches')).toBeInTheDocument();
});
