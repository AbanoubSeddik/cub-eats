// Platform-free core of the iOS Live Activity + widget bridge (see
// CLAUDE.md "iOS Live Activity & widget"). No imports with runtime
// effects, so it runs under `node --test` with a mocked plugin
// (tests/liveActivity.test.ts). The Capacitor wiring is lib/liveActivity.ts.

/** apps/liveactivities/content.py — the Swift OrderActivityAttributes. */
export interface LiveActivityAttributes {
  orderId: number;
  orderNumber: string;
  restaurantName: string;
  dropOff: string;
}

/** apps/liveactivities/content.py — the Swift OrderActivityContentState.
 * Times are Unix seconds (not ISO strings, not Swift Dates). */
export interface LiveActivityContentState {
  status: string;
  step: number;
  readyAt: number | null;
  etaAt: number | null;
  updatedAt: number;
}

/** GET /api/live-activities/orders/<id>/ */
export interface LiveActivitySnapshot {
  attributes: LiveActivityAttributes;
  content_state: LiveActivityContentState;
  active: boolean;
  restaurant_id: number;
  /** Server can send APNs updates → worth registering the push token. */
  push_updates: boolean;
}

export interface WidgetActiveOrder {
  orderId: number;
  orderNumber: string;
  restaurantName: string;
  dropOff: string;
  status: string;
  step: number;
  readyAt: number | null;
  etaAt: number | null;
}

export interface WidgetLastRestaurant {
  restaurantId: number;
  name: string;
}

/** The native plugin (ios/App/App/LiveActivityPlugin.swift). */
export interface LiveActivityPlugin {
  startOrUpdateActivity(options: {
    orderId: number;
    attributes: LiveActivityAttributes;
    state: LiveActivityContentState;
    staleDate?: number;
  }): Promise<{ supported: boolean; enabled: boolean; activityId?: string; started?: boolean; pushToken?: string }>;
  endActivity(options: { orderId: number; state?: LiveActivityContentState; dismissAfterSeconds?: number }): Promise<{ ended: boolean }>;
  updateWidget(options: { activeOrder?: WidgetActiveOrder | null; lastRestaurant?: WidgetLastRestaurant | null }): Promise<{ saved: boolean }>;
  getPushToken(options: { orderId: number }): Promise<{ token?: string }>;
  addListener(
    eventName: "pushToken",
    listener: (event: { orderId: number; token: string }) => void,
  ): Promise<{ remove: () => Promise<void> }>;
}

export interface LiveActivityDeps {
  plugin: LiveActivityPlugin;
  fetchSnapshot: (orderId: number) => Promise<LiveActivitySnapshot>;
  registerToken: (orderId: number, token: string) => Promise<void>;
  now?: () => number; // ms
  log?: (message: string, error?: unknown) => void;
}

// Same defaults as the backend's LIVE_ACTIVITY_* settings, so a locally
// ended activity behaves like one ended by push.
export const STALE_AFTER_SECONDS = 30 * 60;
export const DISMISS_DELIVERED_SECONDS = 30 * 60;
export const DISMISS_FAILED_SECONDS = 15 * 60;

export function staleDateFor(state: LiveActivityContentState, nowSeconds: number): number {
  return Math.max(state.etaAt ?? 0, nowSeconds) + STALE_AFTER_SECONDS;
}

export function widgetOrderFrom(snapshot: LiveActivitySnapshot): WidgetActiveOrder {
  const { attributes: a, content_state: s } = snapshot;
  return {
    orderId: a.orderId,
    orderNumber: a.orderNumber,
    restaurantName: a.restaurantName,
    dropOff: a.dropOff,
    status: s.status,
    step: s.step,
    readyAt: s.readyAt,
    etaAt: s.etaAt,
  };
}

/** Sync state for one tracking screen. `sync(orderId)` is safe to call on
 * every WS event: calls are serialized, and each one re-reads the server's
 * snapshot (the same JSON the APNs sender pushes), so the local activity
 * never shows something the backend wouldn't. Never throws. */
export function createLiveActivitySync(deps: LiveActivityDeps) {
  const now = deps.now ?? (() => Date.now());
  const log = deps.log ?? (() => {});
  const registered = new Map<number, string>();
  const ended = new Set<number>();
  let pushUpdates = false;
  let queue: Promise<void> = Promise.resolve();
  let listener: Promise<{ remove: () => Promise<void> }> | null = null;

  async function register(orderId: number, token: string | undefined) {
    if (!token || !pushUpdates || ended.has(orderId) || registered.get(orderId) === token) return;
    try {
      await deps.registerToken(orderId, token);
      registered.set(orderId, token);
    } catch (error) {
      log("Live Activity token registration failed", error);
    }
  }

  function ensureListener() {
    if (listener) return;
    listener = deps.plugin
      .addListener("pushToken", (event) => {
        void register(event.orderId, event.token);
      })
      .catch((error) => {
        log("Live Activity listener failed", error);
        listener = null;
        return { remove: async () => {} };
      });
  }

  async function run(orderId: number) {
    const snapshot = await deps.fetchSnapshot(orderId);
    pushUpdates = snapshot.push_updates;
    const state = snapshot.content_state;
    const lastRestaurant = { restaurantId: snapshot.restaurant_id, name: snapshot.attributes.restaurantName };

    if (snapshot.active) {
      ended.delete(orderId);
      ensureListener();
      const result = await deps.plugin.startOrUpdateActivity({
        orderId,
        attributes: snapshot.attributes,
        state,
        staleDate: staleDateFor(state, Math.floor(now() / 1000)),
      });
      if (result.enabled) {
        const token = result.pushToken ?? (await deps.plugin.getPushToken({ orderId })).token;
        await register(orderId, token);
      }
      await deps.plugin.updateWidget({ activeOrder: widgetOrderFrom(snapshot), lastRestaurant });
    } else {
      ended.add(orderId);
      registered.delete(orderId);
      await deps.plugin.endActivity({
        orderId,
        state,
        dismissAfterSeconds: state.status === "delivered" ? DISMISS_DELIVERED_SECONDS : DISMISS_FAILED_SECONDS,
      });
      await deps.plugin.updateWidget({ activeOrder: null, lastRestaurant });
    }
  }

  return {
    sync(orderId: number): Promise<void> {
      queue = queue.then(() =>
        run(orderId).catch((error) => {
          log("Live Activity sync failed", error);
        }),
      );
      return queue;
    },
    async dispose(): Promise<void> {
      const pending = listener;
      listener = null;
      if (pending) await (await pending).remove();
    },
  };
}
