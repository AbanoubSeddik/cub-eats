import type { College, DropPoint } from "./types";

export type LatLng = [number, number];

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
