import { useEffect, useState } from 'react';
import { motion } from 'framer-motion';
import { MapContainer, TileLayer, CircleMarker, Popup } from 'react-leaflet';
import { Link } from 'react-router-dom';
import { UploadCloud, MapPin, TriangleAlert, CircleCheck, HelpCircle } from 'lucide-react';
import 'leaflet/dist/leaflet.css';
import { geolocate, verifyGeolocation, getRecentGeolocations, getErrorMessage } from '../../api';
import { useDashboard } from '../../context/DashboardContext';
import LockedSection from '../../components/LockedSection';

const WORLD_CENTER = [20, 0];

const streetViewUrl = (lat, lng) => `https://www.google.com/maps?layer=c&cbll=${lat},${lng}`;

// Confidence-aware starting zoom: an EXIF-backed location is exact, so we
// can zoom in close; a visual-only estimate is GeoCLIP's best guess among
// many candidates, so we start pulled back rather than falsely implying
// street-level precision (measured real accuracy: ~34% within 25km, see
// MODEL_CARD.md's geolocation section).
function pickMapView(geoResult) {
  if (geoResult.exif) return { center: [geoResult.exif.latitude, geoResult.exif.longitude], zoom: 13 };
  if (geoResult.visual_candidates.length > 0) {
    const top = geoResult.visual_candidates[0];
    return { center: [top.latitude, top.longitude], zoom: 5 };
  }
  return { center: WORLD_CENTER, zoom: 2 };
}

function verificationBannerClass(verdict) {
  if (verdict === 'MATCH') return 'geo-status-ok';
  if (verdict === 'NO_MATCH') return 'geo-status-warn';
  return 'geo-status-neutral';
}

