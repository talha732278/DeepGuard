import { useState } from 'react';
import { motion } from 'framer-motion';
import { MapContainer, TileLayer, CircleMarker, Popup } from 'react-leaflet';
import { UploadCloud, MapPin, TriangleAlert, CircleCheck } from 'lucide-react';
import 'leaflet/dist/leaflet.css';
import { geolocate, getErrorMessage } from '../../api';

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

function GeoLocation() {
  const [file, setFile] = useState(null);
  const [fileName, setFileName] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState('');
  const [result, setResult] = useState(null);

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
    } catch (err) {
      setError(getErrorMessage(err, 'Could not locate this image. Please try again.'));
    } finally {
      setSubmitting(false);
    }
  };

  const view = result ? pickMapView(result) : null;

  return (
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
                  radius={i === 0 ? 9 : 6}
                  pathOptions={{ color: '#ff90e8', fillColor: '#ff90e8', fillOpacity: i === 0 ? 0.85 : 0.5 }}
                >
                  <Popup>
                    <strong>Visual estimate #{i + 1}</strong>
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
                  <li key={i} className="geo-candidate-row">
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
            </div>
          )}
        </div>
      )}
    </motion.div>
  );
}

export default GeoLocation;
