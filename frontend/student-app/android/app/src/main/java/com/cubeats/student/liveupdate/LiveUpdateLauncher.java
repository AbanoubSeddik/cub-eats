package com.cubeats.student.liveupdate;

import android.app.Activity;
import android.content.Context;
import android.content.SharedPreferences;
import android.content.pm.ApplicationInfo;
import android.content.pm.PackageInfo;
import android.os.Build;
import android.util.Log;
import java.io.File;

/**
 * Picks the web bundle for this process, before the Capacitor Bridge
 * starts: built-in assets, the last confirmed download, or a newly
 * downloaded one on trial. It tells the Bridge through Capacitor's own
 * persisted base path (SharedPreferences "CapWebViewSettings" /
 * "serverBasePath", read in Bridge.loadWebView), so no Capacitor internals
 * are patched. Called from MainActivity.onCreate before super.onCreate.
 */
public final class LiveUpdateLauncher {
    static final String TAG = "LiveUpdate";
    static final String APP_ID = "com.cubeats.student";
    static final String CHANNEL = "student";
    // Same values as com.getcapacitor.plugin.WebView.WEBVIEW_PREFS_NAME / CAP_SERVER_PATH.
    private static final String CAP_PREFS = "CapWebViewSettings";
    private static final String CAP_SERVER_PATH = "serverBasePath";

    private static boolean prepared;  // once per process, not per Activity re-creation

    private LiveUpdateLauncher() {}

    static LiveUpdateCore.Store store(Context context) {
        return new LiveUpdateCore.Store(new File(context.getFilesDir(), "live-update"));
    }

    static String nativeVersion(Context context) {
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            return info.versionName != null ? info.versionName : "0";
        } catch (Exception e) {
            return "0";
        }
    }

    /** Changes with every Play Store build (same inputs as Capacitor's own isNewBinary). */
    @SuppressWarnings("deprecation")  // versionCode: only used below API 28
    static String nativeBuild(Context context) {
        try {
            PackageInfo info = context.getPackageManager().getPackageInfo(context.getPackageName(), 0);
            long code = Build.VERSION.SDK_INT >= 28 ? info.getLongVersionCode() : info.versionCode;
            return (info.versionName != null ? info.versionName : "0") + "(" + code + ")";
        } catch (Exception e) {
            return "0(0)";
        }
    }

    static boolean isDebuggable(Context context) {
        return (context.getApplicationInfo().flags & ApplicationInfo.FLAG_DEBUGGABLE) != 0;
    }

    public static synchronized void prepareLaunch(Context context) {
        if (prepared) return;
        prepared = true;
        SharedPreferences prefs = context.getSharedPreferences(CAP_PREFS, Activity.MODE_PRIVATE);
        try {
            LiveUpdateCore.Store store = store(context);
            LiveUpdateCore.Launch launch = LiveUpdateCore.launch(store.loadState(), nativeBuild(context), store);
            store.saveState(launch.state);
            store.cleanup(launch.state);
            if (launch.bundle != null) {
                String path = store.bundleDir(launch.bundle).getAbsolutePath();
                prefs.edit().putString(CAP_SERVER_PATH, path).commit();
                Log.i(TAG, "launching bundle " + launch.bundle.version + (launch.bundle.equals(launch.state.trial) ? " (trial)" : ""));
                return;
            }
        } catch (Exception e) {
            // Can't record a trial → can't roll it back safely: built-in bundle.
            Log.e(TAG, "cannot prepare launch; using the built-in bundle", e);
        }
        prefs.edit().remove(CAP_SERVER_PATH).commit();
    }
}
