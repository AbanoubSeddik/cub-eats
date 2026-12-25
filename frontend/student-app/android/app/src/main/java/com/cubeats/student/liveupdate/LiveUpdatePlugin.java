package com.cubeats.student.liveupdate;

import android.util.Log;
import com.getcapacitor.JSObject;
import com.getcapacitor.Plugin;
import com.getcapacitor.PluginCall;
import com.getcapacitor.PluginMethod;
import com.getcapacitor.annotation.CapacitorPlugin;
import java.io.IOException;
import java.io.InputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.util.concurrent.Executors;
import java.util.concurrent.ScheduledExecutorService;
import java.util.concurrent.ScheduledFuture;
import java.util.concurrent.TimeUnit;
import org.json.JSONObject;

/**
 * Live updates — the Capacitor plugin (JS name "LiveUpdate"). Logic is in
 * LiveUpdateCore; this is the Android glue (config, HTTPS, timer, WebView
 * base path). See CLAUDE.md "Live updates & feature flags".
 *
 * Config (capacitor.config.ts → plugins.LiveUpdate, inside the signed APK,
 * not changeable by a downloaded bundle): updateUrl, publicKey (base64 raw
 * Ed25519; empty → disabled), appReadyTimeoutMs (default 10000).
 */
@CapacitorPlugin(name = "LiveUpdate")
public class LiveUpdatePlugin extends Plugin {
    // One thread: serialises every state read/write, sync and the timer.
    private final ScheduledExecutorService executor = Executors.newSingleThreadScheduledExecutor();
    private ScheduledFuture<?> trialTimeout;
    private boolean syncing;

    private LiveUpdateCore.Store store() {
        return LiveUpdateLauncher.store(getContext());
    }

    private boolean debug() {
        return LiveUpdateLauncher.isDebuggable(getContext());
    }

    private String updateUrl() {
        String raw = getConfig().getString("updateUrl", "");
        while (raw.endsWith("/")) raw = raw.substring(0, raw.length() - 1);
        return LiveUpdateCore.isAllowedUpdateUrl(raw, debug()) ? raw : null;
    }

    private byte[] publicKey() {
        String raw = getConfig().getString("publicKey", "");
        byte[] key = raw.isEmpty() ? null : LiveUpdateCore.Base64Strict.decode(raw);
        return key != null && key.length == 32 ? key : null;
    }

    @Override
    public void load() {
        final int timeoutMs = Math.max(2000, getConfig().getInt("appReadyTimeoutMs", 10000));
        executor.execute(() -> {
            if (store().loadState().trial != null) {
                trialTimeout = executor.schedule(this::trialDidTimeOut, timeoutMs, TimeUnit.MILLISECONDS);
            }
        });
    }

    @PluginMethod
    public void getState(PluginCall call) {
        executor.execute(() -> {
            LiveUpdateCore.State state = store().loadState();
            JSObject ret = new JSObject();
            ret.put("enabled", updateUrl() != null && publicKey() != null);
            ret.put("nativeVersion", LiveUpdateLauncher.nativeVersion(getContext()));
            ret.put("currentVersion", state.current != null ? state.current.version : JSONObject.NULL);
            ret.put("pendingVersion", state.pending != null ? state.pending.version : JSONObject.NULL);
            ret.put("trialVersion", state.trial != null ? state.trial.version : JSONObject.NULL);
            call.resolve(ret);
        });
    }

    @PluginMethod
    public void notifyAppReady(PluginCall call) {
        final String version = call.getString("version", "");
        executor.execute(() -> {
            LiveUpdateCore.Store store = store();
            LiveUpdateCore.State next = LiveUpdateCore.appReady(store.loadState(), version);
            boolean confirmed = next != null;
            if (confirmed) {
                if (trialTimeout != null) trialTimeout.cancel(false);
                trialTimeout = null;
                try {
                    store.saveState(next);
                    store.cleanup(next);
                } catch (IOException e) {
                    Log.e(LiveUpdateLauncher.TAG, "cannot save state", e);
                }
            }
            JSObject ret = new JSObject();
            ret.put("confirmed", confirmed);
            call.resolve(ret);
        });
    }

