import type { CapacitorConfig } from '@capacitor/cli';

// Live updates (signed web bundles, see CLAUDE.md "Live updates & feature
// flags"). Paste the output of `python scripts/live_update.py keygen` here
// (public key only — it is not a secret). Empty = live updates disabled.
// The env overrides exist for local simulator testing only.
const LIVE_UPDATE_PUBLIC_KEY = '';
const LIVE_UPDATE_URL = 'https://api.cubeats.de/bundles/student';

const config: CapacitorConfig = {
  appId: 'com.cubeats.student',
  appName: 'CUB Eats',
  webDir: 'dist',
  plugins: {
    LiveUpdate: {
      updateUrl: process.env.LIVE_UPDATE_URL ?? LIVE_UPDATE_URL,
      publicKey: process.env.LIVE_UPDATE_PUBLIC_KEY ?? LIVE_UPDATE_PUBLIC_KEY,
      appReadyTimeoutMs: 10000,
    },
  },
};

export default config;
