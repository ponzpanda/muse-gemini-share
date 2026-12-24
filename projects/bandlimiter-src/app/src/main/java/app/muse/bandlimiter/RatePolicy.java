package app.muse.bandlimiter;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.List;
import java.util.Map;

/**
 * Pure Java rate resolution, DNS filtering, engine selection, and polling policy for BandLimiter.
 */
public final class RatePolicy {
    public static final int MODE_AUTO = 0;
    public static final int MODE_ALWAYS = 1;
    public static final int MODE_OFF = 2;

    /** Legacy v0.7.2 path: tun2socks -> loopback SOCKS5 -> Java SocksServer (default). */
    public static final int ENGINE_V1_SOCKS = 0;
    /** Experimental v2 Direct path: fdbased.Open + core.CreateStack + per-UID direct dial. */
    public static final int ENGINE_V2_DIRECT = 1;

    public static final String PKG_BRAVE = "com.brave.browser";
    public static final String PKG_YOUTUBE = "com.google.android.youtube";
    public static final String PKG_X = "com.twitter.android";

    public static final String[] TARGET_PACKAGES = {
            PKG_BRAVE,
            PKG_YOUTUBE,
            PKG_X
    };

    public static final int DEFAULT_BRAVE_KBPS = 500;
    public static final int DEFAULT_YOUTUBE_KBPS = 500;
    public static final int DEFAULT_X_KBPS = 1000;

    public static final int[] VIDEO_PRESETS_KBPS = { 300, 500, 800 };
    public static final int[] X_PRESETS_KBPS = { 600, 1000, 1500 };

    // Initial burst capacities (KiB): allow small UI/search bursts (150-350KB) to
    // render immediately without raising sustained average bitrates.
    public static final int DEFAULT_BRAVE_BURST_KB = 256;
    public static final int DEFAULT_YOUTUBE_BURST_KB = 384;
    public static final int DEFAULT_X_BURST_KB = 256;

    public static final int[] BURST_PRESETS_KB = { 128, 256, 384, 512 };
    public static final int MIN_BURST_KB = 16;
    public static final int MAX_BURST_KB = 2048;
    public static final long MAX_UP_BURST_BYTES = 65536L; // 64 KiB cap for upload bursts

    public static final String NOTIF_TEXT_LIMITING = "制限中";
    public static final String NOTIF_TEXT_UNLIMITED = "無制限";

    public static final int MIN_KBPS = 50;
    public static final int MAX_KBPS = 100000;

    public static final String FALLBACK_DNS_IPV4 = "8.8.8.8";

    public static final long POLL_USAGE_ACTIVE_MS = 3000L;
    public static final long POLL_DUMPSYS_ACTIVE_MS = 5000L;
    public static final long POLL_FAILURE_BACKOFF_MAX_MS = 30000L;

    private static final int MAX_BACKOFF_SHIFT = 10;

    private RatePolicy() {}

    public static boolean isTargetPackage(String pkg) {
        if (pkg == null) {
            return false;
        }
        return PKG_BRAVE.equals(pkg) || PKG_YOUTUBE.equals(pkg) || PKG_X.equals(pkg);
    }

    public static String displayName(String pkg) {
        if (PKG_BRAVE.equals(pkg)) {
            return "Brave";
        }
        if (PKG_YOUTUBE.equals(pkg)) {
            return "YouTube";
        }
        if (PKG_X.equals(pkg)) {
            return "X";
        }
        return "最小レート";
    }

    public static int clampKbps(int kbps, int fallback) {
        int value = (kbps <= 0) ? fallback : kbps;
        if (value < MIN_KBPS) {
            return MIN_KBPS;
        }
        if (value > MAX_KBPS) {
            return MAX_KBPS;
        }
        return value;
    }

    public static int minTargetKbps(int braveKbps, int youtubeKbps, int xKbps) {
        int b = clampKbps(braveKbps, DEFAULT_BRAVE_KBPS);
        int y = clampKbps(youtubeKbps, DEFAULT_YOUTUBE_KBPS);
        int x = clampKbps(xKbps, DEFAULT_X_KBPS);
        return Math.min(b, Math.min(y, x));
    }

    /**
     * Whether the monitoring service should be running for the given enabled
     * flag and mode. MODE_OFF never runs the monitoring service (BLR-12).
     */
    public static boolean shouldRunService(boolean enabled, int mode) {
        return enabled && mode != MODE_OFF;
    }

