import { screen, fireEvent, waitFor } from '@testing-library/react';
import GeoLocation from './GeoLocation';
import FactCheck from './FactCheck';
import History from './History';
import {
  geolocate, getRecentGeolocations, getRecentFactChecks, getMyUploads, getMyStats, getMyCredits,
} from '../../api';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  geolocate: jest.fn(),
  verifyGeolocation: jest.fn(),
  getRecentGeolocations: jest.fn(),
  factCheck: jest.fn(),
  getRecentFactChecks: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getMyCredits: jest.fn(),
  createCheckout: jest.fn(),
  downloadReport: jest.fn(),
  confirmVerdict: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));
jest.mock('../../utils/navigation', () => ({ redirectTo: jest.fn() }));
jest.mock('react-leaflet', () => ({
  MapContainer: ({ children }) => <div data-testid="map">{children}</div>,
  TileLayer: () => null,
  CircleMarker: ({ children }) => <div>{children}</div>,
  Popup: ({ children }) => <div>{children}</div>,
}));

const account = (features) => ({
  data: { free: 3, plan: features.length ? 'starter' : 'free', topup: 0, total: 3, costs: {}, features },
});
const FREE = account([]);
const STARTER = account(['details', 'report', 'certificate', 'geolocation', 'fact_check']);
const PRO = account(['details', 'report', 'certificate', 'geolocation', 'fact_check', 'street_view']);

beforeEach(() => {
  [geolocate, getRecentGeolocations, getRecentFactChecks, getMyUploads, getMyStats, getMyCredits]
    .forEach((f) => f.mockReset());
  getRecentGeolocations.mockResolvedValue({ data: [] });
  getRecentFactChecks.mockResolvedValue({ data: [] });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

describe('Geolocation page', () => {
  test('free account sees the page walled off with an upgrade button', async () => {
    getMyCredits.mockResolvedValue(FREE);
    renderWithProviders(<GeoLocation />);
    expect(await screen.findByRole('group', { name: 'Photo geolocation (locked)' })).toBeInTheDocument();
    expect(screen.getByRole('button', { name: 'Upgrade to Starter' })).toBeInTheDocument();
  });

  test('starter account uses the page normally', async () => {
    getMyCredits.mockResolvedValue(STARTER);
    renderWithProviders(<GeoLocation />);
    await waitFor(() => expect(getMyCredits).toHaveBeenCalled());
    expect(screen.queryByText(/\(locked\)/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /find location/i })).toBeInTheDocument();
  });

  const RESULT = {
    id: 1, exif: null,
    visual_candidates: [{ latitude: 1, longitude: 2, probability: 0.5, place_name: 'Somewhere' }],
    mismatch: false, mismatch_distance_km: null, verification_verdict: null,
    verification_matched_index: null, verification_explanation: null, verification_comparisons: null,
  };

  async function runCheck(credits) {
    getMyCredits.mockResolvedValue(credits);
    geolocate.mockResolvedValueOnce({ data: RESULT });
    renderWithProviders(<GeoLocation />);
    await waitFor(() => expect(getMyCredits).toHaveBeenCalled());
    const file = new File(['x'], 'photo.jpg', { type: 'image/jpeg' });
    fireEvent.change(screen.getByLabelText(/choose an image to locate/i), { target: { files: [file] } });
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));
    await screen.findAllByText(/Somewhere/);
  }

  test('Street View verification needs Pro: a starter account sees an upgrade link instead of the button', async () => {
    await runCheck(STARTER);
    expect(screen.queryByRole('button', { name: /verify with street view/i })).not.toBeInTheDocument();
    expect(screen.getByRole('link', { name: /available on pro/i })).toHaveAttribute('href', '/dashboard/plans');
  });

  test('a Pro account gets the real Street View button', async () => {
    await runCheck(PRO);
    expect(screen.getByRole('button', { name: /verify with street view/i })).toBeInTheDocument();
  });
});

describe('Fact Check page', () => {
  test('free account sees the page walled off', async () => {
    getMyCredits.mockResolvedValue(FREE);
    renderWithProviders(<FactCheck />);
    expect(await screen.findByRole('group', { name: 'Fact-check assistant (locked)' })).toBeInTheDocument();
  });

  test('starter account uses the page normally', async () => {
    getMyCredits.mockResolvedValue(STARTER);
    renderWithProviders(<FactCheck />);
    await waitFor(() => expect(getMyCredits).toHaveBeenCalled());
    expect(screen.queryByText(/\(locked\)/)).not.toBeInTheDocument();
    expect(screen.getByRole('button', { name: /check claim/i })).toBeInTheDocument();
  });
});

describe('History report button', () => {
  const ITEM = {
    id: 3, media_type: 'image', detection_type: 'ai_generated', verdict: 'FAKE', confidence: 90,
    uploaded_at: '2026-10-31T10:00:00', review_status: 'auto_approved', filename: 'a.jpg', locked_sections: [],
  };

  test('free account gets an upgrade link in place of the PDF download', async () => {
    getMyCredits.mockResolvedValue(FREE);
    getMyUploads.mockResolvedValue({ data: [ITEM] });
    renderWithProviders(<History />);
    const link = await screen.findByRole('link', { name: /upgrade to starter to download pdf reports/i });
    expect(link).toHaveAttribute('href', '/dashboard/plans');
    expect(screen.queryByRole('button', { name: 'Download PDF report' })).not.toBeInTheDocument();
  });

  test('starter account gets the real download button', async () => {
    getMyCredits.mockResolvedValue(STARTER);
    getMyUploads.mockResolvedValue({ data: [ITEM] });
    renderWithProviders(<History />);
    expect(await screen.findByRole('button', { name: 'Download PDF report' })).toBeInTheDocument();
  });
});