    @PluginMethod
    public void sync(PluginCall call) {
        final String base = updateUrl();
        final byte[] key = publicKey();
        if (base == null || key == null) {
            call.resolve(status("disabled", null));
            return;
        }
        executor.execute(() -> {
            if (syncing) {
                call.resolve(status("busy", null));
                return;
            }
            syncing = true;
            try {
                call.resolve(runSync(base, key));
            } catch (Exception e) {
                Log.w(LiveUpdateLauncher.TAG, "sync failed: " + e.getMessage());
                JSObject ret = status("error", null);
                ret.put("error", String.valueOf(e.getMessage()));
                call.resolve(ret);
            } finally {
                syncing = false;
            }
        });
    }

    private JSObject runSync(String base, byte[] key) throws Exception {
        final boolean debug = debug();
        byte[] envelope = fetch(base + "/latest.json", LiveUpdateCore.MAX_ENVELOPE_BYTES, false, debug);
        LiveUpdateCore.Manifest manifest = LiveUpdateCore.verifyEnvelope(
            envelope, key, LiveUpdateLauncher.APP_ID, LiveUpdateLauncher.CHANNEL
        );
        long builtinSeq;
        try (InputStream stamp = getContext().getAssets().open("public/cubeats-bundle.json")) {
            builtinSeq = LiveUpdateCore.builtinSequence(stamp);
        } catch (IOException e) {
            builtinSeq = 0;
        }
        LiveUpdateCore.Store store = store();
        LiveUpdateCore.Decision decision = LiveUpdateCore.shouldDownload(
            store.loadState(), builtinSeq, manifest, LiveUpdateLauncher.nativeVersion(getContext())
        );
        switch (decision) {
            case UP_TO_DATE:
                return status("up_to_date", null);
            case INCOMPATIBLE:
                return status("incompatible", manifest.version);
            case KNOWN_BAD:
                return status("known_bad", manifest.version);
            default:
                break;
        }
        // Validated paths only contain [A-Za-z0-9._@+~-] and '/': no escaping needed.
        String filesBase = base + "/" + manifest.version + "/files";
        LiveUpdateCore.BundleRef ref = store.install(manifest, filesBase, (url, size) -> fetch(url, size, true, debug));
        LiveUpdateCore.State next = LiveUpdateCore.downloaded(store.loadState(), ref);
        store.saveState(next);
        store.cleanup(next);
        Log.i(LiveUpdateLauncher.TAG, ref.version + " downloaded; applies on next launch");
        return status("downloaded", ref.version);
    }

    private static JSObject status(String status, String version) {
        JSObject ret = new JSObject();
        ret.put("status", status);
        if (version != null) ret.put("version", version);
        return ret;
    }

    /** HTTPS GET with a hard size cap; redirects refused. */
    @SuppressWarnings("deprecation")  // new URL(String): the standard API on Android
    static byte[] fetch(String url, int maxBytes, boolean exact, boolean debug) throws IOException {
        if (!LiveUpdateCore.isAllowedUpdateUrl(url, debug)) throw new IOException("refusing non-https URL");
        HttpURLConnection conn = (HttpURLConnection) new URL(url).openConnection();
        conn.setInstanceFollowRedirects(false);
        conn.setUseCaches(false);
        conn.setConnectTimeout(15000);
        conn.setReadTimeout(30000);
        try {
            int code = conn.getResponseCode();
            if (code != 200) throw new IOException("HTTP " + code);
            if (conn.getContentLengthLong() > maxBytes && conn.getContentEncoding() == null) throw new IOException("response too large");
            byte[] data;
            try (InputStream in = conn.getInputStream()) {
                data = LiveUpdateCore.readCapped(in, maxBytes);
            }
            if (exact && data.length != maxBytes) throw new IOException("size mismatch");
            return data;
        } finally {
            conn.disconnect();
        }
    }

    private void trialDidTimeOut() {
        trialTimeout = null;
        LiveUpdateCore.Store store = store();
        LiveUpdateCore.Launch rollback = LiveUpdateCore.trialTimedOut(store.loadState(), store);
        try {
            store.saveState(rollback.state);
        } catch (IOException e) {
            Log.e(LiveUpdateLauncher.TAG, "cannot save state", e);
        }
        Log.w(LiveUpdateLauncher.TAG, "bundle did not call notifyAppReady in time; rolling back");
        final String path = rollback.bundle != null ? store.bundleDir(rollback.bundle).getAbsolutePath() : null;
        getActivity().runOnUiThread(() -> {
            if (path != null) bridge.setServerBasePath(path);
            else bridge.setServerAssetPath("public");
        });
    }
}
