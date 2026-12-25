/// <reference types="vite-plugin-pwa/client" />
import { useEffect, useState } from "react";
import { Capacitor } from "@capacitor/core";
import { startLiveUpdates } from "./liveUpdate";

/**
 * App-shell update handling, mounted once in main.tsx (inside the error
 * boundary — a bundle that crashes on render never confirms itself, so the
 * native side rolls it back).
 *
 * - Native app: starts live updates (signed bundles; lib/liveUpdate.ts) and
 *   removes any service worker — its precache would serve the old bundle
 *   after a live update switched the files underneath it.
 * - Web/PWA: registers the service worker and, when a new version is
 *   waiting, shows a small "New version available — Refresh" pill.
 */
export function AppUpdatePrompt() {
  const [applyUpdate, setApplyUpdate] = useState<(() => void) | null>(null);
  const [refreshing, setRefreshing] = useState(false);

  useEffect(() => {
    if (Capacitor.isNativePlatform()) {
      startLiveUpdates();
      void removeServiceWorkers();
      return;
    }
    let cancelled = false;
    import("virtual:pwa-register")
      .then(({ registerSW }) => {
        const updateSW = registerSW({
          onNeedRefresh() {
            if (!cancelled) setApplyUpdate(() => () => void updateSW(true));
          },
        });
      })
      .catch(() => undefined);
    return () => {
      cancelled = true;
    };
  }, []);

  if (!applyUpdate) return null;
  return (
    <div
      role="status"
      className="fixed inset-x-0 z-50 flex justify-center px-4 pointer-events-none"
      style={{ bottom: "calc(env(safe-area-inset-bottom) + 5.5rem)" }}
    >
      <div className="pointer-events-auto flex items-center gap-3 rounded-full bg-navy-solid py-2 pl-4 pr-2 text-sm text-white shadow-lg">
        <span>New version available</span>
        <button
          type="button"
          disabled={refreshing}
          onClick={() => {
            setRefreshing(true);
            applyUpdate();
          }}
          className="rounded-full bg-mobility-blue px-4 py-1.5 font-semibold disabled:opacity-60"
        >
          {refreshing ? "Refreshing…" : "Refresh"}
        </button>
        <button
          type="button"
          aria-label="Dismiss"
          onClick={() => setApplyUpdate(null)}
          className="rounded-full px-2 py-1.5 text-white/70 hover:text-white"
        >
          ✕
        </button>
      </div>
    </div>
  );
}

async function removeServiceWorkers() {
  try {
    const registrations = (await navigator.serviceWorker?.getRegistrations()) ?? [];
    await Promise.all(registrations.map((r) => r.unregister()));
    if (registrations.length && "caches" in window) {
      for (const key of await caches.keys()) await caches.delete(key);
    }
  } catch {
    // No service worker support in this WebView: nothing to remove.
  }
}
