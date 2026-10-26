import { screen, fireEvent, waitFor } from '@testing-library/react';
import GeoLocation from './GeoLocation';
import { geolocate, verifyGeolocation, getRecentGeolocations, getMyUploads, getMyStats } from '../../api';
import { renderWithProviders, emptyStats } from '../../test-utils/renderWithProviders';

jest.mock('../../api', () => ({
  geolocate: jest.fn(),
  verifyGeolocation: jest.fn(),
  getRecentGeolocations: jest.fn(),
  getMyUploads: jest.fn(),
  getMyStats: jest.fn(),
  getErrorMessage: (err, fallback) => err?.response?.data?.detail || fallback,
}));

// react-leaflet manipulates real DOM/canvas APIs leaflet assumes exist and
// jsdom doesn't (tile image loading, container size measurement) -- stubbed
// out here the same way other heavy visual libraries are in this codebase
// (e.g. qrcode's toCanvas in AudioCheck.test.js), so these tests verify the
// data passed to the map rather than leaflet's own rendering.
jest.mock('react-leaflet', () => ({
  MapContainer: ({ children }) => <div data-testid="map">{children}</div>,
  TileLayer: () => null,
  CircleMarker: ({ children, center }) => (
    <div data-testid="circle-marker" data-lat={center[0]} data-lng={center[1]}>{children}</div>
  ),
  Popup: ({ children }) => <div>{children}</div>,
}));

function renderPage() {
  return renderWithProviders(<GeoLocation />);
}

beforeEach(() => {
  geolocate.mockReset();
  verifyGeolocation.mockReset();
  getRecentGeolocations.mockReset();
  getMyUploads.mockReset();
  getMyStats.mockReset();
  getRecentGeolocations.mockResolvedValue({ data: [] });
  getMyUploads.mockResolvedValue({ data: [] });
  getMyStats.mockResolvedValue({ data: emptyStats });
});

function attachFile() {
  const file = new File(['fake-bytes'], 'photo.jpg', { type: 'image/jpeg' });
  fireEvent.change(screen.getByLabelText(/choose an image to locate/i), { target: { files: [file] } });
  return file;
}

const EXIF_WITH_CANDIDATE_RESULT = {
  id: 1,
  exif: { latitude: 31.52, longitude: 74.36, place_name: 'Lahore, Pakistan' },
  visual_candidates: [
    { latitude: 31.53, longitude: 74.37, probability: 0.4, place_name: 'Lahore, Pakistan' },
  ],
  mismatch: false,
  mismatch_distance_km: 1.2,
  verification_verdict: null,
  verification_matched_index: null,
  verification_explanation: null,
  verification_comparisons: null,
};

