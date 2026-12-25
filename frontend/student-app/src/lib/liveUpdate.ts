// Live updates, wiring: native app only, no-op on the web/PWA (the service
// worker update prompt covers that — AppUpdatePrompt.tsx).
//
// On every cold start the native side may be trying a newly downloaded
// bundle. startLiveUpdates() — called once the app has rendered — confirms
// it (notifyAppReady); if that doesn't happen within ~10 s the native side
// rolls back to the previous good bundle. Then it checks for a newer bundle,
// and again whenever the app comes back to the foreground; a download only
// applies on the next cold start, so nothing changes under the user.
import { Capacitor, registerPlugin } from "@capacitor/core";
import { createLiveUpdater, type LiveUpdatePluginApi } from "./liveUpdateCore";

/** Set by scripts/live_update.py publish (VITE_LIVE_UPDATE_VERSION). */
export const BUNDLE_VERSION: string = import.meta.env.VITE_LIVE_UPDATE_VERSION || "builtin";

const LiveUpdate = registerPlugin<LiveUpdatePluginApi>("LiveUpdate");

const updater = createLiveUpdater({
  plugin: LiveUpdate,
  version: BUNDLE_VERSION,
  isNative: Capacitor.isNativePlatform(),
});

let started = false;

export function startLiveUpdates() {
  if (started || !Capacitor.isNativePlatform()) return;
  started = true;
  console.info(`[live-update] running bundle ${BUNDLE_VERSION}`);
  void updater.markReady().then(() => updater.check(true));
  document.addEventListener("visibilitychange", () => {
    if (document.visibilityState === "visible") void updater.check();
  });
}
