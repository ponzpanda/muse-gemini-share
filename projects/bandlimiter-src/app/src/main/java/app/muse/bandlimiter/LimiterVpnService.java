package app.muse.bandlimiter;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.VpnService;
import android.os.Build;
import android.os.ParcelFileDescriptor;
import android.util.Log;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.Locale;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

import app.bandlimiter.TunEngine;

public final class LimiterVpnService extends VpnService {
    private static final String CHANNEL = "limiter";
    private static final int NOTIF_ID = 1;
    public static final String ACTION_STOP = "app.muse.bandlimiter.STOP";

    private SocksServer socks;
    private volatile boolean vpnUp = false;
    private volatile Boolean lastMetered = null;
    private Thread fgThread;
    private Thread statsThread;
    private volatile String lastFgPkg = Prefs.PKG_BRAVE;
    private volatile long appliedRateBps = -1;
    private ConnectivityManager.NetworkCallback netCallback;

    // ---------------- lifecycle ----------------

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_STOP.equals(intent.getAction())) {
            Prefs.get(this).edit().putBoolean(Prefs.KEY_ENABLED, false).apply();
            stopVpn();
            stopSelf();
            return START_NOT_STICKY;
        }
        // targetSdk 35 requires an explicit FGS type (MissingForegroundServiceTypeException otherwise).
        startForeground(NOTIF_ID, buildNotification("監視中"),
                android.content.pm.ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        registerNetCallback();
        evaluate();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        stopVpn();
        unregisterNetCallback();
        super.onDestroy();
    }

    @Override
    public void onRevoke() {
        Prefs.get(this).edit().putBoolean(Prefs.KEY_ENABLED, false).apply();
        stopVpn();
        stopSelf();
        super.onRevoke();
    }

    private Notification buildNotification(String text) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm.getNotificationChannel(CHANNEL) == null) {
            NotificationChannel ch = new NotificationChannel(CHANNEL, "帯域制限", NotificationManager.IMPORTANCE_MIN);
            nm.createNotificationChannel(ch);
        }
        PendingIntent pi = PendingIntent.getActivity(this, 0,
                new Intent(this, MainActivity.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stopPi = PendingIntent.getService(this, 1,
                new Intent(this, LimiterVpnService.class).setAction(ACTION_STOP),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
                .setContentTitle("BandLimiter")
                .setContentText(text)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentIntent(pi)
                .addAction(new Notification.Action.Builder(null, "停止", stopPi).build())
                .setOngoing(true)
                .build();
    }

    private void setStatus(String s) {
        Prefs.get(this).edit().putString(Prefs.KEY_STATUS, s).apply();
        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.notify(NOTIF_ID, buildNotification(s));
    }

    // ---------------- network monitoring ----------------

    private void registerNetCallback() {
        if (netCallback != null) return;
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        netCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                boolean metered = !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
                if (lastMetered == null || lastMetered != metered) {
                    lastMetered = metered;
                    evaluate();
                }
            }

            @Override
            public void onLost(Network network) {
                lastMetered = null;
            }
        };
        cm.registerDefaultNetworkCallback(netCallback);
    }

    private void unregisterNetCallback() {
        if (netCallback == null) return;
        try {
            getSystemService(ConnectivityManager.class).unregisterNetworkCallback(netCallback);
        } catch (Exception ignored) {}
        netCallback = null;
    }

    private boolean isMeteredNow() {
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        Network n = cm.getActiveNetwork();
        if (n == null) return false;
        NetworkCapabilities caps = cm.getNetworkCapabilities(n);
        if (caps == null) return false;
        return !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
    }

    /** Decides whether the VPN should be up, from prefs + current network. */
    private synchronized void evaluate() {
        if (!Prefs.enabled(this)) {
            stopVpn();
            return;
        }
        int mode = Prefs.mode(this);
        boolean want;
        if (mode == Prefs.MODE_ALWAYS) {
            want = true;
        } else if (mode == Prefs.MODE_OFF) {
            want = false;
        } else {
            want = isMeteredNow();
        }
        if (want) {
            startVpn();
        } else {
            stopVpn();
            setStatus(mode == Prefs.MODE_OFF ? "制限解除モード（VPN停止）" : "Wi-Fi等のため無制限（VPN停止）");
        }
    }

    // ---------------- VPN up/down ----------------

    private boolean isInstalled(String pkg) {
        try {
            getPackageManager().getPackageInfo(pkg, 0);
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    private String defaultDns() {
        try {
            ConnectivityManager cm = getSystemService(ConnectivityManager.class);
            LinkProperties lp = cm.getLinkProperties(cm.getActiveNetwork());
            if (lp != null && !lp.getDnsServers().isEmpty()) {
                return lp.getDnsServers().get(0).getHostAddress();
            }
        } catch (Exception ignored) {}
        return "8.8.8.8";
    }

    private synchronized void startVpn() {
        if (vpnUp) return;
        boolean brave = isInstalled(Prefs.PKG_BRAVE);
        boolean x = isInstalled(Prefs.PKG_X);
        if (!brave && !x) {
            setStatus("対象アプリ（Brave / X）が見つかりません");
            return;
        }
        try {
            socks = new SocksServer();
            applyRateForForeground();
            int port = socks.start();

            Builder b = new Builder();
            b.setSession("BandLimiter");
            b.setMtu(1500);
            b.addAddress("172.19.0.1", 30);
            b.addRoute("0.0.0.0", 0);
            b.addDnsServer(defaultDns());
            if (brave) b.addAllowedApplication(Prefs.PKG_BRAVE);
            if (x) b.addAllowedApplication(Prefs.PKG_X);
            b.setConfigureIntent(PendingIntent.getActivity(this, 0,
                    new Intent(this, MainActivity.class),
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));
            ParcelFileDescriptor pfd = b.establish();
            if (pfd == null) {
                setStatus("VPNを確立できませんでした");
                socks.stop();
                socks = null;
                return;
            }
            int fd = pfd.detachFd();
            int rc = TunEngine.nativeStart(fd, "socks5://127.0.0.1:" + port, 1500, "info");
            if (rc != 0) {
                setStatus("エンジン起動失敗 (rc=" + rc + ")");
                socks.stop();
                socks = null;
                return;
            }
            vpnUp = true;
            setStatus("制限中（従量回線）");
            startFgWatcher();
            startStatsWriter();
        } catch (Exception e) {
            setStatus("起動エラー: " + e.getMessage());
            if (socks != null) {
                socks.stop();
                socks = null;
            }
        }
    }

    private synchronized void stopVpn() {
        if (fgThread != null) {
            fgThread.interrupt();
            fgThread = null;
        }
        if (statsThread != null) {
            statsThread.interrupt();
            statsThread = null;
        }
        if (vpnUp) {
            try { TunEngine.nativeStop(); } catch (Throwable ignored) {}
            vpnUp = false;
        }
        if (socks != null) {
            socks.stop();
            socks = null;
        }
        appliedRateBps = -1;
        Prefs.get(this).edit().putInt(Prefs.KEY_CUR_KBPS, 0).apply();
    }

    // ---------------- per-app rate via foreground detection ----------------

    private void applyRateForForeground() {
        if (socks == null) return;
        int kbps;
        if (Prefs.PKG_X.equals(lastFgPkg)) {
            kbps = Prefs.xKbps(this);
        } else {
            kbps = Prefs.braveKbps(this);
        }
        long bps = kbps * 1000L / 8;
        if (bps != appliedRateBps) {
            appliedRateBps = bps;
            socks.setRateBps(bps);
            Prefs.get(this).edit().putInt(Prefs.KEY_CUR_KBPS, kbps).apply();
        }
    }

    private static final Pattern TOP_PKG = Pattern.compile("topResumedActivity=ActivityRecord\\{\\S+ u0 ([a-zA-Z0-9_.]+)/");

    private String detectForeground() {
        Process p = null;
        try {
            p = Runtime.getRuntime().exec(new String[]{"/system/bin/dumpsys", "activity", "activities"});
            final Process proc = p;
            StringBuilder sb = new StringBuilder();
            Thread drain = new Thread(() -> {
                try (BufferedReader r = new BufferedReader(new InputStreamReader(proc.getInputStream()))) {
                    String line;
                    while ((line = r.readLine()) != null) {
                        if (line.contains("topResumedActivity")) sb.append(line).append('\n');
                    }
                } catch (Exception ignored) {}
            });
            drain.start();
            if (!p.waitFor(8, TimeUnit.SECONDS)) {
                p.destroyForcibly();
                Log.w("BandLimiter", "fg detect timed out; keeping previous rate");
                return null;
            }
            drain.join(1000);
            Matcher m = TOP_PKG.matcher(sb.toString());
            if (m.find()) return m.group(1);
            return null;
        } catch (Exception e) {
            // Detection failure (e.g. DUMP permission missing) must not be
            // indistinguishable from "no target app in foreground".
            Log.w("BandLimiter", "fg detect failed; keeping previous rate", e);
            return null;
        } finally {
            if (p != null) p.destroy();
        }
    }

    private void startFgWatcher() {
        fgThread = new Thread(() -> {
            while (!Thread.currentThread().isInterrupted() && vpnUp) {
                String fg = detectForeground();
                if (fg != null && (fg.equals(Prefs.PKG_BRAVE) || fg.equals(Prefs.PKG_X))) {
                    lastFgPkg = fg;
                }
                applyRateForForeground();
                try {
                    Thread.sleep(5000);
                } catch (InterruptedException e) {
                    return;
                }
            }
        }, "fg-watcher");
        fgThread.start();
    }

    // ---------------- stats ----------------

    private void startStatsWriter() {
        statsThread = new Thread(() -> {
            long lastTotal = 0;
            while (!Thread.currentThread().isInterrupted() && vpnUp) {
                try {
                    Thread.sleep(60000);
                } catch (InterruptedException e) {
                    return;
                }
                if (socks == null) continue;
                long total = socks.getBytesDown() + socks.getBytesUp();
                long delta = total - lastTotal;
                lastTotal = total;
                String today = new SimpleDateFormat("yyyy-MM-dd", Locale.US).format(new Date());
                android.content.SharedPreferences sp = Prefs.get(this);
                long todayBytes = sp.getLong(Prefs.KEY_TODAY_BYTES, 0);
                if (!today.equals(sp.getString(Prefs.KEY_TODAY_DATE, ""))) {
                    todayBytes = 0;
                }
                sp.edit()
                        .putLong(Prefs.KEY_SESSION_BYTES, total)
                        .putLong(Prefs.KEY_TODAY_BYTES, todayBytes + Math.max(0, delta))
                        .putString(Prefs.KEY_TODAY_DATE, today)
                        .apply();
            }
        }, "stats-writer");
        statsThread.start();
    }
}