    /**
     * Foreground polling is permitted only while the screen is interactive and
     * the keyguard (lock screen) is not locked (BLR-06).
     */
    public static boolean canPollForeground(boolean screenInteractive, boolean keyguardLocked) {
        return screenInteractive && !keyguardLocked;
    }

    public static int resolveKbps(
            String fgPkg,
            boolean screenInteractive,
            int braveKbps,
            int youtubeKbps,
            int xKbps) {
        int b = clampKbps(braveKbps, DEFAULT_BRAVE_KBPS);
        int y = clampKbps(youtubeKbps, DEFAULT_YOUTUBE_KBPS);
        int x = clampKbps(xKbps, DEFAULT_X_KBPS);
        if (!screenInteractive || !isTargetPackage(fgPkg)) {
            return Math.min(b, Math.min(y, x));
        }
        if (PKG_BRAVE.equals(fgPkg)) {
            return b;
        }
        if (PKG_YOUTUBE.equals(fgPkg)) {
            return y;
        }
        if (PKG_X.equals(fgPkg)) {
            return x;
        }
        return Math.min(b, Math.min(y, x));
    }

    public static int resolveKbps(
            String fgPkg,
            boolean screenInteractive,
            boolean keyguardLocked,
            int braveKbps,
            int youtubeKbps,
            int xKbps) {
        return resolveKbps(
                fgPkg,
                canPollForeground(screenInteractive, keyguardLocked),
                braveKbps,
                youtubeKbps,
                xKbps);
    }

    public static long kbpsToBytesPerSec(int kbps) {
        return Math.max(1000L, (kbps * 1000L) / 8L);
    }

    /**
     * Selects the first non-loopback, non-unspecified IPv4 DNS address string, or null if none.
     */
    /**
     * Priority of a non-VPN underlying network when several are up at once
     * (e.g. Wi-Fi + mobile). Validated beats unvalidated; among equally
     * validated networks the unmetered one (Wi-Fi) wins, matching the
     * system default-route choice in auto mode.
     */
    public static int underlyingScore(boolean validated, boolean notMetered) {
        return (validated ? 2 : 0) + (notMetered ? 1 : 0);
    }

    public static String selectIpv4Dns(List<? extends InetAddress> dnsServers) {
        if (dnsServers == null || dnsServers.isEmpty()) {
            return null;
        }
        for (InetAddress addr : dnsServers) {
            if (addr instanceof Inet4Address
                    && !addr.isLoopbackAddress()
                    && !addr.isAnyLocalAddress()) {
                String host = addr.getHostAddress();
                if (host != null && !host.isEmpty()) {
                    return host;
                }
            }
        }
        return null;
    }

    /**
     * Computes the next foreground poll delay in milliseconds, or -1L when screen is non-interactive.
     */
    public static long nextPollDelayMs(
            boolean screenInteractive,
            boolean usingUsageStats,
            int consecutiveFailures) {
        if (!screenInteractive) {
            return -1L;
        }
        long base = usingUsageStats ? POLL_USAGE_ACTIVE_MS : POLL_DUMPSYS_ACTIVE_MS;
        if (consecutiveFailures <= 0) {
            return base;
        }
        int shift = Math.min(consecutiveFailures, MAX_BACKOFF_SHIFT);
        long delay = base * (1L << shift);
        return Math.min(POLL_FAILURE_BACKOFF_MAX_MS, delay);
    }

    /**
     * Computes the next foreground poll delay in milliseconds, or -1L when
     * screen is non-interactive or keyguard is locked (BLR-06).
     */
    public static long nextPollDelayMs(
            boolean screenInteractive,
            boolean keyguardLocked,
            boolean usingUsageStats,
            int consecutiveFailures) {
        return nextPollDelayMs(
                canPollForeground(screenInteractive, keyguardLocked),
                usingUsageStats,
                consecutiveFailures);
    }

    /**
     * Normalizes persisted engine mode; any unknown value falls back to the
     * stable v0.7.2 default (ENGINE_V1_SOCKS).
     */
    public static int normalizeEngineMode(int mode) {
        return (mode == ENGINE_V2_DIRECT) ? ENGINE_V2_DIRECT : ENGINE_V1_SOCKS;
    }

    /**
     * Determines the effective engine mode. v2 Direct is activated only when
     * explicitly selected AND the loaded native .so exports the v2 API;
     * otherwise falls back safely to the v0.7.2 SOCKS path.
     */
    public static int resolveEffectiveEngine(int requestedMode, boolean v2NativeSupported) {
        if (normalizeEngineMode(requestedMode) == ENGINE_V2_DIRECT && v2NativeSupported) {
            return ENGINE_V2_DIRECT;
        }
        return ENGINE_V1_SOCKS;
    }

