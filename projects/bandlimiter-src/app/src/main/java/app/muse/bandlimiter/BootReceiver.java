package app.muse.bandlimiter;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.VpnService;
import android.util.Log;

public final class BootReceiver extends BroadcastReceiver {
    private static final String TAG = "BandLimiter";

    @Override
    public void onReceive(Context context, Intent intent) {
        if (intent == null || !Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            return;
        }
        if (!Prefs.enabled(context)) {
            return;
        }
        if (Prefs.mode(context) == Prefs.MODE_OFF) {
            return;
        }
        // Only restart if VPN consent was already granted before reboot.
        if (VpnService.prepare(context) != null) {
            return;
        }
        // Always start the foreground monitoring service even on Wi-Fi so that
        // NetworkCallback is registered and automatic Wi-Fi -> mobile switching works.
        try {
            context.startForegroundService(new Intent(context, LimiterVpnService.class));
        } catch (RuntimeException e) {
            Log.w(TAG, "Failed to start LimiterVpnService on boot", e);
        }
    }
}
