// node --test (Node 24 strips TypeScript types natively; no test deps).
// Run: mise exec node@24 -- node --test tests/
import { test } from "node:test";
import assert from "node:assert/strict";
import {
  createLiveActivitySync,
  DISMISS_DELIVERED_SECONDS,
  DISMISS_FAILED_SECONDS,
  STALE_AFTER_SECONDS,
  type LiveActivityPlugin,
  type LiveActivitySnapshot,
} from "../src/lib/liveActivityCore.ts";

const NOW_MS = 1_766_600_400_000;
const NOW = NOW_MS / 1000;

function snapshot(overrides: Partial<LiveActivitySnapshot["content_state"]> = {}, active = true, push = true): LiveActivitySnapshot {
  return {
    attributes: { orderId: 12, orderNumber: "A1B2C3", restaurantName: "Wok This Way", dropOff: "Krupp — Block A" },
    content_state: { status: "confirmed", step: 1, readyAt: NOW + 600, etaAt: NOW + 1260, updatedAt: NOW, ...overrides },
    active,
    restaurant_id: 3,
    push_updates: push,
  };
}

type Call = { method: string; args: unknown };

function mockPlugin(options: { enabled?: boolean; pushToken?: string; storedToken?: string; failStart?: boolean } = {}) {
  const calls: Call[] = [];
  let listener: ((event: { orderId: number; token: string }) => void) | null = null;
  let removed = false;
  const plugin: LiveActivityPlugin = {
    async startOrUpdateActivity(args) {
      calls.push({ method: "startOrUpdateActivity", args });
      if (options.failStart) throw new Error("ActivityKit said no");
      const enabled = options.enabled ?? true;
      return { supported: true, enabled, activityId: "act-1", started: true, ...(options.pushToken ? { pushToken: options.pushToken } : {}) };
    },
    async endActivity(args) {
      calls.push({ method: "endActivity", args });
      return { ended: true };
    },
    async updateWidget(args) {
      calls.push({ method: "updateWidget", args });
      return { saved: true };
    },
    async getPushToken(args) {
      calls.push({ method: "getPushToken", args });
      return options.storedToken ? { token: options.storedToken } : {};
    },
    async addListener(_eventName, fn) {
      listener = fn;
      return {
        remove: async () => {
          removed = true;
        },
      };
    },
  };
  return {
    plugin,
    calls,
    emitToken: (orderId: number, token: string) => listener?.({ orderId, token }),
    wasRemoved: () => removed,
    of: (method: string) => calls.filter((c) => c.method === method).map((c) => c.args),
  };
}

function setup(snapshots: LiveActivitySnapshot[], pluginOptions = {}) {
  const mock = mockPlugin(pluginOptions);
  const registered: Array<[number, string]> = [];
  const logs: string[] = [];
  const queue = [...snapshots];
  const sync = createLiveActivitySync({
    plugin: mock.plugin,
    fetchSnapshot: async () => {
      const next = queue.length > 1 ? queue.shift()! : queue[0];
      if (!next) throw new Error("network down");
      return next;
    },
    registerToken: async (orderId, token) => {
      registered.push([orderId, token]);
    },
    now: () => NOW_MS,
    log: (message) => logs.push(message),
  });
  return { mock, registered, logs, sync };
}

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));

test("active order starts the activity with server data, stale date and widget snapshot", async () => {
  const { mock, sync } = setup([snapshot()]);
  await sync.sync(12);
  const [start] = mock.of("startOrUpdateActivity") as Array<Record<string, unknown>>;
  assert.equal(start.orderId, 12);
  assert.deepEqual(start.attributes, snapshot().attributes);
  assert.deepEqual(start.state, snapshot().content_state);
  assert.equal(start.staleDate, NOW + 1260 + STALE_AFTER_SECONDS);
  assert.deepEqual(mock.of("updateWidget"), [
    {
      activeOrder: {
        orderId: 12, orderNumber: "A1B2C3", restaurantName: "Wok This Way", dropOff: "Krupp — Block A",
        status: "confirmed", step: 1, readyAt: NOW + 600, etaAt: NOW + 1260,
      },
      lastRestaurant: { restaurantId: 3, name: "Wok This Way" },
    },
  ]);
  assert.equal(mock.of("endActivity").length, 0);
});

