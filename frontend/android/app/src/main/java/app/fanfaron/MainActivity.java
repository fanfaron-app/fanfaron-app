package app.fanfaron;

import android.os.Bundle;

import androidx.activity.EdgeToEdge;

import com.getcapacitor.BridgeActivity;

import app.fanfaron.plugins.smsretriever.SmsRetrieverPlugin;

public class MainActivity extends BridgeActivity {

    @Override
    public void onCreate(Bundle savedInstanceState) {
        // Before super.onCreate: the bridge is built there and only picks up what
        // is registered by then. This plugin is local to the app rather than an npm
        // package, so the generated capacitor.settings.gradle knows nothing about
        // it and there is no other place it could be wired.
        registerPlugin(SmsRetrieverPlugin.class);
        super.onCreate(savedInstanceState);
        // Capacitor 9 asks for it: the SystemBars plugin hands the insets to the
        // page as CSS (insetsHandling 'css' in capacitor.config.ts) only once
        // the app draws behind the system bars.
        EdgeToEdge.enable(this);
    }
}
