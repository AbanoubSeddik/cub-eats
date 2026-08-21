import type { LatLng } from "./mapLayout";

// Haversine great-circle distance, in meters. No external routing API —
// consistent with this project's Leaflet/OSM choice over a paid mapping
// service (see CLAUDE.md). Straight-line "as the crow flies" distance is
// deliberately good enough for the estimate below; real street-following
// distance would need something like OSRM, out of scope for v1 given how
// short these campus distances actually are.
const EARTH_RADIUS_METERS = 6371000;

// Mirrors the backend's MAX_CUSTOM_LOCATION_DISTANCE_KM default (see
// settings.py) — used only for immediate client-side feedback while
// picking a custom location. The server re-checks this itself and is the
// authoritative gate (see OrderCreateSerializer.validate) — never trust
// this client-side number for the actual accept/reject decision, same
// posture as every other client-computed amount in this app (e.g.
// computeDiscountCents in money.ts).
export const MAX_CUSTOM_LOCATION_DISTANCE_KM = 15;

export function haversineDistanceMeters(a: LatLng, b: LatLng): number {
  const [lat1, lng1] = a;
  const [lat2, lng2] = b;
  const toRad = (deg: number) => (deg * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLng = toRad(lng2 - lng1);
  const sinDLat = Math.sin(dLat / 2);
  const sinDLng = Math.sin(dLng / 2);
  const h = sinDLat * sinDLat + Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * sinDLng * sinDLng;
  return 2 * EARTH_RADIUS_METERS * Math.asin(Math.sqrt(h));
}

// Assumed average speed for a campus driver on foot/bike/scooter — the
// driver flow doesn't record which mode a given driver is actually using,
// so this deliberately sits between walking (~5 km/h) and biking/scooter
// (~15-20 km/h) rather than defaulting to either extreme, so the estimate
// doesn't systematically over- or under-shoot depending on the driver's
// actual mode.
const ASSUMED_SPEED_KMH = 12;

export function estimateEtaMinutes(distanceMeters: number): number {
  const hours = distanceMeters / 1000 / ASSUMED_SPEED_KMH;
  return Math.round(hours * 60);
}

// "~4 min away" — an explicit approximation, never false precision (same
// honest-copy principle as the refund failure-state copy elsewhere in this
// app). Floored at 1 so a driver right on top of the drop-off reads as
// "~1 min away" rather than "~0 min away", which would misleadingly read
// as already arrived.
export function formatEta(distanceMeters: number): string {
  const minutes = Math.max(1, estimateEtaMinutes(distanceMeters));
  return `~${minutes} min away`;
}
