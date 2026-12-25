/// <reference lib="webworker" />

// Custom service worker (injectManifest strategy — see vite.config.ts) so we
// can add real 'push'/'notificationclick' handlers, which the previous
// generateSW-generated Workbox SW couldn't carry (no hook for custom event
// listeners). Precaching behavior is otherwise unchanged from before.

import { cleanupOutdatedCaches, precacheAndRoute } from "workbox-precaching";

declare const self: ServiceWorkerGlobalScope & {
  __WB_MANIFEST: Array<{ url: string; revision: string | null }>;
};

precacheAndRoute(self.__WB_MANIFEST);
cleanupOutdatedCaches();

// A new version waits (instead of silently taking over on the next visit)
// until the page asks — AppUpdatePrompt's "Refresh" button sends
// SKIP_WAITING via vite-plugin-pwa's updateSW(true). The very first install
// has nothing to wait for and activates right away.
self.addEventListener("message", (event) => {
  if ((event.data as { type?: string } | null)?.type === "SKIP_WAITING") void self.skipWaiting();
});
self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});

interface PushPayload {
  title: string;
  body: string;
}

// The one real gap this whole feature exists to close (see CLAUDE.md's
// "Rush hour alerts + Deals/Offers" section): the app's previous
// out_for_delivery notification was a local showNotification() triggered by
// an already-open WebSocket connection — it never fired if the student had
// fully closed the app/tab. A 'push' event fires the service worker itself
// (even with no app window open at all), so this reaches a closed app.
self.addEventListener("push", (event) => {
  let payload: PushPayload = { title: "CUB Eats", body: "" };
  if (event.data) {
    try {
      payload = event.data.json();
    } catch {
      payload = { title: "CUB Eats", body: event.data.text() };
    }
  }

  event.waitUntil(
    self.registration.showNotification(payload.title, {
      body: payload.body,
      icon: "/icon.svg",
      tag: "cubeats-push",
    }),
  );
});

self.addEventListener("notificationclick", (event) => {
  event.notification.close();
  event.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then((clients) => {
      for (const client of clients) {
        if ("focus" in client) return client.focus();
      }
      return self.clients.openWindow("/");
    }),
  );
});
