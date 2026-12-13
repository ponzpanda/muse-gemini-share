package app.muse.bandlimiter;

import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.net.ConnectivityManager;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.VpnService;

public final class BootReceiver extends BroadcastReceiver {
    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Prefs.enabled(context)) return;
        int mode = Prefs.mode(context);
        if (mode == Prefs.MODE_OFF) return;
        if (mode == Prefs.MODE_AUTO) {
            // On an unmetered network the service would start only to stop
            // the VPN again; skip the pointless start.
            ConnectivityManager cm = context.getSystemService(ConnectivityManager.class);
            Network n = cm == null ? null : cm.getActiveNetwork();
            NetworkCapabilities caps = n == null || cm == null ? null : cm.getNetworkCapabilities(n);
            if (caps != null && caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)) return;
        }
        // Only restart if VPN consent was already granted before reboot.
        if (VpnService.prepare(context) != null) return;
        context.startService(new Intent(context, LimiterVpnService.class));
    }
}