    /**
     * Foreground app polling (UsageStats / dumpsys) is required only by the
     * legacy v0.7.2 SOCKS path. v2 Direct resolves per-UID via ConnectivityManager.
     */
    public static boolean needsForegroundPolling(int effectiveEngine) {
        return normalizeEngineMode(effectiveEngine) != ENGINE_V2_DIRECT;
    }

    /**
     * Pure-Java per-UID rate lookup with safe fallback when UID resolution fails
     * (uid < 0 / INVALID_UID) or the UID is not registered in the map.
     */
    public static long resolveUidRateBps(int uid, Map<Integer, Long> uidRatesBps, long fallbackBps) {
        long safeFallback = Math.max(0L, fallbackBps);
        if (uid >= 0 && uidRatesBps != null) {
            Long rate = uidRatesBps.get(uid);
            if (rate != null && rate > 0L) {
                return rate;
            }
        }
        return safeFallback;
    }

    public static String directNotificationText(int braveKbps, int youtubeKbps, int xKbps) {
        int b = clampKbps(braveKbps, DEFAULT_BRAVE_KBPS);
        int y = clampKbps(youtubeKbps, DEFAULT_YOUTUBE_KBPS);
        int x = clampKbps(xKbps, DEFAULT_X_KBPS);
        return "制限中(v2 per-UID): B" + b + "/Y" + y + "/X" + x + "kbps";
    }

    /**
     * Fixed silent foreground notification copy (never includes foreground app,
     * dynamic kbps, or stats so app/rate changes never trigger notification updates).
     */
    public static String fixedNotificationText(boolean limiting) {
        return limiting ? NOTIF_TEXT_LIMITING : NOTIF_TEXT_UNLIMITED;
    }

    public static int clampBurstKb(int kb, int fallback) {
        int value = (kb <= 0) ? fallback : kb;
        if (value < MIN_BURST_KB) {
            return MIN_BURST_KB;
        }
        if (value > MAX_BURST_KB) {
            return MAX_BURST_KB;
        }
        return value;
    }

    public static int minTargetBurstKb(int braveBurstKb, int youtubeBurstKb, int xBurstKb) {
        int b = clampBurstKb(braveBurstKb, DEFAULT_BRAVE_BURST_KB);
        int y = clampBurstKb(youtubeBurstKb, DEFAULT_YOUTUBE_BURST_KB);
        int x = clampBurstKb(xBurstKb, DEFAULT_X_BURST_KB);
        return Math.min(b, Math.min(y, x));
    }

    public static int resolveBurstKb(
            String fgPkg,
            boolean screenInteractive,
            boolean keyguardLocked,
            int braveBurstKb,
            int youtubeBurstKb,
            int xBurstKb) {
        int b = clampBurstKb(braveBurstKb, DEFAULT_BRAVE_BURST_KB);
        int y = clampBurstKb(youtubeBurstKb, DEFAULT_YOUTUBE_BURST_KB);
        int x = clampBurstKb(xBurstKb, DEFAULT_X_BURST_KB);
        if (!canPollForeground(screenInteractive, keyguardLocked) || !isTargetPackage(fgPkg)) {
            return Math.min(b, Math.min(y, x));
        }
        if (PKG_BRAVE.equals(fgPkg)) {
            return b;
        }
        if (PKG_YOUTUBE.equals(fgPkg)) {
            return y;
        }
        if (PKG_X.equals(fgPkg)) {
            return x;
        }
        return Math.min(b, Math.min(y, x));
    }

    public static long burstKbToBytes(int kb) {
        int clamped = clampBurstKb(kb, MIN_BURST_KB);
        return clamped * 1024L;
    }

    /**
     * Caps upload burst to 64 KiB so upload handshakes/queries pass instantly
     * without allowing excessive initial upload spikes.
     */
    public static long upBurstBytesForDown(long downBurstBytes) {
        long safe = Math.max(TokenBucket.MIN_BURST_BYTES, downBurstBytes);
        return Math.min(safe, MAX_UP_BURST_BYTES);
    }

    /**
     * Effective average throughput in kbps across active transfer seconds.
     * Returns 0.0 when no active transfer seconds have been observed.
     */
    public static double effectiveKbps(long totalBytes, long activeSeconds) {
        if (totalBytes <= 0L || activeSeconds <= 0L) {
            return 0.0;
        }
        return ((double) totalBytes * 8.0) / ((double) activeSeconds * 1000.0);
    }
}
