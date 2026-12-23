import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Marker, TileLayer, useMap, useMapEvents } from "react-leaflet";
import type { College, DropPoint } from "../lib/types";
import { CAMPUS_CENTER, collegeAnchor, dropPointLatLng, type LatLng } from "../lib/mapLayout";

// College colours / block labels come from the API, so they're never
// interpolated into an HTML string (L.divIcon's `html` would parse them as
// markup). The pin is built as a real DOM node instead — label via
// textContent, colour only if it's a plain hex value.
const HEX_COLOR = /^#[0-9a-fA-F]{3,8}$/;
const FALLBACK_PIN_COLOR = "#00204D"; // Navy

function safeColor(color: string | null | undefined): string {
  return color && HEX_COLOR.test(color) ? color : FALLBACK_PIN_COLOR;
}

function pinIcon(label: string, color: string, selected: boolean, size = 34) {
  const pinColor = safeColor(color);
  const el = document.createElement("div");
  const s = el.style;
  s.setProperty("width", `${size}px`);
  s.setProperty("height", `${size}px`);
  s.setProperty("border-radius", "50%");
  s.setProperty("background", pinColor);
  s.setProperty("color", "#fff");
  s.setProperty("font-weight", "700");
  s.setProperty("font-size", `${Math.round(size * 0.42)}px`);
  s.setProperty("line-height", `${size}px`);
  s.setProperty("text-align", "center");
  s.setProperty("border", "2px solid #fff");
  s.setProperty("box-shadow", "0 2px 6px rgba(0,0,0,.35)");
  if (selected) {
    s.setProperty("outline", `3px solid ${pinColor}`);
    s.setProperty("outline-offset", "2px");
  }
  el.textContent = label;
  return L.divIcon({
    className: "",
    html: el,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
}

// A custom (geocoded, off the fixed college list) drop-off — see CLAUDE.md's
// "Custom student location" section. Deliberately a plain Navy dot, not a
// college-colored pin: college colors stay quarantined to real college
// selections (CLAUDE.md's color-usage rules), and this isn't one. Slightly
// larger + a white ring so it reads as "your pin" against the smaller
// college markers.
function customPinIcon() {
  return L.divIcon({
    className: "",
    html: `<div style="
        width:26px;height:26px;border-radius:50% 50% 50% 0;
        background:#00204d;transform:rotate(-45deg);
        border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.4);
      "></div>`,
    iconSize: [26, 26],
    iconAnchor: [13, 26],
  });
}

/** Captures a tap/click on empty map space (not a marker — Leaflet markers
 * don't bubble their own click to the map by default) to drop/move the
 * custom pin. react-leaflet has no declarative "onClick" prop for
 * MapContainer itself, so this is the documented way to listen. */
function MapClickHandler({ onMapClick }: { onMapClick: (lat: number, lng: number) => void }) {
  useMapEvents({
    click(e) {
      onMapClick(e.latlng.lat, e.latlng.lng);
    },
  });
  return null;
}

function FitBounds({ colleges, expandedId }: { colleges: College[]; expandedId: number | null }) {
  const map = useMap();

  useEffect(() => {
    if (colleges.length === 0) return;

    const expandedCollege = colleges.find((c) => c.id === expandedId && c.drop_points.length > 1);
    const points: LatLng[] = expandedCollege
      ? expandedCollege.drop_points.map(dropPointLatLng)
      : colleges.map(collegeAnchor);

    const bounds = L.latLngBounds(points);
    if (!bounds.isValid()) return;

    // The map can initialize before its CSS aspect-ratio container has a
    // real laid-out pixel size, which makes Leaflet's bounds->zoom math
    // produce NaN. A single deferred RAF isn't always enough — the layout
    // pass can still land after that first frame — so poll frame-by-frame
    // until the container genuinely reports a nonzero size, then measure
    // and fly. Capped so a container that's legitimately hidden (e.g. a
    // display:none tab) doesn't spin forever.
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
      map.flyToBounds(bounds, { padding: [48, 48], maxZoom: expandedCollege ? 19 : 17, duration: 0.5 });
    };

    frame = requestAnimationFrame(tryFly);
    return () => {
      cancelled = true;
      cancelAnimationFrame(frame);
    };
  }, [colleges, expandedId, map]);

  return null;
}

export function CampusMap({
  colleges,
  expandedId,
  selectedCollegeId,
  selectedDropPointId,
  onCollegeTap,
  onDropPointTap,
  customPin,
  onMapClick,
  onCustomPinDrag,
}: {
  colleges: College[];
  expandedId: number | null;
  selectedCollegeId: number | null | undefined;
  selectedDropPointId: number | null | undefined;
  onCollegeTap: (college: College) => void;
  onDropPointTap: (college: College, dropPoint: DropPoint) => void;
  // Custom (geocoded) drop-off pin — see CLAUDE.md's "Custom student
  // location" section. All three optional so this component still works
  // unchanged anywhere a custom pin doesn't apply.
  customPin?: LatLng | null;
  onMapClick?: (lat: number, lng: number) => void;
  onCustomPinDrag?: (lat: number, lng: number) => void;
}) {
  return (
    <MapContainer center={CAMPUS_CENTER} zoom={17} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <FitBounds colleges={colleges} expandedId={expandedId} />
      {onMapClick && <MapClickHandler onMapClick={onMapClick} />}

      {customPin && (
        <Marker
          position={customPin}
          icon={customPinIcon()}
          draggable={!!onCustomPinDrag}
          eventHandlers={
            onCustomPinDrag
              ? {
                  dragend: (e) => {
                    const { lat, lng } = e.target.getLatLng();
                    onCustomPinDrag(lat, lng);
                  },
                }
              : undefined
          }
        />
      )}

      {colleges.map((college) => {
        const isExpanded = expandedId === college.id && college.drop_points.length > 1;

        if (isExpanded) {
          return college.drop_points.map((dp) => (
            <Marker
              key={dp.id}
              position={dropPointLatLng(dp)}
              icon={pinIcon(dp.block_label ?? "?", college.primary_color, selectedDropPointId === dp.id, 30)}
              eventHandlers={{ click: () => onDropPointTap(college, dp) }}
            />
          ));
        }

        return (
          <Marker
            key={college.id}
            position={collegeAnchor(college)}
            icon={pinIcon(
              college.name[0],
              college.primary_color,
              selectedCollegeId === college.id && expandedId !== college.id,
            )}
            eventHandlers={{ click: () => onCollegeTap(college) }}
          />
        );
      })}
    </MapContainer>
  );
}
