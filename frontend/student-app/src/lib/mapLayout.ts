import type { College } from "./types";

export interface Point {
  xPct: number; // 0-100, position within the illustration canvas
  yPct: number;
}

/** A college's illustration anchor: its single point, or the centroid of
 * its A/B/C drop points for colleges that expand. Real lat/lng differences
 * between sub-blocks are metres apart — too small to place meaningfully on
 * a stylized (non-Google-Maps) illustration, so this is deliberately a
 * normalized/relative layout, not literal geo-projection (see CLAUDE.md
 * location picker spec). */
function anchorLatLng(college: College): { lat: number; lng: number } {
  const points = college.drop_points;
  const lat = points.reduce((sum, p) => sum + parseFloat(p.lat), 0) / points.length;
  const lng = points.reduce((sum, p) => sum + parseFloat(p.lng), 0) / points.length;
  return { lat, lng };
}

const PADDING_PCT = 16;

export function computeCollegePositions(colleges: College[]): Record<number, Point> {
  const anchors = colleges.map((college) => ({ id: college.id, ...anchorLatLng(college) }));
  if (anchors.length === 0) return {};

  const lats = anchors.map((a) => a.lat);
  const lngs = anchors.map((a) => a.lng);
  const minLat = Math.min(...lats);
  const maxLat = Math.max(...lats);
  const minLng = Math.min(...lngs);
  const maxLng = Math.max(...lngs);
  const latRange = maxLat - minLat || 1;
  const lngRange = maxLng - minLng || 1;

  const span = 100 - PADDING_PCT * 2;
  const positions: Record<number, Point> = {};
  for (const anchor of anchors) {
    const xFrac = (anchor.lng - minLng) / lngRange;
    const yFrac = (anchor.lat - minLat) / latRange; // 0 = south, 1 = north
    positions[anchor.id] = {
      xPct: PADDING_PCT + xFrac * span,
      yPct: PADDING_PCT + (1 - yFrac) * span, // invert: north (higher lat) is up = smaller y
    };
  }
  return positions;
}

/** Fanned-out offsets (in % points) for a college's A/B/C sub-pins, shown
 * clustered around the parent pin when expanded — again stylized, not
 * geo-accurate. */
export const SUB_PIN_OFFSETS: Record<string, { dx: number; dy: number }> = {
  A: { dx: -9, dy: 9 },
  B: { dx: 0, dy: -11 },
  C: { dx: 9, dy: 9 },
};
