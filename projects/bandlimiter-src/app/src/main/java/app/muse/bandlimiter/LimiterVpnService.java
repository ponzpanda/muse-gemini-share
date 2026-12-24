package app.muse.bandlimiter;

import android.app.AppOpsManager;
import android.app.KeyguardManager;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.usage.UsageEvents;
import android.app.usage.UsageStatsManager;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.pm.ServiceInfo;
import android.net.ConnectivityManager;
import android.net.LinkProperties;
import android.net.Network;
import android.net.NetworkCapabilities;
import android.net.NetworkRequest;
import android.net.VpnService;
import android.os.Build;
import android.os.Handler;
import android.os.Looper;
import android.os.ParcelFileDescriptor;
import android.os.PowerManager;
import android.util.Log;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.security.SecureRandom;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.Objects;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.ExecutorService;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

import app.bandlimiter.TunEngine;

public final class LimiterVpnService extends VpnService {
    private static final String TAG = "BandLimiter";
    private static final String CHANNEL = "limiter";
    private static final int NOTIF_ID = 1;

    public static final String ACTION_STOP = "app.muse.bandlimiter.STOP";
    public static final String ACTION_UPDATE_RATES = "app.muse.bandlimiter.UPDATE_RATES";
    public static final String ACTION_SWITCH_ENGINE = "app.muse.bandlimiter.SWITCH_ENGINE";

    // Flip to false if a future native libtun2socks.so regression ever requires No-Auth fallback.
    private static final boolean ENABLE_SOCKS_AUTH = true;

    private static final long NET_DEBOUNCE_MS = 1500L;
    private static final long USAGE_WINDOW_MS = 30_000L;
    private static final long USAGE_INITIAL_WINDOW_MS = 30L * 60_000L;
    private static final long STATS_INTERVAL_MS = 15_000L;
    private static final long DUMPSYS_TIMEOUT_SEC = 8L;

    private static final char[] HEX = "0123456789abcdef".toCharArray();

    private final ExecutorService vpnLifecycleExecutor = Executors.newSingleThreadExecutor(r -> {
        Thread t = new Thread(r, "vpn-lifecycle");
        t.setDaemon(false);
        return t;
    });
    private final Handler mainHandler = new Handler(Looper.getMainLooper());
    private final SecureRandom secureRandom = new SecureRandom();
    private final Object rateLock = new Object();
    private final Object statsLock = new Object();
    private final Object notifLock = new Object();

    private final AtomicLong vpnGeneration = new AtomicLong(0L);
    private final AtomicLong fgGeneration = new AtomicLong(0L);

    private volatile SocksServer socks;
    private volatile ParcelFileDescriptor directPfd;
    private volatile int activeEngine = RatePolicy.ENGINE_V1_SOCKS;
    private volatile boolean directSupportChecked = false;
    private volatile boolean directSupported = false;
    private volatile boolean telemetryV3Supported = false;
    private volatile boolean vpnUp = false;
    private volatile boolean serviceDestroyed = false;
    private volatile boolean inForeground = false;
    private volatile boolean screenInteractive = true;
    private volatile int lastStartId = -1;
    // Non-VPN underlying networks currently up (Wi-Fi / mobile), tracked via
    // a NOT_VPN NetworkCallback. The default network becomes our own VPN
    // while limiting, so it must never be used to judge metered state:
    // doing so hid Wi-Fi return events and kept limiting on Wi-Fi (v0.7 bug,
    // found 2026-12-21).
    private final ConcurrentHashMap<Network, NetworkCapabilities> underlyingNetworks =
            new ConcurrentHashMap<>();
    private volatile String currentDns = null;

    // Guarded by rateLock (read snapshot safe)
    private String lastFgPkg = null;
    private long appliedRateBps = -1L;
    private long appliedBurstBytes = -1L;
    private int appliedKbps = 0;
    private String appliedAppLabel = null;
    private String lastFgSourceWritten = null;
    private volatile int v1CurrentAppSlot = DailyStats.APP_OTHER;

    // Guarded by statsLock
    private long lastFlushedBytesDown = 0L;
    private long lastFlushedBytesUp = 0L;
    private long lastFlushedSessionBytes = 0L;
    private long lastFlushedDroppedUdp = 0L;
    private long lastFlushedDnsBypass = 0L;
    private long lastFlushedUidHits = 0L;
    private long lastFlushedUidFallbacks = 0L;
    private long lastFlushedFlows = 0L;
    private long lastFlushedActiveSec = 0L;
    private long lastFlushedBurstConsumed = 0L;
    private long lastFlushedBurstDepletions = 0L;
    private long lastFlushedWaitCapHits = 0L;
    private final long[][] lastFlushedPerUid = new long[DailyStats.APP_COUNT][TunEngine.UID_STAT_COUNT];
    private final int[] resolvedTargetUids = new int[] {
            android.os.Process.INVALID_UID,
            android.os.Process.INVALID_UID,
            android.os.Process.INVALID_UID
    };

    // Invoked from Go v2 direct engine once per new TCP/UDP flow via JNI.
    // Must never throw across the JNI boundary.
    private final TunEngine.UidResolver uidResolver = (proto, localIp, localPort, remoteIp, remotePort) -> {
        try {
            if (localIp == null || remoteIp == null) {
                return android.os.Process.INVALID_UID;
            }
            if (proto != android.system.OsConstants.IPPROTO_TCP
                    && proto != android.system.OsConstants.IPPROTO_UDP) {
                return android.os.Process.INVALID_UID;
            }
            ConnectivityManager cm = getSystemService(ConnectivityManager.class);
            if (cm == null) {
                return android.os.Process.INVALID_UID;
            }
            InetSocketAddress local = new InetSocketAddress(InetAddress.getByAddress(localIp), localPort);
            InetSocketAddress remote = new InetSocketAddress(InetAddress.getByAddress(remoteIp), remotePort);
            return cm.getConnectionOwnerUid(proto, local, remote);
        } catch (Throwable t) {
            return android.os.Process.INVALID_UID;
        }
    };

    private boolean isDirectV2Supported() {
        if (!directSupportChecked) {
            directSupported = TunEngine.isDirectSupported();
            telemetryV3Supported = TunEngine.isBurstAndTelemetrySupported();
            directSupportChecked = true;
        }
        return directSupported;
    }

    private boolean isTelemetryV3Supported() {
        if (!directSupportChecked) {
            isDirectV2Supported();
        }
        return telemetryV3Supported;
    }

    // Guarded by notifLock
    private String lastNotificationText = null;
    private String lastStatusWritten = null;

    // Managed on vpnLifecycleExecutor / fg control
    private volatile Thread fgThread;
    private volatile Thread statsThread;

    // Main-thread fields
    private ConnectivityManager.NetworkCallback netCallback;
    private BroadcastReceiver screenReceiver;
    private Runnable pendingEvalRunnable;

