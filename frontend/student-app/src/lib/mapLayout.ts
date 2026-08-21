import type { College, DropPoint } from "./types";

export type LatLng = [number, number];

// Campus centroid — also the reference point the backend geofences a
// custom location against (see CLAUDE.md's "Custom student location"
// section; backend default is CAMPUS_CENTER_LAT/LNG in settings.py, kept
// in sync with this value by convention, not a shared config file). Single
// source of truth for the frontend: CampusMap's own map view and the
// client-side 15km pre-check (lib/geo.ts) both import this instead of each
// hardcoding their own copy.
export const CAMPUS_CENTER: LatLng = [53.1673, 8.6547];

/** A college's map anchor: its single point, or the centroid of its A-F
 * drop points for colleges that expand. Used to place the top-level
 * college marker and as the fallback view target. */
export function collegeAnchor(college: College): LatLng {
  const points = college.drop_points;
  const lat = points.reduce((sum, p) => sum + parseFloat(p.lat), 0) / points.length;
  const lng = points.reduce((sum, p) => sum + parseFloat(p.lng), 0) / points.length;
  return [lat, lng];
}

export function dropPointLatLng(dropPoint: DropPoint): LatLng {
  return [parseFloat(dropPoint.lat), parseFloat(dropPoint.lng)];
}
