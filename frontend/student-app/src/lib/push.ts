import { api } from "./api";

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
