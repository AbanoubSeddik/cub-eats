import { useEffect } from "react";
import L from "leaflet";
import "leaflet/dist/leaflet.css";
import { MapContainer, Marker, TileLayer, useMap } from "react-leaflet";
import type { College, DropPoint } from "../lib/types";
import { collegeAnchor, dropPointLatLng, type LatLng } from "../lib/mapLayout";

const CAMPUS_CENTER: LatLng = [53.1673, 8.6547];

function pinIcon(label: string, color: string, selected: boolean, size = 34) {
  return L.divIcon({
    className: "",
    html: `<div style="
        width:${size}px;height:${size}px;border-radius:50%;
        background:${color};color:#fff;font-weight:700;
        font-size:${Math.round(size * 0.42)}px;line-height:${size}px;text-align:center;
        border:2px solid #fff;box-shadow:0 2px 6px rgba(0,0,0,.35);
        ${selected ? `outline:3px solid ${color};outline-offset:2px;` : ""}
      ">${label}</div>`,
    iconSize: [size, size],
    iconAnchor: [size / 2, size / 2],
  });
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
}: {
  colleges: College[];
  expandedId: number | null;
  selectedCollegeId: number | null | undefined;
  selectedDropPointId: number | null | undefined;
  onCollegeTap: (college: College) => void;
  onDropPointTap: (college: College, dropPoint: DropPoint) => void;
}) {
  return (
    <MapContainer center={CAMPUS_CENTER} zoom={17} scrollWheelZoom={false} style={{ height: "100%", width: "100%" }}>
      <TileLayer
        attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
        url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
      />
      <FitBounds colleges={colleges} expandedId={expandedId} />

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
