// Server-driven feature flags (GET /api/features/?app=dashboard). See CLAUDE.md
// "Live updates & feature flags".
//
// Flags only switch UI on/off. They never protect anything: the endpoint is
// public and the server re-checks whatever must be enforced.
import { createContext, useContext } from "react";

export type FeatureFlags = Record<string, boolean>;

export const FEATURES_APP = "dashboard";
const API_BASE_URL = import.meta.env.VITE_API_BASE_URL ?? "http://localhost:8000";
const CACHE_KEY = "cubeats-dashboard.features";
export const DEFAULT_REFRESH_MS = 5 * 60 * 1000;
const MIN_REFRESH_MS = 60 * 1000;
const MAX_REFRESH_MS = 60 * 60 * 1000;

export const FeaturesContext = createContext<FeatureFlags>({});

/** True when the flag is on. While offline (and nothing is cached yet),
 *  or for a flag the server doesn't know, returns `fallback`. */
export function useFeature(key: string, fallback = false): boolean {
  const flags = useContext(FeaturesContext);
  return Object.prototype.hasOwnProperty.call(flags, key) ? flags[key] : fallback;
}

export function readCachedFlags(): FeatureFlags {
  try {
    const parsed: unknown = JSON.parse(localStorage.getItem(CACHE_KEY) ?? "{}");
    return sanitize(parsed);
  } catch {
    return {};
  }
}

export function writeCachedFlags(flags: FeatureFlags) {
  try {
    localStorage.setItem(CACHE_KEY, JSON.stringify(flags));
  } catch {
    // Storage full / disabled: flags just won't survive a reload offline.
  }
}

function sanitize(value: unknown): FeatureFlags {
  const out: FeatureFlags = {};
  if (value && typeof value === "object") {
    for (const [k, v] of Object.entries(value)) if (typeof v === "boolean") out[k] = v;
  }
  return out;
}

/** null on any failure (offline, 5xx, bad JSON): the caller keeps what it has. */
export async function fetchFlags(token: string | null): Promise<{ flags: FeatureFlags; refreshMs: number } | null> {
  try {
    const response = await fetch(`${API_BASE_URL}/api/features/?app=${FEATURES_APP}`, {
      headers: token ? { Authorization: `Bearer ${token}` } : {},
    });
    if (!response.ok) return null;
    const body = (await response.json()) as { flags?: unknown; refresh_seconds?: unknown };
    const seconds = typeof body.refresh_seconds === "number" ? body.refresh_seconds : DEFAULT_REFRESH_MS / 1000;
    return {
      flags: sanitize(body.flags),
      refreshMs: Math.min(MAX_REFRESH_MS, Math.max(MIN_REFRESH_MS, seconds * 1000)),
    };
  } catch {
    return null;
  }
}
