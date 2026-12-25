// node --test tests/   (Node >= 22.18 / 24: runs TypeScript directly)
import { test } from "node:test";
import assert from "node:assert/strict";
import { createLiveUpdater, type LiveUpdatePluginApi, type SyncResult } from "../src/lib/liveUpdateCore.ts";

function mockPlugin(overrides: Partial<LiveUpdatePluginApi> = {}) {
  const calls: string[] = [];
  const plugin: LiveUpdatePluginApi = {
    async notifyAppReady({ version }) {
      calls.push(`ready:${version}`);
      return { confirmed: true };
    },
    async sync(): Promise<SyncResult> {
      calls.push("sync");
      return { status: "up_to_date" };
    },
    ...overrides,
  };
  return { plugin, calls };
}

test("no-op on the web", async () => {
  const { plugin, calls } = mockPlugin();
  const u = createLiveUpdater({ plugin, version: "v1", isNative: false });
  assert.equal(await u.markReady(), false);
  assert.equal(await u.check(true), null);
  assert.deepEqual(calls, []);
});

test("markReady sends this bundle's version exactly once", async () => {
  const { plugin, calls } = mockPlugin();
  const u = createLiveUpdater({ plugin, version: "2026.12.25-1", isNative: true });
  assert.equal(await u.markReady(), true);
  assert.equal(await u.markReady(), false);
  assert.deepEqual(calls, ["ready:2026.12.25-1"]);
});

test("markReady never throws", async () => {
  const { plugin } = mockPlugin({
    notifyAppReady: () => Promise.reject(new Error("not implemented")),
  });
  const u = createLiveUpdater({ plugin, version: "v1", isNative: true });
  assert.equal(await u.markReady(), false);
});

test("checks are rate limited, force bypasses, failures become status error", async () => {
  let t = 0;
  let fail = false;
  const { plugin, calls } = mockPlugin({
    async sync() {
      calls.push("sync");
      if (fail) throw new Error("offline");
      return { status: "downloaded", version: "v2" };
    },
  });
  const u = createLiveUpdater({ plugin, version: "v1", isNative: true, now: () => t, minCheckIntervalMs: 1000 });
  assert.deepEqual(await u.check(true), { status: "downloaded", version: "v2" });
  t = 500;
  assert.equal(await u.check(), null);
  t = 1500;
  fail = true;
  const result = await u.check();
  assert.equal(result?.status, "error");
  assert.match(result?.error ?? "", /offline/);
  assert.deepEqual(calls, ["sync", "sync"]);
});

test("concurrent checks share one native sync", async () => {
  let release: (r: SyncResult) => void = () => undefined;
  let count = 0;
  const { plugin } = mockPlugin({
    sync: () => {
      count++;
      return new Promise<SyncResult>((resolve) => {
        release = resolve;
      });
    },
  });
  const u = createLiveUpdater({ plugin, version: "v1", isNative: true });
  const a = u.check(true);
  const b = u.check(true);
  release({ status: "up_to_date" });
  assert.deepEqual(await a, { status: "up_to_date" });
  assert.deepEqual(await b, { status: "up_to_date" });
  assert.equal(count, 1);
});