test("placed order without ETA: stale date counts from now", async () => {
  const { mock, sync } = setup([snapshot({ status: "placed", step: 0, readyAt: null, etaAt: null })]);
  await sync.sync(12);
  const [start] = mock.of("startOrUpdateActivity") as Array<Record<string, unknown>>;
  assert.equal(start.staleDate, NOW + STALE_AFTER_SECONDS);
});

test("push token returned by start is registered once", async () => {
  const { registered, sync } = setup([snapshot()], { pushToken: "aa".repeat(32) });
  await sync.sync(12);
  await sync.sync(12);
  assert.deepEqual(registered, [[12, "aa".repeat(32)]]);
});

test("token from getPushToken and a rotated token from the event are both registered", async () => {
  const { mock, registered, sync } = setup([snapshot()], { storedToken: "bb".repeat(32) });
  await sync.sync(12);
  mock.emitToken(12, "cc".repeat(32));
  await tick();
  assert.deepEqual(registered, [
    [12, "bb".repeat(32)],
    [12, "cc".repeat(32)],
  ]);
});

test("no token registration when the server can't push", async () => {
  const { mock, registered, sync } = setup([snapshot({}, true, false)], { pushToken: "aa".repeat(32) });
  await sync.sync(12);
  mock.emitToken(12, "dd".repeat(32));
  await tick();
  assert.deepEqual(registered, []);
});

test("activities disabled by the user: no token lookup, widget still updated", async () => {
  const { mock, registered, sync } = setup([snapshot()], { enabled: false, storedToken: "bb".repeat(32) });
  await sync.sync(12);
  assert.equal(mock.of("getPushToken").length, 0);
  assert.deepEqual(registered, []);
  assert.equal(mock.of("updateWidget").length, 1);
});

for (const [status, dismiss] of [
  ["delivered", DISMISS_DELIVERED_SECONDS],
  ["refused", DISMISS_FAILED_SECONDS],
  ["cancelled", DISMISS_FAILED_SECONDS],
  ["expired", DISMISS_FAILED_SECONDS],
] as const) {
  test(`${status} ends the activity and switches the widget to "order again"`, async () => {
    const final = snapshot({ status, step: status === "delivered" ? 3 : -1 }, false);
    const { mock, registered, sync } = setup([snapshot(), final], { pushToken: "aa".repeat(32) });
    await sync.sync(12);
    await sync.sync(12);
    assert.deepEqual(mock.of("endActivity"), [{ orderId: 12, state: final.content_state, dismissAfterSeconds: dismiss }]);
    assert.deepEqual(mock.of("updateWidget").at(-1), { activeOrder: null, lastRestaurant: { restaurantId: 3, name: "Wok This Way" } });
    // A late token event after the end must not re-register.
    mock.emitToken(12, "ee".repeat(32));
    await tick();
    assert.deepEqual(registered, [[12, "aa".repeat(32)]]);
  });
}

test("calls are serialized in order", async () => {
  const { mock, sync } = setup([
    snapshot({ status: "placed", step: 0 }),
    snapshot({ status: "confirmed", step: 1 }),
    snapshot({ status: "out_for_delivery", step: 2 }),
  ]);
  await Promise.all([sync.sync(12), sync.sync(12), sync.sync(12)]);
  const steps = (mock.of("startOrUpdateActivity") as Array<{ state: { step: number } }>).map((c) => c.state.step);
  assert.deepEqual(steps, [0, 1, 2]);
});

test("failures are logged, never thrown, and the next sync still runs", async () => {
  const { mock, logs, sync } = setup([snapshot()], { failStart: true });
  await sync.sync(12);
  assert.equal(logs.length, 1);
  assert.equal(mock.of("updateWidget").length, 0);
  await sync.sync(12);
  assert.equal(mock.of("startOrUpdateActivity").length, 2);
});

test("snapshot fetch failure is swallowed", async () => {
  const { mock, logs, sync } = setup([]);
  await sync.sync(12);
  assert.deepEqual(logs, ["Live Activity sync failed"]);
  assert.equal(mock.calls.length, 0);
});

test("dispose removes the token listener", async () => {
  const { mock, sync } = setup([snapshot()]);
  await sync.sync(12);
  await sync.dispose();
  assert.equal(mock.wasRemoved(), true);
});
