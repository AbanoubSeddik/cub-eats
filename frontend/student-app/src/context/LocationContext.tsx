import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { College, DropPoint } from "../lib/types";

export interface CollegeLocation {
  kind: "college";
  college: College;
  dropPoint: DropPoint;
}

// A custom (geocoded, off the fixed college list) drop-off — see CLAUDE.md's
// "Custom student location" section. `address` is a best-effort
// human-readable label (from Photon forward search or reverse geocoding) —
// never empty in practice (LocationPickerScreen falls back to a plain
// coordinate string when Photon has nothing nearby), but not guaranteed
// non-empty by the type itself since nothing downstream requires it.
export interface CustomLocation {
  kind: "custom";
  lat: number;
  lng: number;
  address: string;
}

export type SelectedLocation = CollegeLocation | CustomLocation;

/** Short label for a selected location — "Krupp — Block A" or the geocoded
 * address — shared by Layout's header chip and Checkout's "Deliver to"
 * summary so the two can't drift. */
export function locationLabel(selected: SelectedLocation): string {
  if (selected.kind === "custom") return selected.address;
  return selected.dropPoint.block_label ? `${selected.college.name} — Block ${selected.dropPoint.block_label}` : selected.college.name;
}

/** College brand color for a college pick, or a neutral Navy dot for a
 * custom location — college colors stay quarantined to real college
 * selections (see CLAUDE.md's color-usage rules), a custom pin isn't one.
 * `--color-navy-solid` (not the plain `--color-navy` token, which flips to
 * a light tint in dark mode for text-on-surface use) — this is a solid dot
 * fill, same reasoning CLAUDE.md's dark-mode section already documents for
 * the cart badge/payment chip. */
export function locationColor(selected: SelectedLocation): string {
  return selected.kind === "custom" ? "var(--color-navy-solid)" : selected.college.primary_color;
}

interface LocationContextValue {
  selected: SelectedLocation | null;
  selectCollege: (college: College, dropPoint: DropPoint) => void;
  selectCustom: (lat: number, lng: number, address: string) => void;
  clear: () => void;
}

const STORAGE_KEY = "cubeats.location";

const LocationContext = createContext<LocationContextValue | null>(null);

function loadInitialState(): SelectedLocation | null {
  try {
    const raw = localStorage.getItem(STORAGE_KEY);
    if (raw) return JSON.parse(raw) as SelectedLocation;
  } catch {
    // ignore corrupt storage
  }
  return null;
}

export function LocationProvider({ children }: { children: ReactNode }) {
  const [selected, setSelected] = useState<SelectedLocation | null>(loadInitialState);

  useEffect(() => {
    if (selected) {
      localStorage.setItem(STORAGE_KEY, JSON.stringify(selected));
    } else {
      localStorage.removeItem(STORAGE_KEY);
    }
  }, [selected]);

  const selectCollege = (college: College, dropPoint: DropPoint) => setSelected({ kind: "college", college, dropPoint });
  const selectCustom = (lat: number, lng: number, address: string) => setSelected({ kind: "custom", lat, lng, address });
  const clear = () => setSelected(null);

  return (
    <LocationContext.Provider value={{ selected, selectCollege, selectCustom, clear }}>{children}</LocationContext.Provider>
  );
}

// Named useDeliveryLocation (not useLocation) to avoid colliding with
// react-router-dom's own useLocation hook (URL location, unrelated concept).
export function useDeliveryLocation() {
  const ctx = useContext(LocationContext);
  if (!ctx) throw new Error("useDeliveryLocation must be used within a LocationProvider");
  return ctx;
}