function GeoLocation() {
  const { refreshStats, hasFeature } = useDashboard();
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [verifying, setVerifying] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);
  const [recent, setRecent] = useState([]);

  useEffect(() => {
    getRecentGeolocations().then((res) => setRecent(res.data)).catch(() => {});
  }, []);

  const handleFileChange = (e) => {
    const f = e.target.files[0] || null;
    setFile(f);
    setFileName(f ? f.name : '');
    setResult(null);
    setError('');
  };

  const onSubmit = async () => {
    if (!file) return;
    setError('');
    setSubmitting(true);
    try {
      const res = await geolocate(file);
      setResult(res.data);
      setRecent((prev) => [res.data, ...prev]);
      refreshStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not locate this image. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  const onVerify = async () => {
    if (!result) return;
    setError('');
    setVerifying(true);
    try {
      const res = await verifyGeolocation(result.id);
      setResult(res.data);
      setRecent((prev) => prev.map((g) => (g.id === res.data.id ? res.data : g)));
      refreshStats();
    } catch (err) {
      setError(getErrorMessage(err, 'Could not verify this location. Please try again.'));
    } finally {
      setVerifying(false);
    }
  };

  const view = result ? pickMapView(result) : null;

  return (
    <LockedSection
      locked={!hasFeature('geolocation')}
      title="Photo geolocation"
      description="Find where a photo was taken from its GPS data and visual clues, and see the candidates on a map."
    >
    <motion.div
      className="card"
      initial={{ opacity: 0, y: 20 }}
      animate={{ opacity: 1, y: 0 }}
      transition={{ duration: 0.5 }}
    >
      <h2>Geolocation</h2>

      <div className="step-block">
        <div className="step-label">Upload an image</div>
        <div className="upload-controls">
          <label className={`file-input-label ${fileName ? 'has-file' : ''}`}>
            <UploadCloud size={16} style={{ verticalAlign: -3, marginRight: 8, opacity: 0.7 }} />
            {fileName || 'Choose an image to locate'}
            <input type="file" accept="image/*" onChange={handleFileChange} />
          </label>
          <button
            className="btn analyze-btn"
            onClick={onSubmit}
            disabled={!file || submitting}
          >
            {submitting ? 'Locating…' : 'Find Location'}
          </button>
        </div>
        <p className="upload-hint">
          Combines the photo's embedded GPS data (if any) with a visual AI estimate — takes up to 30 seconds.
        </p>
      </div>

      {error && <p className="error-message analyze-error">{error}</p>}

      {result && (
        <div className="geolocation-result">
          {result.exif && !result.mismatch && (
            <div className="geo-status-banner geo-status-ok">
              <CircleCheck size={18} />
              This photo's embedded GPS data confirms its location.
            </div>
          )}
          {result.exif && result.mismatch && (
            <div className="geo-status-banner geo-status-warn">
              <TriangleAlert size={18} />
              Mismatch: the photo's embedded GPS data disagrees with its visual content by about{' '}
              {result.mismatch_distance_km} km.
            </div>
          )}
          {!result.exif && (
            <div className="geo-status-banner geo-status-neutral">
              <MapPin size={18} />
              No GPS data embedded in this photo — location estimated from visual content only.
            </div>
          )}

          <div className="geo-map-wrap">
            <MapContainer center={view.center} zoom={view.zoom} scrollWheelZoom style={{ height: 420, width: '100%' }}>
              <TileLayer
                attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
              />
              {result.exif && (
                <CircleMarker
                  center={[result.exif.latitude, result.exif.longitude]}
                  radius={10}
                  pathOptions={{ color: '#3ddc84', fillColor: '#3ddc84', fillOpacity: 0.85 }}
                >
                  <Popup>
                    <strong>From photo's GPS data</strong>
                    <br />
                    {result.exif.place_name || `${result.exif.latitude}, ${result.exif.longitude}`}
                  </Popup>
                </CircleMarker>
              )}
              {result.visual_candidates.map((c, i) => (
                <CircleMarker
                  key={i}
                  center={[c.latitude, c.longitude]}
                  radius={i === result.verification_matched_index ? 11 : i === 0 ? 9 : 6}
                  pathOptions={{
                    color: i === result.verification_matched_index ? '#3ddc84' : '#ff90e8',
                    fillColor: i === result.verification_matched_index ? '#3ddc84' : '#ff90e8',
                    fillOpacity: i === 0 || i === result.verification_matched_index ? 0.85 : 0.5,
                  }}
                >
                  <Popup>
                    <strong>Visual estimate #{i + 1}{i === result.verification_matched_index ? ' — Street View confirmed' : ''}</strong>
                    <br />
                    {c.place_name || `${c.latitude}, ${c.longitude}`}
                  </Popup>
                </CircleMarker>
              ))}
            </MapContainer>
          </div>

          {result.visual_candidates.length > 0 && (
            <div className="geo-candidates">
              <h3>Visual location estimates</h3>
              <ul>
                {result.visual_candidates.map((c, i) => (
                  <li key={i} className={`geo-candidate-row ${i === result.verification_matched_index ? 'geo-candidate-matched' : ''}`}>
                    <span className="geo-candidate-rank">#{i + 1}</span>
                    <span className="geo-candidate-place">
                      {c.place_name || `${c.latitude.toFixed(4)}, ${c.longitude.toFixed(4)}`}
                    </span>
                    <span className="geo-candidate-score">{Math.round(c.probability * 100)}% match</span>
                    <a
                      className="geo-streetview-link"
                      href={streetViewUrl(c.latitude, c.longitude)}
                      target="_blank"
                      rel="noopener noreferrer"
                    >
                      Street View
                    </a>
                  </li>
                ))}
              </ul>

              {!result.verification_verdict ? (
                hasFeature('street_view') ? (
                  <button className="btn analyze-btn geo-verify-btn" onClick={onVerify} disabled={verifying}>
                    {verifying ? 'Comparing with real street-level imagery…' : 'Verify with Street View'}
                  </button>
                ) : (
                  <Link to="/dashboard/plans" className="btn analyze-btn geo-verify-btn">
                    Verify with Street View — available on Pro
                  </Link>
                )
              ) : (
                <div className="geo-verification">
                  <div className={`geo-status-banner ${verificationBannerClass(result.verification_verdict)}`}>
                    {result.verification_verdict === 'MATCH' ? <CircleCheck size={18} /> : result.verification_verdict === 'NO_MATCH' ? <TriangleAlert size={18} /> : <HelpCircle size={18} />}
                    {result.verification_explanation || `Verdict: ${result.verification_verdict}`}
                  </div>
                  {result.verification_comparisons && result.verification_comparisons.length > 0 && (
                    <div className="geo-comparison-gallery">
                      {result.verification_comparisons.map((c) => (
                        <div key={c.candidate_index} className="geo-comparison-item">
                          {c.image_base64 ? (
                            <img src={`data:image/jpeg;base64,${c.image_base64}`} alt={`Candidate ${c.candidate_index + 1} (${c.image_source})`} />
                          ) : (
                            <div className="geo-comparison-unavailable">No imagery available</div>
                          )}
                          <span className="geo-comparison-label">
                            Candidate #{c.candidate_index + 1} ({c.image_source === 'street_view' ? 'Street View' : c.image_source === 'satellite' ? 'Satellite' : 'unavailable'})
                          </span>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
        </div>
      )}

      {recent.length > 0 && (
        <div className="recent-checks-list">
          <h3>Your recent checks</h3>
          <ul>
            {recent.map((g) => (
              <li key={g.id} className="recent-check-row">
                <span className={`badge ${g.mismatch ? 'fake' : 'real'}`}>{g.mismatch ? 'MISMATCH' : g.exif ? 'CONFIRMED' : 'ESTIMATED'}</span>
                <span className="recent-check-label">
                  {g.exif?.place_name || g.visual_candidates?.[0]?.place_name || 'Unknown location'}
                </span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </motion.div>
    </LockedSection>
  );
}

export default GeoLocation;