    public static boolean hasUsageStatsPermission(Context context) {
        if (context == null) return false;
        AppOpsManager appOps = context.getSystemService(AppOpsManager.class);
        if (appOps == null) return false;
        int uid = android.os.Process.myUid();
        String pkg = context.getPackageName();
        int mode = (Build.VERSION.SDK_INT >= 36)
                ? appOps.checkOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, uid, pkg)
                : unsafeCheckUsageOp(appOps, uid, pkg);
        if (mode == AppOpsManager.MODE_DEFAULT) {
            return context.checkCallingOrSelfPermission(android.Manifest.permission.PACKAGE_USAGE_STATS)
                    == PackageManager.PERMISSION_GRANTED;
        }
        return mode == AppOpsManager.MODE_ALLOWED;
    }

    @SuppressWarnings("deprecation")
    private static int unsafeCheckUsageOp(AppOpsManager appOps, int uid, String pkg) {
        return appOps.unsafeCheckOpNoThrow(AppOpsManager.OPSTR_GET_USAGE_STATS, uid, pkg);
    }

    // ---------------- lifecycle ----------------

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        lastStartId = startId;
        String action = intent != null ? intent.getAction() : null;
        if (ACTION_STOP.equals(action)) {
            final int stopStartId = startId;
            serviceDestroyed = true;
            cancelPendingEvaluate();
            Prefs.get(this).edit()
                    .putBoolean(Prefs.KEY_ENABLED, false)
                    .putString(Prefs.KEY_STATUS, "停止中")
                    .putInt(Prefs.KEY_CUR_KBPS, 0)
                    .putString(Prefs.KEY_CUR_PKG, "")
                    .apply();
            BandLimiterTileService.requestTileUpdate(this);
            submitLifecycle(() -> {
                stopVpnInternal("停止中");
                stopSelf(stopStartId);
            });
            return START_NOT_STICKY;
        }

        if (!RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
            final int stopStartId = startId;
            final String reason = !Prefs.enabled(this)
                    ? "停止中"
                    : "制限解除モード（VPN停止）";
            // Satisfy startForegroundService() contract before stopping self.
            ensureForeground(RatePolicy.fixedNotificationText(false));
            serviceDestroyed = true;
            cancelPendingEvaluate();
            BandLimiterTileService.requestTileUpdate(this);
            submitLifecycle(() -> {
                if (RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                    return;
                }
                stopVpnInternal(reason);
                stopSelf(stopStartId);
            });
            return START_NOT_STICKY;
        }

        serviceDestroyed = false;
        screenInteractive = isScreenInteractive();
        ensureForeground(RatePolicy.fixedNotificationText(vpnUp));
        registerNetCallback();
        registerScreenReceiver();

        if (ACTION_UPDATE_RATES.equals(action)) {
            submitLifecycle(() -> {
                if (serviceDestroyed) return;
                if (vpnUp) {
                    if (activeEngine == RatePolicy.ENGINE_V2_DIRECT) {
                        pushDirectPerUidRates(true);
                    } else {
                        applyRateForForeground(true);
                    }
                } else {
                    evaluateInternal();
                }
            });
            return START_STICKY;
        }

        if (ACTION_SWITCH_ENGINE.equals(action)) {
            cancelPendingEvaluate();
            submitLifecycle(this::evaluateInternal);
            return START_STICKY;
        }

        cancelPendingEvaluate();
        submitLifecycle(this::evaluateInternal);
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        serviceDestroyed = true;
        cancelPendingEvaluate();
        unregisterNetCallback();
        unregisterScreenReceiver();
        if (!vpnLifecycleExecutor.isShutdown()) {
            try {
                vpnLifecycleExecutor.execute(() -> stopVpnInternal(null));
            } catch (RuntimeException ignored) {
                // Executor already shutting down.
            }
            vpnLifecycleExecutor.shutdown();
            try {
                if (!vpnLifecycleExecutor.awaitTermination(1500L, TimeUnit.MILLISECONDS)) {
                    Log.w(TAG, "Timed out waiting for vpn-lifecycle shutdown");
                }
            } catch (InterruptedException e) {
                Thread.currentThread().interrupt();
            }
        }
        super.onDestroy();
    }

    @Override
    public void onRevoke() {
        serviceDestroyed = true;
        cancelPendingEvaluate();
        Prefs.get(this).edit()
                .putBoolean(Prefs.KEY_ENABLED, false)
                .putString(Prefs.KEY_STATUS, "VPN権限が解除されました")
                .putInt(Prefs.KEY_CUR_KBPS, 0)
                .putString(Prefs.KEY_CUR_PKG, "")
                .apply();
        BandLimiterTileService.requestTileUpdate(this);
        submitLifecycle(() -> {
            stopVpnInternal("VPN権限が解除されました");
            stopSelf();
        });
        super.onRevoke();
    }

    private void submitLifecycle(Runnable task) {
        if (vpnLifecycleExecutor.isShutdown()) return;
        try {
            vpnLifecycleExecutor.execute(task);
        } catch (RuntimeException e) {
            Log.w(TAG, "Lifecycle task rejected", e);
        }
    }

    private void ensureForeground(String initialText) {
        if (inForeground) return;
        // targetSdk 35 requires an explicit FGS type (MissingForegroundServiceTypeException otherwise).
        Notification notif = buildNotification(initialText);
        synchronized (notifLock) {
            lastNotificationText = initialText;
        }
        startForeground(NOTIF_ID, notif, ServiceInfo.FOREGROUND_SERVICE_TYPE_SPECIAL_USE);
        inForeground = true;
    }

    private Notification buildNotification(String text) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null && nm.getNotificationChannel(CHANNEL) == null) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL, "帯域制限", NotificationManager.IMPORTANCE_MIN);
            ch.setSound(null, null);
            ch.enableVibration(false);
            ch.enableLights(false);
            ch.setShowBadge(false);
            nm.createNotificationChannel(ch);
        }
        PendingIntent pi = PendingIntent.getActivity(
                this,
                0,
                new Intent(this, MainActivity.class),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        PendingIntent stopPi = PendingIntent.getService(
                this,
                1,
                new Intent(this, LimiterVpnService.class).setAction(ACTION_STOP),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL)
                .setContentTitle("BandLimiter")
                .setContentText(text)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentIntent(pi)
                .addAction(new Notification.Action.Builder((android.graphics.drawable.Icon) null, "停止", stopPi).build())
                .setOngoing(true)
                .setOnlyAlertOnce(true)
                .build();
    }

    private void setStatusAndNotification(String statusText, String notifText) {
        boolean statusChanged;
        boolean notifChanged;
        synchronized (notifLock) {
            statusChanged = statusText != null && !Objects.equals(lastStatusWritten, statusText);
            if (statusChanged) {
                lastStatusWritten = statusText;
            }
            notifChanged = notifText != null && !Objects.equals(lastNotificationText, notifText);
            if (notifChanged) {
                lastNotificationText = notifText;
            }
        }
        if (statusChanged) {
            Prefs.get(this).edit().putString(Prefs.KEY_STATUS, statusText).apply();
        }
        if (notifChanged && !serviceDestroyed) {
            NotificationManager nm = getSystemService(NotificationManager.class);
            if (nm != null) {
                nm.notify(NOTIF_ID, buildNotification(notifText));
            }
        }
    }

    private void setStatus(String s) {
        // Keep persistent notification strictly silent/fixed ("制限中" or "無制限").
        // Detailed status/rates/stats are displayed inside MainActivity only.
        setStatusAndNotification(s, RatePolicy.fixedNotificationText(vpnUp));
    }

    // ---------------- screen state monitoring ----------------

    private boolean isScreenInteractive() {
        PowerManager pm = getSystemService(PowerManager.class);
        return pm == null || pm.isInteractive();
    }

    private boolean isKeyguardLocked() {
        KeyguardManager km = getSystemService(KeyguardManager.class);
        return km != null && km.isKeyguardLocked();
    }

    private boolean isForegroundPollingAllowed() {
        return RatePolicy.canPollForeground(
                screenInteractive && isScreenInteractive(),
                isKeyguardLocked());
    }

    private void registerScreenReceiver() {
        if (screenReceiver != null) return;
        IntentFilter filter = new IntentFilter();
        filter.addAction(Intent.ACTION_SCREEN_OFF);
        filter.addAction(Intent.ACTION_SCREEN_ON);
        filter.addAction(Intent.ACTION_USER_PRESENT);
        screenReceiver = new BroadcastReceiver() {
            @Override
            public void onReceive(Context context, Intent intent) {
                if (intent == null || serviceDestroyed) return;
                String act = intent.getAction();
                if (Intent.ACTION_SCREEN_OFF.equals(act)) {
                    screenInteractive = false;
                    stopFgWatcher();
                    submitLifecycle(() -> {
                        if (!vpnUp || serviceDestroyed) return;
                        if (!RatePolicy.needsForegroundPolling(activeEngine)) return;
                        synchronized (rateLock) {
                            lastFgPkg = null;
                        }
                        applyRateForForeground(false);
                    });
                } else if (Intent.ACTION_SCREEN_ON.equals(act)) {
                    screenInteractive = true;
                    submitLifecycle(() -> {
                        if (!vpnUp || serviceDestroyed) return;
                        if (!RatePolicy.needsForegroundPolling(activeEngine)) return;
                        // BLR-06: Do not start foreground polling while lock screen
                        // (keyguard) is active; wait for ACTION_USER_PRESENT.
                        if (isForegroundPollingAllowed()) {
                            startFgWatcher(vpnGeneration.get());
                        } else {
                            synchronized (rateLock) {
                                lastFgPkg = null;
                            }
                            applyRateForForeground(false);
                        }
                    });
                } else if (Intent.ACTION_USER_PRESENT.equals(act)) {
                    screenInteractive = isScreenInteractive();
                    submitLifecycle(() -> {
                        if (!vpnUp || serviceDestroyed) return;
                        if (!RatePolicy.needsForegroundPolling(activeEngine)) return;
                        if (isForegroundPollingAllowed()) {
                            startFgWatcher(vpnGeneration.get());
                        }
                    });
                }
            }
        };
        if (Build.VERSION.SDK_INT >= 33) {
            registerReceiver(screenReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
        } else {
            registerReceiver(screenReceiver, filter);
        }
    }

    private void unregisterScreenReceiver() {
        if (screenReceiver == null) return;
        try {
            unregisterReceiver(screenReceiver);
        } catch (Exception ignored) {
            // Receiver may not be registered.
        }
        screenReceiver = null;
    }

    // ---------------- network monitoring ----------------

    private void scheduleDebouncedEvaluate() {
        mainHandler.post(() -> {
            if (serviceDestroyed) return;
            if (pendingEvalRunnable != null) {
                mainHandler.removeCallbacks(pendingEvalRunnable);
            }
            pendingEvalRunnable = () -> {
                pendingEvalRunnable = null;
                if (!serviceDestroyed) {
                    submitLifecycle(this::evaluateInternal);
                }
            };
            mainHandler.postDelayed(pendingEvalRunnable, NET_DEBOUNCE_MS);
        });
    }

    private void cancelPendingEvaluate() {
        mainHandler.post(() -> {
            if (pendingEvalRunnable != null) {
                mainHandler.removeCallbacks(pendingEvalRunnable);
                pendingEvalRunnable = null;
            }
        });
    }

    private boolean isVpnTransport(ConnectivityManager cm, Network network) {
        if (cm == null || network == null) return false;
        NetworkCapabilities caps = cm.getNetworkCapabilities(network);
        return caps != null && caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN);
    }

    private void registerNetCallback() {
        if (netCallback != null) return;
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        if (cm == null) return;
        netCallback = new ConnectivityManager.NetworkCallback() {
            @Override
            public void onAvailable(Network network) {
                NetworkCapabilities caps = cm.getNetworkCapabilities(network);
                if (caps == null || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return;
                underlyingNetworks.put(network, caps);
                scheduleDebouncedEvaluate();
            }

            @Override
            public void onCapabilitiesChanged(Network network, NetworkCapabilities caps) {
                if (caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return;
                NetworkCapabilities prev = underlyingNetworks.put(network, caps);
                // Signal-strength-only updates arrive often; re-evaluate only
                // when the judgement inputs (metered / validated) change.
                if (prev == null
                        || prev.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
                                != caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED)
                        || prev.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)
                                != caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED)) {
                    scheduleDebouncedEvaluate();
                }
            }

            @Override
            public void onLinkPropertiesChanged(Network network, LinkProperties lp) {
                if (isVpnTransport(cm, network)) return;
                if (!vpnUp) return;
                if (!network.equals(chosenUnderlyingNetwork())) return;
                String candidate = RatePolicy.selectIpv4Dns(lp.getDnsServers());
                String nextDns = candidate != null ? candidate : RatePolicy.FALLBACK_DNS_IPV4;
                String cur = currentDns;
                if (cur != null && !cur.equals(nextDns)) {
                    scheduleDebouncedEvaluate();
                }
            }

            @Override
            public void onLost(Network network) {
                underlyingNetworks.remove(network);
                scheduleDebouncedEvaluate();
            }
        };
        // Track the underlying (non-VPN) networks directly. A default-network
        // callback goes blind once our VPN becomes the default network.
        NetworkRequest request = new NetworkRequest.Builder()
                .addCapability(NetworkCapabilities.NET_CAPABILITY_INTERNET)
                .addCapability(NetworkCapabilities.NET_CAPABILITY_NOT_VPN)
                .build();
        cm.registerNetworkCallback(request, netCallback);
    }

    private void unregisterNetCallback() {
        if (netCallback == null) return;
        try {
            ConnectivityManager cm = getSystemService(ConnectivityManager.class);
            if (cm != null) {
                cm.unregisterNetworkCallback(netCallback);
            }
        } catch (Exception ignored) {
            // Callback may already be unregistered.
        }
        netCallback = null;
        underlyingNetworks.clear();
    }

    /**
     * The underlying network the system would route over: validated first,
     * then unmetered (Wi-Fi). Falls back to the active network only before
     * the callback has reported anything and only if it is not our VPN.
     */
    private Network chosenUnderlyingNetwork() {
        Network best = null;
        int bestScore = -1;
        for (Map.Entry<Network, NetworkCapabilities> e : underlyingNetworks.entrySet()) {
            NetworkCapabilities caps = e.getValue();
            int score = RatePolicy.underlyingScore(
                    caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_VALIDATED),
                    caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED));
            if (score > bestScore) {
                bestScore = score;
                best = e.getKey();
            }
        }
        if (best != null) return best;
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        if (cm == null) return null;
        Network n = cm.getActiveNetwork();
        if (n == null || isVpnTransport(cm, n)) return null;
        return n;
    }

    private NetworkCapabilities chosenUnderlyingCaps() {
        Network n = chosenUnderlyingNetwork();
        if (n == null) return null;
        NetworkCapabilities caps = underlyingNetworks.get(n);
        if (caps != null) return caps;
        ConnectivityManager cm = getSystemService(ConnectivityManager.class);
        return cm != null ? cm.getNetworkCapabilities(n) : null;
    }

    private boolean hasActiveUnderlyingNetwork() {
        return chosenUnderlyingNetwork() != null;
    }

    private boolean isMeteredNow() {
        NetworkCapabilities caps = chosenUnderlyingCaps();
        if (caps == null || caps.hasTransport(NetworkCapabilities.TRANSPORT_VPN)) return false;
        return !caps.hasCapability(NetworkCapabilities.NET_CAPABILITY_NOT_METERED);
    }

    private String resolveActiveIpv4Dns() {
        try {
            ConnectivityManager cm = getSystemService(ConnectivityManager.class);
            if (cm != null) {
                Network n = chosenUnderlyingNetwork();
                if (n != null && !isVpnTransport(cm, n)) {
                    LinkProperties lp = cm.getLinkProperties(n);
                    if (lp != null) {
                        String v4 = RatePolicy.selectIpv4Dns(lp.getDnsServers());
                        if (v4 != null) {
                            return v4;
                        }
                    }
                }
            }
        } catch (Exception e) {
            Log.w(TAG, "Failed to inspect active DNS; using fallback", e);
        }
        return RatePolicy.FALLBACK_DNS_IPV4;
    }

    /** Runs exclusively on vpnLifecycleExecutor. */
    private void evaluateInternal() {
        if (serviceDestroyed) return;
        boolean enabled = Prefs.enabled(this);
        int mode = Prefs.mode(this);
        if (!RatePolicy.shouldRunService(enabled, mode)) {
            String reason = !enabled ? "停止中" : "制限解除モード（VPN停止）";
            stopVpnInternal(reason);
            BandLimiterTileService.requestTileUpdate(this);
            int id = lastStartId;
            if (id >= 0) {
                stopSelf(id);
            } else {
                stopSelf();
            }
            return;
        }
        boolean hasNet = hasActiveUnderlyingNetwork();
        boolean want;
        if (mode == Prefs.MODE_ALWAYS) {
            want = hasNet;
        } else {
            want = hasNet && isMeteredNow();
        }

        if (want) {
            if (!vpnUp) {
                startVpnInternal();
            } else {
                String activeDns = resolveActiveIpv4Dns();
                int desiredEngine = RatePolicy.resolveEffectiveEngine(
                        Prefs.engineMode(this), isDirectV2Supported());
                if (desiredEngine != activeEngine) {
                    Log.i(TAG, "Engine mode changed (" + activeEngine + " -> " + desiredEngine + "); rebuilding VPN");
                    stopVpnInternal(null);
                    if (!serviceDestroyed && RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                        startVpnInternal();
                    }
                } else if (currentDns != null && !currentDns.equals(activeDns)) {
                    Log.i(TAG, "IPv4 DNS changed (" + currentDns + " -> " + activeDns + "); rebuilding VPN");
                    stopVpnInternal(null);
                    if (!serviceDestroyed && RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                        startVpnInternal();
                    }
                } else if (activeEngine == RatePolicy.ENGINE_V2_DIRECT) {
                    pushDirectPerUidRates(true);
                } else {
                    applyRateForForeground(true);
                }
            }
        } else {
            String reason;
            if (!hasNet) {
                reason = "圏外/オフライン（VPN停止）";
            } else {
                reason = "Wi-Fi等のため無制限（VPN停止）";
            }
            stopVpnInternal(reason);
        }
        BandLimiterTileService.requestTileUpdate(this);
    }

    // ---------------- VPN up/down (vpnLifecycleExecutor only) ----------------

    private boolean isInstalled(String pkg) {
        try {
            PackageManager pm = getPackageManager();
            if (Build.VERSION.SDK_INT >= 33) {
                pm.getPackageInfo(pkg, PackageManager.PackageInfoFlags.of(0L));
            } else {
                getPackageInfoLegacy(pm, pkg);
            }
            return true;
        } catch (PackageManager.NameNotFoundException e) {
            return false;
        }
    }

    @SuppressWarnings("deprecation")
    private static void getPackageInfoLegacy(PackageManager pm, String pkg)
            throws PackageManager.NameNotFoundException {
        pm.getPackageInfo(pkg, 0);
    }

    private int resolveInstalledPackageUid(String pkg) {
        try {
            PackageManager pm = getPackageManager();
            if (Build.VERSION.SDK_INT >= 33) {
                return pm.getPackageUid(pkg, PackageManager.PackageInfoFlags.of(0L));
            }
            return getPackageUidLegacy(pm, pkg);
        } catch (PackageManager.NameNotFoundException e) {
            return android.os.Process.INVALID_UID;
        }
    }

    @SuppressWarnings("deprecation")
    private static int getPackageUidLegacy(PackageManager pm, String pkg)
            throws PackageManager.NameNotFoundException {
        return pm.getPackageUid(pkg, 0);
    }

    private void closeDirectPfd() {
        ParcelFileDescriptor pfd = this.directPfd;
        this.directPfd = null;
        if (pfd != null) {
            try {
                pfd.close();
            } catch (Exception e) {
                Log.w(TAG, "Failed to close direct TUN ParcelFileDescriptor", e);
            }
        }
    }

    private String randomHex(int numBytes) {
        byte[] bytes = new byte[numBytes];
        secureRandom.nextBytes(bytes);
        char[] chars = new char[numBytes * 2];
        for (int i = 0; i < numBytes; i++) {
            int v = bytes[i] & 0xFF;
            chars[i * 2] = HEX[v >>> 4];
            chars[i * 2 + 1] = HEX[v & 0x0F];
        }
        return new String(chars);
    }

    private static void closeDetachedFd(int fd) {
        if (fd < 0) return;
        try {
            ParcelFileDescriptor.adoptFd(fd).close();
        } catch (Exception e) {
            Log.w(TAG, "Failed to close detached TUN fd=" + fd, e);
        }
    }

    private void startVpnInternal() {
        if (vpnUp || serviceDestroyed) return;

        if (VpnService.prepare(this) != null) {
            setStatus("VPN許可が必要です");
            return;
        }

        List<String> allowed = new ArrayList<>();
        String selfPkg = getPackageName();
        for (String pkg : RatePolicy.TARGET_PACKAGES) {
            // Invariant: NEVER add self package/UID, Spotify, Pudding EQ, or Sakiyomi.
            if (!selfPkg.equals(pkg) && isInstalled(pkg)) {
                allowed.add(pkg);
            }
        }
        if (allowed.isEmpty()) {
            setStatus("対象アプリ（Brave / YouTube / X）が見つかりません");
            return;
        }

        int desiredEngine = RatePolicy.resolveEffectiveEngine(
                Prefs.engineMode(this), isDirectV2Supported());
        if (desiredEngine == RatePolicy.ENGINE_V2_DIRECT) {
            startVpnDirectInternal(allowed);
            return;
        }

        SocksServer newSocks = null;
        int detachedFd = -1;
        boolean engineStarted = false;
        try {
            boolean interactive = isScreenInteractive();
            boolean locked = isKeyguardLocked();
            screenInteractive = interactive;
            int initKbps = RatePolicy.resolveKbps(
                    null,
                    interactive,
                    locked,
                    Prefs.braveKbps(this),
                    Prefs.youtubeKbps(this),
                    Prefs.xKbps(this));
            long initBps = RatePolicy.kbpsToBytesPerSec(initKbps);
            int initBurstKb = RatePolicy.resolveBurstKb(
                    null,
                    interactive,
                    locked,
                    Prefs.braveBurstKb(this),
                    Prefs.youtubeBurstKb(this),
                    Prefs.xBurstKb(this));
            long initDownBurst = RatePolicy.burstKbToBytes(initBurstKb);
            long initUpBurst = RatePolicy.upBurstBytesForDown(initDownBurst);

            String authUser = null;
            String authPass = null;
            if (ENABLE_SOCKS_AUTH) {
                // 12 random bytes = 24 lowercase hex chars ([0-9a-f]); URL-safe for tun2socks.
                // Never log, persist, or display these credentials.
                authUser = randomHex(12);
                authPass = randomHex(12);
            }

            newSocks = new SocksServer(initBps, initBps, authUser, authPass, (msg, t) -> {
                if (t != null) Log.w(TAG, msg, t);
                else Log.w(TAG, msg);
            });
            newSocks.setBurstBytes(initDownBurst, initUpBurst);
            int port = newSocks.start();

            String dns = resolveActiveIpv4Dns();
            Builder b = new Builder();
            b.setSession("BandLimiter");
            b.setMtu(1500);
            b.addAddress("172.19.0.1", 30);
            b.addRoute("0.0.0.0", 0);
            b.addDnsServer(dns);
            for (String pkg : allowed) {
                b.addAllowedApplication(pkg);
            }
            b.setConfigureIntent(PendingIntent.getActivity(
                    this,
                    0,
                    new Intent(this, MainActivity.class),
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));

            ParcelFileDescriptor pfd = b.establish();
            if (pfd == null) {
                newSocks.stop();
                setStatus("VPNを確立できませんでした");
                return;
            }

            detachedFd = pfd.detachFd();
            String proxyUrl = (authUser != null && authPass != null)
                    ? ("socks5://" + authUser + ":" + authPass + "@127.0.0.1:" + port)
                    : ("socks5://127.0.0.1:" + port);

            int rc = TunEngine.nativeStart(detachedFd, proxyUrl, 1500, "info");
            if (rc != 0) {
                closeDetachedFd(detachedFd);
                detachedFd = -1;
                newSocks.stop();
                setStatus("エンジン起動失敗 (rc=" + rc + ")");
                return;
            }
            // Ownership of detachedFd transferred to TunEngine only when rc == 0.
            detachedFd = -1;
            engineStarted = true;

            long gen = vpnGeneration.incrementAndGet();
            resetFlushedCounters();
            synchronized (rateLock) {
                lastFgPkg = null;
                appliedRateBps = -1L;
                appliedBurstBytes = -1L;
                appliedKbps = 0;
                appliedAppLabel = null;
                lastFgSourceWritten = null;
                v1CurrentAppSlot = DailyStats.APP_OTHER;
            }
            this.socks = newSocks;
            this.activeEngine = RatePolicy.ENGINE_V1_SOCKS;
            this.currentDns = dns;
            this.vpnUp = true;

            Prefs.get(this).edit()
                    .putInt(Prefs.KEY_ACTIVE_ENGINE, RatePolicy.ENGINE_V1_SOCKS)
                    .putLong(Prefs.KEY_SESSION_BYTES, 0L)
                    .putLong(Prefs.KEY_DROPPED_UDP, 0L)
                    .putLong(Prefs.KEY_DNS_BYPASS, 0L)
                    .putLong(Prefs.KEY_UID_HITS, 0L)
                    .putLong(Prefs.KEY_UID_FALLBACKS, 0L)
                    .putLong(Prefs.KEY_SESSION_FLOWS, 0L)
                    .putLong(Prefs.KEY_SESSION_ACTIVE_SEC, 0L)
                    .putLong(Prefs.KEY_SESSION_BURST_CONSUMED, 0L)
                    .putLong(Prefs.KEY_SESSION_BURST_DEPLETIONS, 0L)
                    .putLong(Prefs.KEY_SESSION_WAIT_CAP_HITS, 0L)
                    .apply();

            applyRateForForeground(true);
            if (RatePolicy.canPollForeground(interactive, locked)) {
                startFgWatcher(gen);
            }
            startStatsWriter(gen);
        } catch (Throwable t) {
            Log.e(TAG, "Failed to start VPN", t);
            if (detachedFd >= 0) {
                closeDetachedFd(detachedFd);
            }
            if (newSocks != null) {
                try {
                    newSocks.stop();
                } catch (Throwable ignored) {
                    // Best-effort cleanup.
                }
            }
            if (engineStarted) {
                try {
                    TunEngine.nativeStop();
                } catch (Throwable ignored) {
                    // Best-effort cleanup.
                }
            }
            this.socks = null;
            this.activeEngine = RatePolicy.ENGINE_V1_SOCKS;
            this.vpnUp = false;
            this.currentDns = null;
            String errMsg = t.getMessage();
            setStatus("起動エラー" + (errMsg != null && !errMsg.isEmpty() ? ": " + errMsg : ""));
        }
    }

    /**
     * v2 Direct Engine startup path (SPEC §4):
     * - No loopback SOCKS5 or Java SocksServer.
     * - Maintains SPEC §3.5 invariants (IPv4 only, self UID never added to allowedApplications).
     * - Maintains v0.7.2 active underlying IPv4 DNS selection and DNS-change rebuild.
     * - Uses pfd.getFd() (native duplicates via F_DUPFD_CLOEXEC) for fdsan safety.
     * - Zero foreground polling (no UsageStats / dumpsys dependency).
     */
    private void startVpnDirectInternal(List<String> allowed) {
        ParcelFileDescriptor pfd = null;
        boolean resolverRegistered = false;
        boolean directStarted = false;
        try {
            String dns = resolveActiveIpv4Dns();
            Builder b = new Builder();
            b.setSession("BandLimiter-v2");
            b.setMtu(1500);
            b.addAddress("172.19.0.1", 30);
            b.addRoute("0.0.0.0", 0);
            b.addDnsServer(dns);
            for (String pkg : allowed) {
                b.addAllowedApplication(pkg);
            }
            b.setConfigureIntent(PendingIntent.getActivity(
                    this,
                    0,
                    new Intent(this, MainActivity.class),
                    PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE));

            pfd = b.establish();
            if (pfd == null) {
                setStatus("VPNを確立できませんでした");
                return;
            }

            resolverRegistered = TunEngine.nativeSetUidResolver(uidResolver);
            if (!resolverRegistered) {
                Log.w(TAG, "nativeSetUidResolver returned false; per-UID will fall back to default rate");
            }

            int braveKbps = Prefs.braveKbps(this);
            int youtubeKbps = Prefs.youtubeKbps(this);
            int xKbps = Prefs.xKbps(this);
            int minKbps = RatePolicy.minTargetKbps(braveKbps, youtubeKbps, xKbps);
            long minBps = RatePolicy.kbpsToBytesPerSec(minKbps);
            int braveBurstKb = Prefs.braveBurstKb(this);
            int youtubeBurstKb = Prefs.youtubeBurstKb(this);
            int xBurstKb = Prefs.xBurstKb(this);
            pushDirectRatesAndBurstsToNative(
                    braveKbps, youtubeKbps, xKbps, minBps,
                    braveBurstKb, youtubeBurstKb, xBurstKb);

            int rc = TunEngine.nativeStartDirect(pfd.getFd(), 1500, minBps, minBps);
            if (rc != 0) {
                if (resolverRegistered) {
                    TunEngine.nativeSetUidResolver(null);
                }
                pfd.close();
                pfd = null;
                setStatus("v2エンジン起動失敗 (rc=" + rc + ")");
                return;
            }
            directStarted = true;

            long gen = vpnGeneration.incrementAndGet();
            resetFlushedCounters();
            synchronized (rateLock) {
                lastFgPkg = null;
                appliedRateBps = minBps;
                appliedBurstBytes = -1L;
                appliedKbps = minKbps;
                appliedAppLabel = "v2 per-UID";
                lastFgSourceWritten = "v2 per-UID（ポーリング不要）";
            }

            this.socks = null;
            this.directPfd = pfd;
            pfd = null; // ownership transferred to this.directPfd
            this.activeEngine = RatePolicy.ENGINE_V2_DIRECT;
            this.currentDns = dns;
            this.vpnUp = true;

            Prefs.get(this).edit()
                    .putInt(Prefs.KEY_ACTIVE_ENGINE, RatePolicy.ENGINE_V2_DIRECT)
                    .putString(Prefs.KEY_FG_SOURCE, "v2 per-UID（ポーリング不要）")
                    .putLong(Prefs.KEY_SESSION_BYTES, 0L)
                    .putLong(Prefs.KEY_DROPPED_UDP, 0L)
                    .putLong(Prefs.KEY_DNS_BYPASS, 0L)
                    .putLong(Prefs.KEY_UID_HITS, 0L)
                    .putLong(Prefs.KEY_UID_FALLBACKS, 0L)
                    .putLong(Prefs.KEY_SESSION_FLOWS, 0L)
                    .putLong(Prefs.KEY_SESSION_ACTIVE_SEC, 0L)
                    .putLong(Prefs.KEY_SESSION_BURST_CONSUMED, 0L)
                    .putLong(Prefs.KEY_SESSION_BURST_DEPLETIONS, 0L)
                    .putLong(Prefs.KEY_SESSION_WAIT_CAP_HITS, 0L)
                    .apply();

            pushDirectPerUidRates(true);
            // No foreground polling watcher in v2 Direct mode!
            startStatsWriter(gen);
        } catch (Throwable t) {
            Log.e(TAG, "Failed to start v2 direct VPN", t);
            if (directStarted) {
                try {
                    TunEngine.nativeStopDirect();
                } catch (Throwable ignored) {
                    // Best-effort cleanup.
                }
            }
            if (resolverRegistered) {
                try {
                    TunEngine.nativeSetUidResolver(null);
                } catch (Throwable ignored) {
                    // Best-effort cleanup.
                }
            }
            if (pfd != null) {
                try {
                    pfd.close();
                } catch (Exception ignored) {
                    // Best-effort cleanup.
                }
            }
            closeDirectPfd();
            this.activeEngine = RatePolicy.ENGINE_V1_SOCKS;
            this.vpnUp = false;
            this.currentDns = null;
            String errMsg = t.getMessage();
            setStatus("v2起動エラー" + (errMsg != null && !errMsg.isEmpty() ? ": " + errMsg : ""));
        }
    }

    private void pushDirectRatesAndBurstsToNative(
            int braveKbps,
            int youtubeKbps,
            int xKbps,
            long defaultBps,
            int braveBurstKb,
            int youtubeBurstKb,
            int xBurstKb) {
        TunEngine.nativeSetDefaultRate(defaultBps, defaultBps);
        int minBurstKb = RatePolicy.minTargetBurstKb(braveBurstKb, youtubeBurstKb, xBurstKb);
        long defDownBurst = RatePolicy.burstKbToBytes(minBurstKb);
        long defUpBurst = RatePolicy.upBurstBytesForDown(defDownBurst);
        boolean v3 = isTelemetryV3Supported();
        if (v3) {
            TunEngine.nativeSetDefaultBurst(defDownBurst, defUpBurst);
        }

        int braveUid = registerNativePkgRateAndBurst(
                RatePolicy.PKG_BRAVE,
                RatePolicy.kbpsToBytesPerSec(braveKbps),
                RatePolicy.burstKbToBytes(braveBurstKb),
                v3);
        int ytUid = registerNativePkgRateAndBurst(
                RatePolicy.PKG_YOUTUBE,
                RatePolicy.kbpsToBytesPerSec(youtubeKbps),
                RatePolicy.burstKbToBytes(youtubeBurstKb),
                v3);
        int xUid = registerNativePkgRateAndBurst(
                RatePolicy.PKG_X,
                RatePolicy.kbpsToBytesPerSec(xKbps),
                RatePolicy.burstKbToBytes(xBurstKb),
                v3);
        synchronized (statsLock) {
            resolvedTargetUids[DailyStats.APP_BRAVE] = braveUid;
            resolvedTargetUids[DailyStats.APP_YOUTUBE] = ytUid;
            resolvedTargetUids[DailyStats.APP_X] = xUid;
        }
    }

    private int registerNativePkgRateAndBurst(String pkg, long bps, long downBurstBytes, boolean v3) {
        int uid = resolveInstalledPackageUid(pkg);
        if (uid >= 0) {
            TunEngine.nativeSetUidRate(uid, bps, bps);
            if (v3) {
                TunEngine.nativeSetUidBurst(uid, downBurstBytes, RatePolicy.upBurstBytesForDown(downBurstBytes));
            }
        }
        return uid;
    }

    private void pushDirectPerUidRates(boolean forceStatusRefresh) {
        if (!vpnUp || activeEngine != RatePolicy.ENGINE_V2_DIRECT) return;
        int braveKbps = Prefs.braveKbps(this);
        int youtubeKbps = Prefs.youtubeKbps(this);
        int xKbps = Prefs.xKbps(this);
        int minKbps = RatePolicy.minTargetKbps(braveKbps, youtubeKbps, xKbps);
        long minBps = RatePolicy.kbpsToBytesPerSec(minKbps);
        int braveBurstKb = Prefs.braveBurstKb(this);
        int youtubeBurstKb = Prefs.youtubeBurstKb(this);
        int xBurstKb = Prefs.xBurstKb(this);

        pushDirectRatesAndBurstsToNative(
                braveKbps, youtubeKbps, xKbps, minBps,
                braveBurstKb, youtubeBurstKb, xBurstKb);

        if (forceStatusRefresh) {
            Prefs.get(this).edit()
                    .putInt(Prefs.KEY_CUR_KBPS, minKbps)
                    .putString(Prefs.KEY_CUR_PKG, "")
                    .apply();
            String modeTag = (Prefs.mode(this) == Prefs.MODE_ALWAYS) ? "ON固定" : "従量回線";
            String statusText = "制限中（" + modeTag + "・v2 Direct）";
            // Silent fixed notification copy: never changes on rate/burst updates.
            setStatusAndNotification(statusText, RatePolicy.fixedNotificationText(true));
            BandLimiterTileService.requestTileUpdate(this);
        }
    }

    private void stopVpnInternal(String statusAfterStop) {
        vpnGeneration.incrementAndGet();
        stopFgWatcher();
        stopStatsWriter();

        int prevEngine = this.activeEngine;
        SocksServer s = this.socks;
        this.socks = null;

        if (prevEngine == RatePolicy.ENGINE_V2_DIRECT) {
            if (vpnUp) {
                flushDirectStats(true);
                vpnUp = false;
                try {
                    TunEngine.nativeStopDirect();
                } catch (Throwable t) {
                    Log.w(TAG, "TunEngine.nativeStopDirect failed", t);
                }
            }
            try {
                TunEngine.nativeSetUidResolver(null);
            } catch (Throwable t) {
                Log.w(TAG, "TunEngine.nativeSetUidResolver(null) failed", t);
            }
            closeDirectPfd();
            this.activeEngine = RatePolicy.ENGINE_V1_SOCKS;
        } else {
            // CRITICAL ORDER: Stop SocksServer BEFORE TunEngine.nativeStop() so that
            // waiting TokenBuckets and loopback sockets close immediately and gVisor's
            // stack.Wait() inside nativeStop() does not hang.
            if (s != null) {
                try {
                    s.stop();
                } catch (Throwable t) {
                    Log.w(TAG, "SocksServer.stop failed", t);
                }
                flushStats(s, true);
            }

            if (vpnUp) {
                vpnUp = false;
                try {
                    TunEngine.nativeStop();
                } catch (Throwable t) {
                    Log.w(TAG, "TunEngine.nativeStop failed", t);
                }
            }
        }

        currentDns = null;
        synchronized (rateLock) {
            lastFgPkg = null;
            appliedRateBps = -1L;
            appliedBurstBytes = -1L;
            appliedKbps = 0;
            appliedAppLabel = null;
            lastFgSourceWritten = null;
            v1CurrentAppSlot = DailyStats.APP_OTHER;
        }
        resetFlushedCounters();

        Prefs.get(this).edit()
                .putInt(Prefs.KEY_CUR_KBPS, 0)
                .putString(Prefs.KEY_CUR_PKG, "")
                .apply();

        if (statusAfterStop != null) {
            setStatus(statusAfterStop);
        }
    }

    // ---------------- per-app rate & foreground detection ----------------

    private void applyRateForForeground(boolean forceStatusRefresh) {
        SocksServer s = this.socks;
        if (s == null || !vpnUp) return;

        boolean interactive = screenInteractive && isScreenInteractive();
        boolean locked = isKeyguardLocked();
        boolean fgAllowed = RatePolicy.canPollForeground(interactive, locked);
        int braveKbps = Prefs.braveKbps(this);
        int youtubeKbps = Prefs.youtubeKbps(this);
        int xKbps = Prefs.xKbps(this);
        int braveBurstKb = Prefs.braveBurstKb(this);
        int youtubeBurstKb = Prefs.youtubeBurstKb(this);
        int xBurstKb = Prefs.xBurstKb(this);

        int kbps;
        long bps;
        long downBurstBytes;
        String effectivePkg;
        String appLabel;
        int nextAppSlot;
        int prevAppSlot;
        boolean rateChanged;
        boolean burstChanged;
        boolean labelChanged;

        synchronized (rateLock) {
            effectivePkg = fgAllowed ? lastFgPkg : null;
            kbps = RatePolicy.resolveKbps(effectivePkg, interactive, locked, braveKbps, youtubeKbps, xKbps);
            bps = RatePolicy.kbpsToBytesPerSec(kbps);
            int burstKb = RatePolicy.resolveBurstKb(
                    effectivePkg, interactive, locked, braveBurstKb, youtubeBurstKb, xBurstKb);
            downBurstBytes = RatePolicy.burstKbToBytes(burstKb);
            nextAppSlot = fgAllowed ? DailyStats.appSlotForPackage(effectivePkg) : DailyStats.APP_OTHER;
            prevAppSlot = v1CurrentAppSlot;
            if (!interactive) {
                appLabel = "画面オフ・最小レート";
            } else if (locked) {
                appLabel = "ロック画面・最小レート";
            } else {
                appLabel = RatePolicy.displayName(effectivePkg);
            }

            rateChanged = (bps != appliedRateBps || kbps != appliedKbps);
            burstChanged = (downBurstBytes != appliedBurstBytes);
            labelChanged = !Objects.equals(appLabel, appliedAppLabel);

            if (nextAppSlot != prevAppSlot) {
                // Attribute traffic accumulated so far to the previous foreground app slot.
                flushStats(s, false, prevAppSlot);
                v1CurrentAppSlot = nextAppSlot;
            }
            if (rateChanged) {
                appliedRateBps = bps;
                appliedKbps = kbps;
                s.setRateBps(bps, bps);
            }
            if (burstChanged) {
                appliedBurstBytes = downBurstBytes;
                s.setBurstBytes(downBurstBytes, RatePolicy.upBurstBytesForDown(downBurstBytes));
            }
            if (labelChanged) {
                appliedAppLabel = appLabel;
            }
        }

        if (rateChanged || burstChanged || labelChanged || forceStatusRefresh) {
            String curPkgToStore = (fgAllowed && RatePolicy.isTargetPackage(effectivePkg))
                    ? effectivePkg
                    : "";
            Prefs.get(this).edit()
                    .putInt(Prefs.KEY_CUR_KBPS, kbps)
                    .putString(Prefs.KEY_CUR_PKG, curPkgToStore)
                    .apply();

            String modeTag = (Prefs.mode(this) == Prefs.MODE_ALWAYS) ? "ON固定" : "従量回線";
            String statusText = "制限中（" + modeTag + "）";
            // Silent fixed notification copy: never changes on foreground app or rate change.
            setStatusAndNotification(statusText, RatePolicy.fixedNotificationText(true));
            BandLimiterTileService.requestTileUpdate(this);
        }
    }

    private void updateFgSourcePref(String source) {
        boolean changed;
        synchronized (rateLock) {
            changed = !Objects.equals(lastFgSourceWritten, source);
            if (changed) {
                lastFgSourceWritten = source;
            }
        }
        if (changed) {
            Prefs.get(this).edit().putString(Prefs.KEY_FG_SOURCE, source).apply();
        }
    }

    private String queryForegroundViaUsageStats(long windowMs) {
        UsageStatsManager usm = getSystemService(UsageStatsManager.class);
        if (usm == null) return null;
        long now = System.currentTimeMillis();
        long start = Math.max(0L, now - windowMs);
        UsageEvents events = usm.queryEvents(start, now);
        if (events == null) return null;

        List<ForegroundParser.UsageEventSample> samples = new ArrayList<>();
        UsageEvents.Event ev = new UsageEvents.Event();
        while (events.hasNextEvent()) {
            if (events.getNextEvent(ev) && ev.getEventType() == UsageEvents.Event.ACTIVITY_RESUMED) {
                samples.add(new ForegroundParser.UsageEventSample(
                        ev.getPackageName(),
                        ev.getEventType(),
                        ev.getTimeStamp()));
            }
        }
        return ForegroundParser.resolveLatestResumed(samples);
    }

    private static final class DumpsysResult {
        final boolean ok;
        final String pkg;

        DumpsysResult(boolean ok, String pkg) {
            this.ok = ok;
            this.pkg = pkg;
        }
    }

    private DumpsysResult queryForegroundViaDumpsys() {
        Process p = null;
        try {
            ProcessBuilder pb = new ProcessBuilder("/system/bin/dumpsys", "activity", "activities");
            pb.redirectErrorStream(true);
            p = pb.start();

            final Process proc = p;
            final AtomicReference<String> topFound = new AtomicReference<>(null);
            final AtomicReference<String> resumedFound = new AtomicReference<>(null);
            Thread drain = new Thread(() -> {
                try (BufferedReader r = new BufferedReader(
                        new InputStreamReader(proc.getInputStream(), StandardCharsets.UTF_8))) {
                    String line;
                    while ((line = r.readLine()) != null) {
                        if (topFound.get() == null && line.contains("topResumedActivity")) {
                            String pkg = ForegroundParser.parseDumpsysLine(line);
                            if (pkg != null) topFound.compareAndSet(null, pkg);
                        } else if (resumedFound.get() == null && line.contains("mResumedActivity")) {
                            String pkg = ForegroundParser.parseDumpsysLine(line);
                            if (pkg != null) resumedFound.compareAndSet(null, pkg);
                        }
                    }
                } catch (Exception ignored) {
                    // Stream closed on process termination.
                }
            }, "dumpsys-drain");
            drain.setDaemon(true);
            drain.start();

            if (!p.waitFor(DUMPSYS_TIMEOUT_SEC, TimeUnit.SECONDS)) {
                p.destroyForcibly();
                Log.w(TAG, "dumpsys foreground detection timed out");
                return new DumpsysResult(false, null);
            }
            drain.join(1000L);
            if (p.exitValue() != 0) {
                Log.w(TAG, "dumpsys exited with code " + p.exitValue());
                return new DumpsysResult(false, null);
            }
            String pkg = topFound.get();
            if (pkg == null) {
                pkg = resumedFound.get();
            }
            return new DumpsysResult(true, pkg);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            return new DumpsysResult(false, null);
        } catch (Exception e) {
            Log.w(TAG, "dumpsys foreground detection failed", e);
            return new DumpsysResult(false, null);
        } finally {
            if (p != null) {
                p.destroyForcibly();
            }
        }
    }

    private void startFgWatcher(long expectedVpnGen) {
        long myFgGen = fgGeneration.incrementAndGet();
        Thread prev = fgThread;
        if (prev != null) {
            prev.interrupt();
        }
        Thread t = new Thread(() -> {
            int consecutiveFailures = 0;
            boolean usageBootstrapped = false;
            while (!Thread.currentThread().isInterrupted()
                    && !serviceDestroyed
                    && vpnUp
                    && vpnGeneration.get() == expectedVpnGen
                    && fgGeneration.get() == myFgGen) {
                if (!isForegroundPollingAllowed()) {
                    synchronized (rateLock) {
                        lastFgPkg = null;
                    }
                    applyRateForForeground(false);
                    return;
                }

                boolean usingUsageStats = false;
                if (hasUsageStatsPermission(this)) {
                    usingUsageStats = true;
                    try {
                        boolean needInitialWindow;
                        synchronized (rateLock) {
                            needInitialWindow = (lastFgPkg == null);
                        }
                        long windowMs = (!usageBootstrapped && needInitialWindow)
                                ? USAGE_INITIAL_WINDOW_MS
                                : USAGE_WINDOW_MS;
                        String pkg = queryForegroundViaUsageStats(windowMs);
                        usageBootstrapped = true;
                        updateFgSourcePref("UsageStats");
                        consecutiveFailures = 0;
                        // Preserve lastFgPkg when no new ACTIVITY_RESUMED occurred in the
                        // recent 30s window while the user stays inside the same foreground app.
                        if (pkg != null) {
                            synchronized (rateLock) {
                                lastFgPkg = pkg;
                            }
                        }
                    } catch (Exception e) {
                        Log.w(TAG, "UsageStats foreground query failed", e);
                        consecutiveFailures++;
                        usageBootstrapped = false;
                        updateFgSourcePref("フォールバック");
                        synchronized (rateLock) {
                            lastFgPkg = null;
                        }
                    }
                } else if (checkSelfPermission(android.Manifest.permission.DUMP)
                        == PackageManager.PERMISSION_GRANTED) {
                    DumpsysResult res = queryForegroundViaDumpsys();
                    if (Thread.currentThread().isInterrupted()
                            || vpnGeneration.get() != expectedVpnGen
                            || fgGeneration.get() != myFgGen) {
                        return;
                    }
                    if (res.ok) {
                        consecutiveFailures = 0;
                        updateFgSourcePref("dumpsys");
                        synchronized (rateLock) {
                            lastFgPkg = res.pkg;
                        }
                    } else {
                        consecutiveFailures++;
                        updateFgSourcePref("フォールバック");
                        synchronized (rateLock) {
                            lastFgPkg = null;
                        }
                    }
                } else {
                    // Neither UsageStats nor DUMP is granted: zero fork/exec, stay at min rate.
                    consecutiveFailures++;
                    updateFgSourcePref("フォールバック");
                    synchronized (rateLock) {
                        lastFgPkg = null;
                    }
                }

                applyRateForForeground(false);

                long delayMs = RatePolicy.nextPollDelayMs(
                        screenInteractive && isScreenInteractive(),
                        isKeyguardLocked(),
                        usingUsageStats,
                        consecutiveFailures);
                if (delayMs < 0L) {
                    synchronized (rateLock) {
                        lastFgPkg = null;
                    }
                    applyRateForForeground(false);
                    return;
                }
                try {
                    Thread.sleep(delayMs);
                } catch (InterruptedException e) {
                    return;
                }
            }
        }, "fg-watcher");
        fgThread = t;
        t.start();
    }

    private void stopFgWatcher() {
        fgGeneration.incrementAndGet();
        Thread t = fgThread;
        fgThread = null;
        if (t != null) {
            t.interrupt();
        }
    }

    // ---------------- stats ----------------

    private void resetFlushedCounters() {
        synchronized (statsLock) {
            lastFlushedBytesDown = 0L;
            lastFlushedBytesUp = 0L;
            lastFlushedSessionBytes = 0L;
            lastFlushedDroppedUdp = 0L;
            lastFlushedDnsBypass = 0L;
            lastFlushedUidHits = 0L;
            lastFlushedUidFallbacks = 0L;
            lastFlushedFlows = 0L;
            lastFlushedActiveSec = 0L;
            lastFlushedBurstConsumed = 0L;
            lastFlushedBurstDepletions = 0L;
            lastFlushedWaitCapHits = 0L;
            for (int i = 0; i < DailyStats.APP_COUNT; i++) {
                java.util.Arrays.fill(lastFlushedPerUid[i], 0L);
            }
        }
    }

    private void flushStats(SocksServer s, boolean force) {
        flushStats(s, force, v1CurrentAppSlot);
    }

    private void flushStats(SocksServer s, boolean force, int appSlot) {
        if (s == null) return;
        synchronized (statsLock) {
            long bytesDown = Math.max(0L, s.getBytesDown());
            long bytesUp = Math.max(0L, s.getBytesUp());
            long total = bytesDown + bytesUp;
            long dDown = Math.max(0L, bytesDown - lastFlushedBytesDown);
            long dUp = Math.max(0L, bytesUp - lastFlushedBytesUp);
            long delta = Math.max(0L, total - lastFlushedSessionBytes);
            long dropped = Math.max(0L, s.getDroppedUdpPackets());
            long dDropped = Math.max(0L, dropped - lastFlushedDroppedUdp);
            long dnsBypass = Math.max(0L, s.getDnsBypassPackets());
            long dDnsBypass = Math.max(0L, dnsBypass - lastFlushedDnsBypass);
            long flows = Math.max(0L, s.getFlowsTotal());
            long dFlows = Math.max(0L, flows - lastFlushedFlows);
            long activeSec = Math.max(0L, s.getActiveSeconds());
            long dActiveSec = Math.max(0L, activeSec - lastFlushedActiveSec);
            long burstConsumed = Math.max(0L, s.getBurstConsumedBytes());
            long dBurstConsumed = Math.max(0L, burstConsumed - lastFlushedBurstConsumed);
            long burstDepletions = Math.max(0L, s.getBurstDepletions());
            long dBurstDepletions = Math.max(0L, burstDepletions - lastFlushedBurstDepletions);
            long waitCapHits = Math.max(0L, s.getWaitCapHits());
            long dWaitCapHits = Math.max(0L, waitCapHits - lastFlushedWaitCapHits);

            if (!force && delta == 0L && dDropped == 0L && dDnsBypass == 0L
                    && dFlows == 0L && dBurstDepletions == 0L && dWaitCapHits == 0L) {
                return;
            }

            lastFlushedBytesDown = bytesDown;
            lastFlushedBytesUp = bytesUp;
            lastFlushedSessionBytes = total;
            lastFlushedDroppedUdp = dropped;
            lastFlushedDnsBypass = dnsBypass;
            lastFlushedFlows = flows;
            lastFlushedActiveSec = activeSec;
            lastFlushedBurstConsumed = burstConsumed;
            lastFlushedBurstDepletions = burstDepletions;
            lastFlushedWaitCapHits = waitCapHits;

            String today = Prefs.todayDateString();
            SharedPreferences sp = Prefs.get(this);
            long todayBytes = sp.getLong(Prefs.KEY_TODAY_BYTES, 0L);
            if (!today.equals(sp.getString(Prefs.KEY_TODAY_DATE, ""))) {
                todayBytes = 0L;
            }

            DailyStats.History history = DailyStats.History.fromJson(
                    sp.getString(Prefs.KEY_DAILY_STATS_JSON, ""));
            DailyStats.DayRecord rec = history.getOrCreate(today);
            rec.totalActiveSeconds += dActiveSec;
            rec.dnsBypass += dDnsBypass;
            rec.app(appSlot).add(
                    dDown, dUp, dFlows, dActiveSec,
                    dBurstConsumed, dBurstDepletions, dWaitCapHits, dDropped);

            sp.edit()
                    .putLong(Prefs.KEY_SESSION_BYTES, total)
                    .putLong(Prefs.KEY_TODAY_BYTES, todayBytes + delta)
                    .putString(Prefs.KEY_TODAY_DATE, today)
                    .putLong(Prefs.KEY_DROPPED_UDP, dropped)
                    .putLong(Prefs.KEY_DNS_BYPASS, dnsBypass)
                    .putLong(Prefs.KEY_SESSION_FLOWS, flows)
                    .putLong(Prefs.KEY_SESSION_ACTIVE_SEC, activeSec)
                    .putLong(Prefs.KEY_SESSION_BURST_CONSUMED, burstConsumed)
                    .putLong(Prefs.KEY_SESSION_BURST_DEPLETIONS, burstDepletions)
                    .putLong(Prefs.KEY_SESSION_WAIT_CAP_HITS, waitCapHits)
                    .putString(Prefs.KEY_DAILY_STATS_JSON, history.toJson())
                    .apply();
        }
    }

    private void flushDirectStats(boolean force) {
        boolean v3 = isTelemetryV3Supported();
        long[] raw = new long[v3 ? TunEngine.STAT_V2_COUNT : TunEngine.STAT_COUNT];
        try {
            boolean ok = v3
                    ? TunEngine.nativeGetDirectStatsV2(raw)
                    : TunEngine.nativeGetDirectStats(raw);
            if (!ok) {
                return;
            }
        } catch (Throwable t) {
            Log.w(TAG, "nativeGetDirectStats failed", t);
            return;
        }
        synchronized (statsLock) {
            long bytesDown = Math.max(0L, raw[TunEngine.STAT_BYTES_DOWN]);
            long bytesUp = Math.max(0L, raw[TunEngine.STAT_BYTES_UP]);
            long total = bytesDown + bytesUp;
            long delta = Math.max(0L, total - lastFlushedSessionBytes);
            long dropped = Math.max(0L, raw[TunEngine.STAT_DROPPED_UDP]);
            long dDropped = Math.max(0L, dropped - lastFlushedDroppedUdp);
            long dnsBypass = Math.max(0L, raw[TunEngine.STAT_DNS_BYPASS]);
            long dDnsBypass = Math.max(0L, dnsBypass - lastFlushedDnsBypass);
            long uidHits = Math.max(0L, raw[TunEngine.STAT_UID_HITS]);
            long dUidHits = Math.max(0L, uidHits - lastFlushedUidHits);
            long uidFallbacks = Math.max(0L, raw[TunEngine.STAT_UID_FALLBACKS]);
            long dUidFallbacks = Math.max(0L, uidFallbacks - lastFlushedUidFallbacks);

            long flows = v3 ? Math.max(0L, raw[TunEngine.STAT_V2_FLOWS_TOTAL]) : (uidHits + uidFallbacks);
            long dFlows = Math.max(0L, flows - lastFlushedFlows);
            long burstConsumed = v3 ? Math.max(0L, raw[TunEngine.STAT_V2_BURST_CONSUMED]) : 0L;
            long dBurstConsumed = Math.max(0L, burstConsumed - lastFlushedBurstConsumed);
            long burstDepletions = v3 ? Math.max(0L, raw[TunEngine.STAT_V2_BURST_DEPLETIONS]) : 0L;
            long dBurstDepletions = Math.max(0L, burstDepletions - lastFlushedBurstDepletions);
            long waitCapHits = v3 ? Math.max(0L, raw[TunEngine.STAT_V2_WAIT_CAP_HITS]) : 0L;
            long dWaitCapHits = Math.max(0L, waitCapHits - lastFlushedWaitCapHits);
            long activeSec = v3 ? Math.max(0L, raw[TunEngine.STAT_V2_ACTIVE_SECONDS]) : 0L;
            long dActiveSec = Math.max(0L, activeSec - lastFlushedActiveSec);

            if (!force && delta == 0L && dDropped == 0L && dDnsBypass == 0L
                    && dUidHits == 0L && dUidFallbacks == 0L && dFlows == 0L
                    && dBurstDepletions == 0L && dWaitCapHits == 0L) {
                return;
            }

            long dDownFallback = Math.max(0L, bytesDown - lastFlushedBytesDown);
            long dUpFallback = Math.max(0L, bytesUp - lastFlushedBytesUp);
            lastFlushedBytesDown = bytesDown;
            lastFlushedBytesUp = bytesUp;
            lastFlushedSessionBytes = total;
            lastFlushedDroppedUdp = dropped;
            lastFlushedDnsBypass = dnsBypass;
            lastFlushedUidHits = uidHits;
            lastFlushedUidFallbacks = uidFallbacks;
            lastFlushedFlows = flows;
            lastFlushedActiveSec = activeSec;
            lastFlushedBurstConsumed = burstConsumed;
            lastFlushedBurstDepletions = burstDepletions;
            lastFlushedWaitCapHits = waitCapHits;

            String today = Prefs.todayDateString();
            SharedPreferences sp = Prefs.get(this);
            long todayBytes = sp.getLong(Prefs.KEY_TODAY_BYTES, 0L);
            if (!today.equals(sp.getString(Prefs.KEY_TODAY_DATE, ""))) {
                todayBytes = 0L;
            }

            DailyStats.History history = DailyStats.History.fromJson(
                    sp.getString(Prefs.KEY_DAILY_STATS_JSON, ""));
            DailyStats.DayRecord rec = history.getOrCreate(today);
            rec.totalActiveSeconds += dActiveSec;
            rec.uidHits += dUidHits;
            rec.uidFallbacks += dUidFallbacks;
            rec.dnsBypass += dDnsBypass;

            if (v3) {
                long[] u8 = new long[TunEngine.UID_STAT_COUNT];
                for (int slot = 0; slot < DailyStats.APP_COUNT; slot++) {
                    int queryUid = (slot == DailyStats.APP_OTHER)
                            ? android.os.Process.INVALID_UID
                            : resolvedTargetUids[slot];
                    if (slot != DailyStats.APP_OTHER && queryUid < 0) {
                        continue;
                    }
                    java.util.Arrays.fill(u8, 0L);
                    if (TunEngine.nativeGetUidStats(queryUid, u8)) {
                        long[] prev = lastFlushedPerUid[slot];
                        long duDown = Math.max(0L, u8[TunEngine.UID_STAT_BYTES_DOWN] - prev[TunEngine.UID_STAT_BYTES_DOWN]);
                        long duUp = Math.max(0L, u8[TunEngine.UID_STAT_BYTES_UP] - prev[TunEngine.UID_STAT_BYTES_UP]);
                        long duFlows = Math.max(0L, u8[TunEngine.UID_STAT_FLOWS] - prev[TunEngine.UID_STAT_FLOWS]);
                        long duBurstConsumed = Math.max(0L, u8[TunEngine.UID_STAT_BURST_CONSUMED] - prev[TunEngine.UID_STAT_BURST_CONSUMED]);
                        long duBurstDepl = Math.max(0L, u8[TunEngine.UID_STAT_BURST_DEPLETIONS] - prev[TunEngine.UID_STAT_BURST_DEPLETIONS]);
                        long duWaitCap = Math.max(0L, u8[TunEngine.UID_STAT_WAIT_CAP_HITS] - prev[TunEngine.UID_STAT_WAIT_CAP_HITS]);
                        long duActive = Math.max(0L, u8[TunEngine.UID_STAT_ACTIVE_SECONDS] - prev[TunEngine.UID_STAT_ACTIVE_SECONDS]);
                        long duDropped = Math.max(0L, u8[TunEngine.UID_STAT_DROPPED_UDP] - prev[TunEngine.UID_STAT_DROPPED_UDP]);
                        System.arraycopy(u8, 0, prev, 0, TunEngine.UID_STAT_COUNT);
                        rec.app(slot).add(
                                duDown, duUp, duFlows, duActive,
                                duBurstConsumed, duBurstDepl, duWaitCap, duDropped);
                    }
                }
            } else {
                rec.app(DailyStats.APP_OTHER).add(
                        dDownFallback, dUpFallback, dFlows, dActiveSec,
                        dBurstConsumed, dBurstDepletions, dWaitCapHits, dDropped);
            }

            sp.edit()
                    .putLong(Prefs.KEY_SESSION_BYTES, total)
                    .putLong(Prefs.KEY_TODAY_BYTES, todayBytes + delta)
                    .putString(Prefs.KEY_TODAY_DATE, today)
                    .putLong(Prefs.KEY_DROPPED_UDP, dropped)
                    .putLong(Prefs.KEY_DNS_BYPASS, dnsBypass)
                    .putLong(Prefs.KEY_UID_HITS, uidHits)
                    .putLong(Prefs.KEY_UID_FALLBACKS, uidFallbacks)
                    .putLong(Prefs.KEY_SESSION_FLOWS, flows)
                    .putLong(Prefs.KEY_SESSION_ACTIVE_SEC, activeSec)
                    .putLong(Prefs.KEY_SESSION_BURST_CONSUMED, burstConsumed)
                    .putLong(Prefs.KEY_SESSION_BURST_DEPLETIONS, burstDepletions)
                    .putLong(Prefs.KEY_SESSION_WAIT_CAP_HITS, waitCapHits)
                    .putString(Prefs.KEY_DAILY_STATS_JSON, history.toJson())
                    .apply();
        }
    }

    private void startStatsWriter(long expectedVpnGen) {
        stopStatsWriter();
        Thread t = new Thread(() -> {
            while (!Thread.currentThread().isInterrupted()
                    && !serviceDestroyed
                    && vpnUp
                    && vpnGeneration.get() == expectedVpnGen) {
                try {
                    Thread.sleep(STATS_INTERVAL_MS);
                } catch (InterruptedException e) {
                    return;
                }
                if (vpnGeneration.get() != expectedVpnGen || !vpnUp) {
                    return;
                }
                if (activeEngine == RatePolicy.ENGINE_V2_DIRECT) {
                    flushDirectStats(false);
                } else {
                    flushStats(this.socks, false);
                }
            }
        }, "stats-writer");
        statsThread = t;
        t.start();
    }

    private void stopStatsWriter() {
        Thread t = statsThread;
        statsThread = null;
        if (t != null) {
            t.interrupt();
        }
    }
}
