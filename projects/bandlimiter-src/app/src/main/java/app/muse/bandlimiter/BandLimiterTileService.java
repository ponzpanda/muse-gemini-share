package app.muse.bandlimiter;

import android.app.PendingIntent;
import android.content.ComponentName;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.VpnService;
import android.os.Build;
import android.service.quicksettings.Tile;
import android.service.quicksettings.TileService;
import android.util.Log;

public final class BandLimiterTileService extends TileService {
    private static final String TAG = "BandLimiter";

    public static void requestTileUpdate(Context context) {
        if (context == null) return;
        try {
            TileService.requestListeningState(
                    context.getApplicationContext(),
                    new ComponentName(context.getApplicationContext(), BandLimiterTileService.class));
        } catch (Exception ignored) {
            // Best-effort refresh when QS tile is pinned.
        }
    }

    @Override
    public void onStartListening() {
        super.onStartListening();
        updateTileState();
    }

    @Override
    public void onClick() {
        super.onClick();
        if (isLocked()) {
            unlockAndRun(this::handleTileClick);
        } else {
            handleTileClick();
        }
    }

    private void handleTileClick() {
        SharedPreferences sp = Prefs.get(this);
        boolean enabled = Prefs.enabled(this);
        int curMode = Prefs.mode(this);

        boolean nextEnabled;
        int nextMode;
        if (!enabled) {
            nextEnabled = true;
            nextMode = Prefs.MODE_AUTO;
        } else if (curMode == Prefs.MODE_AUTO) {
            nextEnabled = true;
            nextMode = Prefs.MODE_ALWAYS;
        } else if (curMode == Prefs.MODE_ALWAYS) {
            nextEnabled = true;
            nextMode = Prefs.MODE_OFF;
        } else {
            nextEnabled = false;
            nextMode = Prefs.MODE_AUTO;
        }

        if (!RatePolicy.shouldRunService(nextEnabled, nextMode)) {
            String status = nextEnabled ? "制限解除モード（VPN停止）" : "停止中";
            sp.edit()
                    .putBoolean(Prefs.KEY_ENABLED, nextEnabled)
                    .putInt(Prefs.KEY_MODE, nextMode)
                    .putString(Prefs.KEY_STATUS, status)
                    .putInt(Prefs.KEY_CUR_KBPS, 0)
                    .putString(Prefs.KEY_CUR_PKG, "")
                    .apply();
            stopService(new Intent(this, LimiterVpnService.class));
            updateTileState();
            return;
        }

        // If VPN consent has not been granted yet, open MainActivity to request it.
        if (VpnService.prepare(this) != null) {
            sp.edit().putInt(Prefs.KEY_MODE, nextMode).apply();
            launchMainActivityForStart();
            updateTileState();
            return;
        }

        sp.edit()
                .putBoolean(Prefs.KEY_ENABLED, true)
                .putInt(Prefs.KEY_MODE, nextMode)
                .apply();
        try {
            startForegroundService(new Intent(this, LimiterVpnService.class));
        } catch (RuntimeException e) {
            Log.w(TAG, "Tile could not start service directly; opening MainActivity", e);
            launchMainActivityForStart();
        }
        updateTileState();
    }

    private void launchMainActivityForStart() {
        Intent launch = new Intent(this, MainActivity.class)
                .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK)
                .putExtra(MainActivity.EXTRA_START_FROM_TILE, true);
        if (Build.VERSION.SDK_INT >= 34) {
            PendingIntent pi = PendingIntent.getActivity(
                    this,
                    2,
                    launch,
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
            startActivityAndCollapse(pi);
        } else {
            startActivityAndCollapseLegacy(launch);
        }
    }

    @SuppressWarnings("deprecation")
    private void startActivityAndCollapseLegacy(Intent intent) {
        startActivityAndCollapse(intent);
    }

    private void updateTileState() {
        Tile tile = getQsTile();
        if (tile == null) return;

        SharedPreferences sp = Prefs.get(this);
        boolean enabled = Prefs.enabled(this);
        int mode = Prefs.mode(this);
        int curKbps = sp.getInt(Prefs.KEY_CUR_KBPS, 0);

        tile.setLabel("BandLimiter");
        if (!enabled) {
            tile.setState(Tile.STATE_INACTIVE);
            tile.setSubtitle("停止");
        } else if (mode == Prefs.MODE_OFF) {
            tile.setState(Tile.STATE_INACTIVE);
            tile.setSubtitle("解除");
        } else if (mode == Prefs.MODE_ALWAYS) {
            tile.setState(Tile.STATE_ACTIVE);
            tile.setSubtitle(curKbps > 0 ? ("ON固定 " + curKbps + "k") : "ON固定");
        } else {
            tile.setState(Tile.STATE_ACTIVE);
            tile.setSubtitle(curKbps > 0 ? ("自動 " + curKbps + "k") : "自動");
        }
        tile.updateTile();
    }
}
