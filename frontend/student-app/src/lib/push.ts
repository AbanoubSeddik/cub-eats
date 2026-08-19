import { api } from "./api";

// The browser's own Notification permission (all-or-nothing) is a
// different layer from this app's per-category preferences (see Settings
// screen) — a student can have permission granted but either category off,
// or have a category "on" in the DB with permission actually denied (e.g.
// revoked later at the OS level). "unsupported" covers embeddings with no
// Notification API at all, treated the same as "denied" by callers: both
// mean there's no real permission to act on.
export type NotificationPermissionState = NotificationPermission | "unsupported";

export function getNotificationPermission(): NotificationPermissionState {
  if (!("Notification" in window)) return "unsupported";
  return Notification.permission;
}

/** Only actually prompts when permission is still "default" (never asked) —
 * calling requestPermission() again when already granted/denied just
 * resolves immediately with the current value, so this is safe to call
 * unconditionally from a toggle handler. */
export async function requestNotificationPermission(): Promise<NotificationPermissionState> {
  if (!("Notification" in window)) return "unsupported";
  return await Notification.requestPermission();
}

// pushManager.subscribe()'s applicationServerKey wants a raw Uint8Array,
// not the base64url string the backend hands out (see PushConfigView) —
// standard conversion for VAPID keys.
function urlBase64ToUint8Array(base64String: string): Uint8Array {
  const padding = "=".repeat((4 - (base64String.length % 4)) % 4);
  const base64 = (base64String + padding).replace(/-/g, "+").replace(/_/g, "/");
  const rawData = atob(base64);
  const output = new Uint8Array(rawData.length);
  for (let i = 0; i < rawData.length; i++) output[i] = rawData.charCodeAt(i);
  return output;
}

/** Registers (or refreshes) a real Web Push subscription with the backend.
 * Call only after Notification permission is already granted — this never
 * requests permission itself, it just turns a granted permission into an
 * actual subscription. Silently no-ops on unsupported browsers or without
 * permission, same "never block/crash the caller" posture as the rest of
 * the notification code in this app. */
export async function ensurePushSubscription(token: string): Promise<void> {
  if (!("serviceWorker" in navigator) || !("PushManager" in window)) return;
  if (Notification.permission !== "granted") return;

  const registration = await navigator.serviceWorker.ready;
  let subscription = await registration.pushManager.getSubscription();

  if (!subscription) {
    const { public_key } = await api.getPushConfig();
    if (!public_key) return;
    subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: urlBase64ToUint8Array(public_key) as BufferSource,
    });
  }

  await api.subscribeToPush(token, subscription.toJSON() as PushSubscriptionJSON);
}
