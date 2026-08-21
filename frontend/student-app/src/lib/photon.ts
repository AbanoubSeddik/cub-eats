import type { LatLng } from "./mapLayout";

// Photon (photon.komoot.io) — free, no API key, purpose-built for
// autocomplete (unlike raw Nominatim, which asks callers not to hit it for
// live type-ahead). Same posture as this project's existing OSM tile
// choice: a public free-tier service, fine for now, swap to a dedicated/
// self-hosted instance later if usage ever scales well beyond campus (see
// CLAUDE.md's Location picker section for the same escape-hatch already
// documented for map tiles).
const PHOTON_BASE_URL = "https://photon.komoot.io";

export interface PhotonSuggestion {
  label: string;
  lat: number;
  lng: number;
}

interface PhotonFeature {
  geometry: { coordinates: [number, number] };
  properties: Record<string, string | number | undefined>;
}

interface PhotonResponse {
  features: PhotonFeature[];
}

/** Builds a short, readable label from whichever of Photon's address parts
 * are actually present — Photon has no single "formatted address" field.
 * Deduplicates adjacent parts (a POI's `name` is often identical to its
 * `street`) and caps at 4 segments so a label never runs on. */
function formatLabel(properties: PhotonFeature["properties"]): string {
  const street = [properties.street, properties.housenumber].filter(Boolean).join(" ");
  const parts = [properties.name, street, properties.city, properties.country]
    .map((p) => (p ? String(p) : ""))
    .filter(Boolean);
  const deduped = parts.filter((part, i) => part !== parts[i - 1]);
  return deduped.slice(0, 4).join(", ");
}

function toSuggestion(feature: PhotonFeature): PhotonSuggestion {
  const [lng, lat] = feature.geometry.coordinates;
  return { label: formatLabel(feature.properties), lat, lng };
}

/** Forward/type-ahead search, biased toward campus (Photon's `lat`/`lon`
 * params nudge ranking toward that point without hard-restricting results
 * to it — a student searching a real address elsewhere in Bremen still
 * finds it, campus-area results just rank first when relevant). */
export async function searchAddress(query: string, bias: LatLng, signal?: AbortSignal): Promise<PhotonSuggestion[]> {
  const trimmed = query.trim();
  if (trimmed.length < 3) return [];
  const url = new URL(`${PHOTON_BASE_URL}/api/`);
  url.searchParams.set("q", trimmed);
  url.searchParams.set("lat", String(bias[0]));
  url.searchParams.set("lon", String(bias[1]));
  url.searchParams.set("limit", "5");
  const response = await fetch(url.toString(), { signal });
  if (!response.ok) throw new Error("Address search failed");
  const data = (await response.json()) as PhotonResponse;
  return data.features.map(toSuggestion).filter((s) => s.label.length > 0);
}

/** Reverse geocode a dropped/dragged pin into a human-readable label.
 * Returns null (not a thrown error) when Photon has nothing nearby (open
 * countryside, mid-lake) — the caller falls back to a plain coordinate
 * label rather than blocking the pin-drop on a geocoding miss. */
export async function reverseGeocode(position: LatLng): Promise<string | null> {
  const url = new URL(`${PHOTON_BASE_URL}/reverse`);
  url.searchParams.set("lat", String(position[0]));
  url.searchParams.set("lon", String(position[1]));
  const response = await fetch(url.toString());
  if (!response.ok) throw new Error("Reverse geocoding failed");
  const data = (await response.json()) as PhotonResponse;
  const [first] = data.features;
  if (!first) return null;
  const label = formatLabel(first.properties);
  return label.length > 0 ? label : null;
}
