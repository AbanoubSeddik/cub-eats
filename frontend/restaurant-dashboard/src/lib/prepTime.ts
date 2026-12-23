// Prep time & estimated arrival (see CLAUDE.md): the one-tap accept
// choices, the per-device "last choice" memory and the restaurant's own
// default (Manage → Prep time), shared by every OrderCard without a
// context provider.
import { useEffect, useState } from "react";
import { api } from "./api";

export const PREP_CHOICES = [10, 15, 20, 30, 45, 60] as const;
// Same bounds the backend validates (apps/restaurants/models.PREP_MINUTES_*).
export const PREP_MIN = 5;
export const PREP_MAX = 120;

const LAST_CHOICE_KEY = "cubeats-dashboard.lastPrepMinutes";

export function readLastPrepChoice(): number | null {
  try {
    const value = Number(localStorage.getItem(LAST_CHOICE_KEY));
    return Number.isInteger(value) && value >= PREP_MIN && value <= PREP_MAX ? value : null;
  } catch {
    return null;
  }
}

export function rememberPrepChoice(minutes: number) {
  try {
    localStorage.setItem(LAST_CHOICE_KEY, String(minutes));
  } catch {
    // private mode / storage full — the restaurant default still applies
  }
  lastChoiceListeners.forEach((listener) => listener(minutes));
}

// One fetch per token for every card on screen; Manage pushes edits here.
let restaurantDefault: { token: string; value: number | null; promise: Promise<void> | null } | null = null;
const defaultListeners = new Set<(value: number) => void>();
const lastChoiceListeners = new Set<(value: number) => void>();

export function setRestaurantDefaultPrep(token: string, value: number) {
  restaurantDefault = { token, value, promise: null };
  defaultListeners.forEach((listener) => listener(value));
}

function loadRestaurantDefault(token: string): Promise<void> {
  if (restaurantDefault?.token === token && (restaurantDefault.value !== null || restaurantDefault.promise)) {
    return restaurantDefault.promise ?? Promise.resolve();
  }
  const promise = api
    .getPrepSettings(token)
    .then((s) => setRestaurantDefaultPrep(token, s.default_prep_minutes))
    .catch(() => {
      // Retry on the next mount rather than caching the failure.
      if (restaurantDefault?.token === token) restaurantDefault = null;
    });
  restaurantDefault = { token, value: null, promise };
  return promise;
}

/** The button to pre-select: this device's last choice, else the
 *  restaurant's default, else 20 (the backend's own default). */
export function usePreferredPrep(token: string): number {
  const [lastChoice, setLastChoice] = useState<number | null>(readLastPrepChoice);
  const [fallback, setFallback] = useState<number | null>(
    restaurantDefault?.token === token ? restaurantDefault.value : null,
  );
  useEffect(() => {
    const onDefault = (value: number) => setFallback(value);
    const onChoice = (value: number) => setLastChoice(value);
    defaultListeners.add(onDefault);
    lastChoiceListeners.add(onChoice);
    loadRestaurantDefault(token).then(() => {
      if (restaurantDefault?.token === token && restaurantDefault.value !== null) setFallback(restaurantDefault.value);
    });
    return () => {
      defaultListeners.delete(onDefault);
      lastChoiceListeners.delete(onChoice);
    };
  }, [token]);
  return lastChoice ?? fallback ?? 20;
}

const ZONE = "Europe/Berlin";
const clockFmt = new Intl.DateTimeFormat("en-GB", { timeZone: ZONE, hour: "2-digit", minute: "2-digit" });

/** "19:40" — campus wall-clock time, same on every device. */
export function formatClock(iso: string): string {
  return clockFmt.format(new Date(iso));
}

/** Re-renders the caller every `intervalMs` while `active`. */
export function useNow(active: boolean, intervalMs = 15000): number {
  const [now, setNow] = useState(() => Date.now());
  useEffect(() => {
    if (!active) return;
    setNow(Date.now());
    const id = setInterval(() => setNow(Date.now()), intervalMs);
    return () => clearInterval(id);
  }, [active, intervalMs]);
  return now;
}
