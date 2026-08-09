import { createContext, useContext, useEffect, useState, type ReactNode } from "react";
import type { College, DropPoint } from "../lib/types";

interface SelectedLocation {
  college: College;
  dropPoint: DropPoint;
}

interface LocationContextValue {
  selected: SelectedLocation | null;
  select: (college: College, dropPoint: DropPoint) => void;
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

  const select = (college: College, dropPoint: DropPoint) => setSelected({ college, dropPoint });
  const clear = () => setSelected(null);

  return <LocationContext.Provider value={{ selected, select, clear }}>{children}</LocationContext.Provider>;
}

// Named useDeliveryLocation (not useLocation) to avoid colliding with
// react-router-dom's own useLocation hook (URL location, unrelated concept).
export function useDeliveryLocation() {
  const ctx = useContext(LocationContext);
  if (!ctx) throw new Error("useDeliveryLocation must be used within a LocationProvider");
  return ctx;
}
