import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Marker, Polyline, TileLayer, useMap } from "react-leaflet";
import type { LatLng } from "../lib/mapLayout";

// Mobility Blue — CLAUDE.md reserves this specifically for "anything
// genuinely in motion," and a live driver marker is exactly that case, not
// a stylistic pick. Navy for the drop-off pin: it's a fixed reference
// point, not a route/motion element, so it stays on the app's neutral base
// color rather than borrowing a semantic status color that means something
// else (order state) or the motion color that means something else again.
const DRIVER_COLOR = "#5B3DF5"; // signal — the one thing on the map that moves
const DROP_OFF_COLOR = "#17151E"; // ink — a fixed point
// Same Mobility Blue as the driver marker — this line represents literal
// motion (a live route), not static chrome. Dashed, not solid: a visual
// cue on its own that this is a straight-line estimate, not a real
// street-following route (see CLAUDE.md's Location picker section on why
// this app avoids paid routing APIs).
const ROUTE_LINE_OPTIONS = { color: DRIVER_COLOR, weight: 3, opacity: 0.6, dashArray: "6 8" };

function driverIcon() {
  return L.divIcon({
    className: "",
    html: `<div style="
        width:22px;height:22px;border-radius:50%;
        background:${DRIVER_COLOR};border:3px solid #fff;
        box-shadow:0 0 0 6px rgba(91,61,245,.25),0 2px 8px rgba(23,21,30,.45);
      "></div>`,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });
}

function dropOffIcon() {
  return L.divIcon({
    className: "",
    html: `<div style="
        width:28px;height:28px;border-radius:50%;
        background:${DROP_OFF_COLOR};color:#fff;display:flex;
        align-items:center;justify-content:center;font-size:14px;
        border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.35);
      ">&#128205;</div>`,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
  });
}

// Keeps both the driver and the drop-off point in view at all times,
// re-fitting on every position update rather than once on mount — at
// campus scale (a delivery never covers more than a few hundred metres)
// "keep both points visible" is the entire point of the map, and the
// short flyToBounds duration keeps each re-fit quick and low-ceremony
// (CLAUDE.md's motion guidance), not a jarring jump. Same
// poll-until-laid-out technique as CampusMap's FitBounds, for the same
// reason: the container can still report zero size on first mount.
function FitBounds({ points }: { points: LatLng[] }) {
  const map = useMap();

  useEffect(() => {
    if (points.length === 0) return;
    const bounds = L.latLngBounds(points);
    if (!bounds.isValid()) return;

    let cancelled = false;
    let frame = 0;
    let attempts = 0;

    const tryFly = () => {
      if (cancelled) return;
      const container = map.getContainer();
      if ((container.offsetWidth === 0 || container.offsetHeight === 0) && attempts < 30) {
        attempts += 1;
        frame = requestAnimationFrame(tryFly);
        return;
      }
      map.invalidateSize();
      map.flyToBounds(bounds, { padding: [40, 40], maxZoom: 18, duration: 0.5 });
    };

    frame = requestAnimationFrame(tryFly);
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, [points, map]);

  return null;
}

/** Live tracking map for the out_for_delivery window only (see
 * OrderStatusScreen) — the driver's position as a moving marker, the
 * order's drop-off point as a fixed one. Reuses the exact same Leaflet +
 * OpenStreetMap setup as the location picker's CampusMap, no new
 * dependency. Renders a reasonable single-point view (centered on the
 * drop-off, zoomed in) before the driver's first position arrives, rather
 * than blocking on it — a driver update is only ever a few seconds away
 * at most, not worth a loading state for. */
export function DriverMap({ driverPosition, dropOffPosition }: { driverPosition: LatLng | null; dropOffPosition: LatLng }) {
  const points: LatLng[] = driverPosition ? [driverPosition, dropOffPosition] : [dropOffPosition];

  return (
    <div className="rounded-card overflow-hidden shadow-card mb-sm isolate" style={{ height: "220px" }}>
      <MapContainer center={dropOffPosition} zoom={17} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitBounds points={points} />
        <Marker position={dropOffPosition} icon={dropOffIcon()} />
        {driverPosition && (
          <>
            <Polyline positions={[driverPosition, dropOffPosition]} pathOptions={ROUTE_LINE_OPTIONS} />
            <Marker position={driverPosition} icon={driverIcon()} />
          </>
        )}
      </MapContainer>
    </div>
  );
}
