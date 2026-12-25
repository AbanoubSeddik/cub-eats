// Live updates, JS side — pure logic with the native plugin injected, so it
// can be tested with a mock (tests/liveUpdate.test.ts). The wiring is in
// liveUpdate.ts. See CLAUDE.md "Live updates & feature flags".

export type SyncStatus =
  | "up_to_date"
  | "downloaded"
  | "incompatible"
  | "known_bad"
  | "disabled"
  | "busy"
  | "error";

export interface SyncResult {
  status: SyncStatus;
  version?: string;
  error?: string;
}

/** The native "LiveUpdate" plugin (ios/App/App/LiveUpdatePlugin.swift,
 *  android/.../liveupdate/LiveUpdatePlugin.java). */
export interface LiveUpdatePluginApi {
  /** Tells native this bundle started fine. Only the bundle on trial can
   *  confirm itself, so it must send the version it was built with. */
  notifyAppReady(options: { version: string }): Promise<{ confirmed: boolean }>;
  /** Check latest.json; download + verify a newer bundle in the background.
   *  A download only takes effect on the next cold start. */
  sync(): Promise<SyncResult>;
}

export interface LiveUpdaterOptions {
  plugin: LiveUpdatePluginApi;
  version: string;
  isNative: boolean;
  now?: () => number;
  /** Resume checks closer together than this are skipped. */
  minCheckIntervalMs?: number;
}

export const DEFAULT_MIN_CHECK_INTERVAL_MS = 10 * 60 * 1000;

export function createLiveUpdater({
  plugin,
  version,
  isNative,
  now = Date.now,
  minCheckIntervalMs = DEFAULT_MIN_CHECK_INTERVAL_MS,
}: LiveUpdaterOptions) {
  let readySent = false;
  let lastCheck = Number.NEGATIVE_INFINITY;
  let inflight: Promise<SyncResult> | null = null;

  return {
    /** Once per page load, after the app has rendered. Never throws. */
    async markReady(): Promise<boolean> {
      if (!isNative || readySent) return false;
      readySent = true;
      try {
        return (await plugin.notifyAppReady({ version })).confirmed;
      } catch {
        return false;
      }
    },

    /** Start a background check unless one ran recently (or is running).
     *  Never throws; null = skipped. */
    async check(force = false): Promise<SyncResult | null> {
      if (!isNative) return null;
      if (inflight) return inflight;
      if (!force && now() - lastCheck < minCheckIntervalMs) return null;
      lastCheck = now();
      inflight = plugin
        .sync()
        .catch((error: unknown): SyncResult => ({ status: "error", error: String(error) }))
        .finally(() => {
          inflight = null;
        });
      return inflight;
    },
  };
}
