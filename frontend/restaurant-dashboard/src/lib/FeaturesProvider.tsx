import { useEffect, useState, type ReactNode } from "react";
import { useAuth } from "../context/AuthContext";
import {
  DEFAULT_REFRESH_MS,
  FeaturesContext,
  fetchFlags,
  readCachedFlags,
  writeCachedFlags,
  type FeatureFlags,
} from "./features";

// Re-fetch on focus only if the last fetch is at least this old.
const FOCUS_REFRESH_AFTER_MS = 30 * 1000;

/** Fetches the flags on start, again on focus / when the tab becomes
 *  visible, and every refresh_seconds (server-chosen, ~5 min). Starts from
 *  the last flags seen (localStorage), so offline launches keep them. */
export function FeaturesProvider({ children }: { children: ReactNode }) {
  const { auth } = useAuth();
  const token = auth?.token ?? null;
  const [flags, setFlags] = useState<FeatureFlags>(readCachedFlags);

  useEffect(() => {
    let cancelled = false;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let lastFetch = 0;
    let refreshMs = DEFAULT_REFRESH_MS;

    const load = async () => {
      clearTimeout(timer);
      lastFetch = Date.now();
      const result = await fetchFlags(token);
      if (cancelled) return;
      if (result) {
        refreshMs = result.refreshMs;
        setFlags(result.flags);
        writeCachedFlags(result.flags);
      }
      timer = setTimeout(load, refreshMs);
    };
    const onFocus = () => {
      if (document.visibilityState === "visible" && Date.now() - lastFetch > FOCUS_REFRESH_AFTER_MS) void load();
    };

    void load();
    window.addEventListener("focus", onFocus);
    document.addEventListener("visibilitychange", onFocus);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      window.removeEventListener("focus", onFocus);
      document.removeEventListener("visibilitychange", onFocus);
    };
  }, [token]);

  return <FeaturesContext.Provider value={flags}>{children}</FeaturesContext.Provider>;
}
