// Real geographic data (Natural Earth 110m land polygons via world-atlas,
// the same open dataset the OriginKit "Globe" component's documented
// technique is built from), not a fabricated/approximate coastline.
import { feature } from 'topojson-client';
import { geoContains } from 'd3-geo';
import landTopology from 'world-atlas/land-110m.json';

const GLOBE_RADIUS = 1;

export function latLonToVector3(lat, lon, radius = GLOBE_RADIUS) {
  const latRad = (lat * Math.PI) / 180;
  const lonRad = (lon * Math.PI) / 180;
  const x = radius * Math.cos(latRad) * Math.sin(lonRad);
  const y = radius * Math.sin(latRad);
  const z = radius * Math.cos(latRad) * Math.cos(lonRad);
  return [x, y, z];
}

// Fibonacci sphere sampling -- avoids the bright polar clusters a naive
// lat/long grid produces on a turning ball (same reasoning OriginKit's
// Globe component documents for its own dot placement).
function fibonacciSpherePoints(count) {
  const points = [];
  const goldenAngle = Math.PI * (3 - Math.sqrt(5));
  for (let i = 0; i < count; i++) {
    const y = 1 - (i / (count - 1)) * 2;
    const radiusAtY = Math.sqrt(Math.max(0, 1 - y * y));
    const theta = goldenAngle * i;
    const x = Math.cos(theta) * radiusAtY;
    const z = Math.sin(theta) * radiusAtY;
    const lat = (Math.asin(y) * 180) / Math.PI;
    const lon = (Math.atan2(x, z) * 180) / Math.PI;
    points.push({ lat, lon });
  }
  return points;
}

/**
 * Real land-dot positions for the globe: samples candidate points evenly
 * across the whole sphere (Fibonacci sampling), keeps only the ones that
 * actually fall on land (tested against real Natural Earth polygons via
 * d3-geo's point-in-polygon check), then converts the survivors to 3D
 * sphere coordinates. Pure/deterministic -- same input, same output, so
 * callers can memoize this once per globe instance.
 */
export function computeLandDotPositions(candidateCount = 8000) {
  const land = feature(landTopology, landTopology.objects.land);
  const candidates = fibonacciSpherePoints(candidateCount);
  const positions = [];
  for (const { lat, lon } of candidates) {
    if (geoContains(land, [lon, lat])) {
      positions.push(...latLonToVector3(lat, lon));
    }
  }
  return new Float32Array(positions);
}
