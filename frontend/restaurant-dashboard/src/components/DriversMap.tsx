import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Marker, TileLayer, useMap } from "react-leaflet";

const CAMPUS_CENTER: [number, number] = [53.1673, 8.6547];
// Mobility Blue — CLAUDE.md reserves this specifically for "anything
// genuinely in motion," which every pin on this map is by definition.
const DRIVER_COLOR = "#00B2FF";

export interface DriverPin {
  driverId: number;
  driverName: string;
  lat: number;
  lng: number;
}

function driverIcon(name: string) {
  const initial = name.trim()[0]?.toUpperCase() ?? "?";
  return L.divIcon({
    className: "",
    html: `<div style="
        width:30px;height:30px;border-radius:50%;
        background:${DRIVER_COLOR};color:#fff;font-weight:700;
        font-size:13px;line-height:30px;text-align:center;
        border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.35);
      ">${initial}</div>`,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
  });
}

// Re-fits on every pin-set change (a driver's position updating, or one
// appearing/disappearing) so all of a restaurant's active drivers stay
// framed together — same poll-until-laid-out FitBounds technique used by
// the student app's location picker and its own live-tracking map.
function FitBounds({ pins }: { pins: DriverPin[] }) {
  const map = useMap();

  useEffect(() => {
    if (pins.length === 0) return;
    const bounds = L.latLngBounds(pins.map((p): [number, number] => [p.lat, p.lng]));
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
 * either package in this app. */
export function DriversMap({ pins }: { pins: DriverPin[] }) {
  return (
    <div className="rounded-card overflow-hidden shadow-card" style={{ height: "260px" }}>
      <MapContainer center={CAMPUS_CENTER} zoom={17} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
        <TileLayer
          attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
          url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
        />
        <FitBounds pins={pins} />
        {pins.map((pin) => (
          <Marker key={pin.driverId} position={[pin.lat, pin.lng]} icon={driverIcon(pin.driverName)} />
        ))}
      </MapContainer>
    </div>
  );
}
