package app.muse.bandlimiter;

import java.net.Inet4Address;
import java.net.InetAddress;
import java.util.List;

/**
 * Pure Java rate resolution, DNS filtering, and polling policy for BandLimiter v0.7.2.
 */
public final class RatePolicy {
    public static final int MODE_AUTO = 0;
    public static final int MODE_ALWAYS = 1;
    public static final int MODE_OFF = 2;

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
}