describe('GeoLocation standalone page', () => {
  it('disables the submit button until a file is attached', () => {
    renderPage();
    expect(screen.getByRole('button', { name: /find location/i })).toBeDisabled();
    attachFile();
    expect(screen.getByRole('button', { name: /find location/i })).not.toBeDisabled();
  });

  it('submits the attached file and shows the EXIF-confirmed banner plus candidates', async () => {
    geolocate.mockResolvedValueOnce({ data: EXIF_WITH_CANDIDATE_RESULT });
    renderPage();
    const file = attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));

    await waitFor(() => expect(geolocate).toHaveBeenCalledWith(file));
    expect(await screen.findByText(/confirms its location/i)).toBeInTheDocument();
    expect(screen.getByText('Lahore, Pakistan', { selector: '.geo-candidate-place' })).toBeInTheDocument();
    expect(screen.getByText('40% match')).toBeInTheDocument();
    expect(screen.getByRole('link', { name: /street view/i })).toHaveAttribute(
      'href', 'https://www.google.com/maps?layer=c&cbll=31.53,74.37',
    );
  });

  it('shows a mismatch warning banner when EXIF and the visual estimate disagree', async () => {
    geolocate.mockResolvedValueOnce({
      data: {
        ...EXIF_WITH_CANDIDATE_RESULT,
        visual_candidates: [{ latitude: 47.6, longitude: -122.3, probability: 0.3, place_name: 'Seattle, USA' }],
        mismatch: true,
        mismatch_distance_km: 11000.5,
      },
    });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));

    expect(await screen.findByText(/mismatch:/i)).toBeInTheDocument();
    expect(screen.getByText(/11000.5 km/)).toBeInTheDocument();
  });

  it('shows a neutral no-GPS banner when the photo has no EXIF location', async () => {
    geolocate.mockResolvedValueOnce({
      data: {
        ...EXIF_WITH_CANDIDATE_RESULT,
        exif: null,
        visual_candidates: [{ latitude: 1, longitude: 2, probability: 0.1, place_name: null }],
      },
    });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));

    expect(await screen.findByText(/no gps data embedded/i)).toBeInTheDocument();
  });

  it('shows an error message when the request fails', async () => {
    geolocate.mockRejectedValueOnce({ response: { data: { detail: 'bad image' } } });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));

    expect(await screen.findByText('bad image')).toBeInTheDocument();
  });

  it('loads and renders recent checks on mount', async () => {
    getRecentGeolocations.mockResolvedValue({
      data: [{ id: 9, exif: { latitude: 1, longitude: 2, place_name: 'Somewhere' }, visual_candidates: [], mismatch: false }],
    });
    renderPage();
    expect(await screen.findByText('Somewhere')).toBeInTheDocument();
  });

  it('shows a Verify with Street View button once candidates exist, and renders the verdict on success', async () => {
    geolocate.mockResolvedValueOnce({ data: EXIF_WITH_CANDIDATE_RESULT });
    verifyGeolocation.mockResolvedValueOnce({
      data: {
        ...EXIF_WITH_CANDIDATE_RESULT,
        verification_verdict: 'MATCH',
        verification_matched_index: 0,
        verification_explanation: 'The storefront sign matches exactly.',
        verification_comparisons: [
          { candidate_index: 0, image_source: 'street_view', image_base64: 'abc123' },
        ],
      },
    });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));
    await screen.findByText(/confirms its location/i);

    fireEvent.click(screen.getByRole('button', { name: /verify with street view/i }));
    await waitFor(() => expect(verifyGeolocation).toHaveBeenCalledWith(1));

    expect(await screen.findByText('The storefront sign matches exactly.')).toBeInTheDocument();
    const img = screen.getByAltText(/candidate 1/i);
    expect(img).toHaveAttribute('src', 'data:image/jpeg;base64,abc123');
  });

  it('shows an unavailable placeholder for a comparison with no fetched imagery', async () => {
    geolocate.mockResolvedValueOnce({ data: EXIF_WITH_CANDIDATE_RESULT });
    verifyGeolocation.mockResolvedValueOnce({
      data: {
        ...EXIF_WITH_CANDIDATE_RESULT,
        verification_verdict: 'UNCERTAIN',
        verification_matched_index: null,
        verification_explanation: 'No imagery was available to compare.',
        verification_comparisons: [
          { candidate_index: 0, image_source: 'unavailable', image_base64: null },
        ],
      },
    });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));
    await screen.findByText(/confirms its location/i);
    fireEvent.click(screen.getByRole('button', { name: /verify with street view/i }));

    expect(await screen.findByText('No imagery available')).toBeInTheDocument();
  });

  it('shows an error and keeps the Verify button when verification fails', async () => {
    geolocate.mockResolvedValueOnce({ data: EXIF_WITH_CANDIDATE_RESULT });
    verifyGeolocation.mockRejectedValueOnce({ response: { data: { detail: 'verification limit reached' } } });
    renderPage();
    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));
    await screen.findByText(/confirms its location/i);
    fireEvent.click(screen.getByRole('button', { name: /verify with street view/i }));

    expect(await screen.findByText('verification limit reached')).toBeInTheDocument();
    expect(screen.getByRole('button', { name: /verify with street view/i })).toBeInTheDocument();
  });

  it('refreshes dashboard stats after a successful check and after a successful verification', async () => {
    geolocate.mockResolvedValueOnce({ data: EXIF_WITH_CANDIDATE_RESULT });
    verifyGeolocation.mockResolvedValueOnce({
      data: { ...EXIF_WITH_CANDIDATE_RESULT, verification_verdict: 'MATCH', verification_matched_index: 0 },
    });
    renderPage();
    await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(1)); // initial dashboard-mount fetch

    attachFile();
    fireEvent.click(screen.getByRole('button', { name: /find location/i }));
    await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(2)); // re-fetched after the check

    fireEvent.click(screen.getByRole('button', { name: /verify with street view/i }));
    await waitFor(() => expect(getMyStats).toHaveBeenCalledTimes(3)); // re-fetched after verification too
  });
});
