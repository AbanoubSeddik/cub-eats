import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Marker, Polyline, TileLayer, useMap } from "react-leaflet";

const CAMPUS_CENTER: [number, number] = [53.1673, 8.6547];
// Mobility Blue — CLAUDE.md reserves this specifically for "anything
// genuinely in motion," which every pin on this map is by definition.
const DRIVER_COLOR = "#00B2FF";
// Navy — a fixed reference point, not a motion element, same reasoning as
// the student app's own drop-off marker.
const DROP_OFF_COLOR = "#00204D";
// Dashed, not solid: a visual cue on its own that this is a straight-line
// estimate, not a real street-following route — same treatment as the
// student app's DriverMap.
const ROUTE_LINE_OPTIONS = { color: DRIVER_COLOR, weight: 3, opacity: 0.6, dashArray: "6 8" };

export interface DriverPin {
  driverId: number;
  driverName: string;
  lat: number;
  lng: number;
  // One entry per currently out_for_delivery order this driver holds — a
  // batch-dispatched driver can be heading to several drop-offs at once,
  // so this is a list, not a single point.
  dropPoints: { lat: number; lng: number }[];
}

// divIcon markers are built as real DOM nodes (textContent + style
// properties), never as interpolated HTML strings: the driver name comes
// from restaurant-entered data and reaches this map via WS, so string
// interpolation into `html` was an injection path. Leaflet accepts an
// HTMLElement as `html` directly.
const SAFE_COLOR = /^#[0-9a-fA-F]{3,8}$/;
function safeColor(color: string, fallback: string): string {
  return SAFE_COLOR.test(color) ? color : fallback;
}

function circleMarker(sizePx: number, background: string, text: string, extraStyles: Record<string, string>): HTMLElement {
  const el = document.createElement("div");
  const styles: Record<string, string> = {
    width: `${sizePx}px`,
    height: `${sizePx}px`,
    "border-radius": "50%",
    background: safeColor(background, DROP_OFF_COLOR),
    color: "#fff",
    border: "2px solid #fff",
    "box-shadow": "0 2px 6px rgba(0,0,0,.35)",
    ...extraStyles,
  };
  for (const [prop, value] of Object.entries(styles)) el.style.setProperty(prop, value);
  el.textContent = text;
  return el;
}

function dropOffIcon() {
  return L.divIcon({
    className: "",
    html: circleMarker(22, DROP_OFF_COLOR, "\u{1F4CD}", {
      display: "flex",
      "align-items": "center",
      "justify-content": "center",
      "font-size": "11px",
    }),
    iconSize: [22, 22],
    iconAnchor: [11, 11],
  });
}

function driverIcon(name: string) {
  const initial = Array.from(name.trim())[0]?.toUpperCase() ?? "?";
  return L.divIcon({
    className: "",
    html: circleMarker(30, DRIVER_COLOR, initial, {
      "font-weight": "700",
      "font-size": "13px",
      "line-height": "30px",
      "text-align": "center",
    }),
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

// Re-fits on every pin-set change (a driver's position updating, or one
// appearing/disappearing) so all of a restaurant's active drivers *and*
// their drop-off points stay framed together — same poll-until-laid-out
// FitBounds technique used by the student app's location picker and its
// own live-tracking map.
function FitBounds({ pins }: { pins: DriverPin[] }) {
  const map = useMap();

  useEffect(() => {
    if (pins.length === 0) return;
    const points: [number, number][] = pins.flatMap((p) => [
      [p.lat, p.lng] as [number, number],
      ...p.dropPoints.map((d): [number, number] => [d.lat, d.lng]),
    ]);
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
  }, [pins, map]);

  return null;
}

/** All of a restaurant's currently-active drivers, live, on one map (see
 * QueueScreen — pins are purely WS-driven with client-side staleness
 * aging, no REST fetch: a "live" map should only ever reflect recent
 * positions, never a resurrected stale one from a page-load fetch).
 * Same Leaflet + OpenStreetMap setup as the student app, first use of
 * either package in this app.
 *
 * Each driver's dropPoints render as a Navy pin with a dashed Mobility
 * Blue line back to the driver — a driver holding several batch-dispatched
 * orders at once shows several lines fanning out from their one position,
 * matching reality. Straight-line only, no real street routing, same
 * scope decision as the student app's own DriverMap. */
export function DriversMap({ pins }: { pins: DriverPin[] }) {
  return (
    <div className="rounded-card overflow-hidden shadow-card" style={{ height: "260px" }}>
      <MapContainer center={CAMPUS_CENTER} zoom={17} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitBounds pins={pins} />
        {pins.map((pin) =>
          pin.dropPoints.map((dropPoint, i) => (
            <Polyline
              key={`${pin.driverId}-route-${i}`}
              positions={[[pin.lat, pin.lng], [dropPoint.lat, dropPoint.lng]]}
              pathOptions={ROUTE_LINE_OPTIONS}
            />
          )),
        )}
        {pins.map((pin) =>
          pin.dropPoints.map((dropPoint, i) => (
            <Marker key={`${pin.driverId}-dropoff-${i}`} position={[dropPoint.lat, dropPoint.lng]} icon={dropOffIcon()} />
          )),
        )}
        {pins.map((pin) => (
          <Marker key={pin.driverId} position={[pin.lat, pin.lng]} icon={driverIcon(pin.driverName)} />
        ))}
      </MapContainer>
    </div>
  );
}
