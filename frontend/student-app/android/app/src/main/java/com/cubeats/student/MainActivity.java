package com.cubeats.student;

import android.os.Bundle;
import com.cubeats.student.liveupdate.LiveUpdateLauncher;
import com.cubeats.student.liveupdate.LiveUpdatePlugin;
import com.getcapacitor.BridgeActivity;

public class MainActivity extends BridgeActivity {
    @Override
    public void onCreate(Bundle savedInstanceState) {
        // App-local plugin (Capacitor docs: register before super.onCreate).
        registerPlugin(LiveUpdatePlugin.class);
        // Choose the web bundle (built-in / downloaded / trial) before the
        // Bridge reads its base path. See liveupdate/LiveUpdateLauncher.
        LiveUpdateLauncher.prepareLaunch(this);
        super.onCreate(savedInstanceState);
    }
}
