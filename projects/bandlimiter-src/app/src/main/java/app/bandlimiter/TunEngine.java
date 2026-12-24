package app.bandlimiter;

/**
 * JNI bridge to the tun2socks c-shared library (package fixed for JNI symbol compatibility;
 * see SPEC.md §3.5 and engine-v2/ENGINE_V2.md).
 *
 * Preserves full backward compatibility with v0.6/v0.7.2 (nativeStart/nativeStop/nativeVersion)
 * while exposing the v2 Direct Engine per-UID API (API v2) and burst/telemetry extensions (API v3).
 */
public final class TunEngine {
    static {
        System.loadLibrary("tun2socks");
        System.loadLibrary("tun2socksjni");
    }

    // Legacy v2 6-element global stats indices
    public static final int STAT_BYTES_DOWN = 0;
    public static final int STAT_BYTES_UP = 1;
    public static final int STAT_DROPPED_UDP = 2;
    public static final int STAT_DNS_BYPASS = 3;
    public static final int STAT_UID_HITS = 4;
    public static final int STAT_UID_FALLBACKS = 5;
    public static final int STAT_COUNT = 6;

    // Extended API v3 12-element global stats indices
    public static final int STAT_V2_FLOWS_TOTAL = 6;
    public static final int STAT_V2_BURST_CONSUMED = 7;
    public static final int STAT_V2_BURST_DEPLETIONS = 8;
    public static final int STAT_V2_WAIT_CAP_HITS = 9;
    public static final int STAT_V2_ACTIVE_SECONDS = 10;
    public static final int STAT_V2_RESERVED = 11;
    public static final int STAT_V2_COUNT = 12;

    // Per-UID 8-element stats indices (uid < 0 queries default/fallback bucket)
    public static final int UID_STAT_BYTES_DOWN = 0;
    public static final int UID_STAT_BYTES_UP = 1;
    public static final int UID_STAT_FLOWS = 2;
    public static final int UID_STAT_BURST_CONSUMED = 3;
    public static final int UID_STAT_BURST_DEPLETIONS = 4;
    public static final int UID_STAT_WAIT_CAP_HITS = 5;
    public static final int UID_STAT_ACTIVE_SECONDS = 6;
    public static final int UID_STAT_DROPPED_UDP = 7;
    public static final int UID_STAT_COUNT = 8;

    /** Callback invoked from Go once per new TCP connection or UDP session. */
    public interface UidResolver {
        int resolveUid(int protocol, byte[] localIp, int localPort,
                       byte[] remoteIp, int remotePort);
    }

    private TunEngine() {}

    // --- Legacy v0.6 / v0.7.2 API (unchanged) ---

    /** Returns 0 on success, negative error codes on validation failure. */
    public static native int nativeStart(int tunFd, String proxyUrl, int mtu, String logLevel);

    public static native void nativeStop();

    public static native String nativeVersion();

    // --- v2 Direct Engine API ---

    /** Returns >= 2 for v2 Direct Engine, >= 3 when burst/per-UID telemetry extensions exist. */
    public static native int nativeV2ApiVersion();

    public static native boolean nativeSetUidResolver(Object resolver);

    /**
     * Starts direct-dial gVisor data plane (no SOCKS5, no engine.Start Fatalf).
     * tunFd is dup'd with F_DUPFD_CLOEXEC on the native side so Java keeps PFD ownership.
     */
    public static native int nativeStartDirect(int tunFd, int mtu, long defaultDownBps, long defaultUpBps);

    public static native void nativeStopDirect();

    public static native void nativeSetUidRate(int uid, long downBps, long upBps);

    public static native void nativeSetDefaultRate(long downBps, long upBps);

    public static native boolean nativeGetDirectStats(long[] outStats);

    // --- v2.1 (API v3) Burst & Per-UID Telemetry Extensions ---

    public static native void nativeSetUidBurst(int uid, long downBurstBytes, long upBurstBytes);

    public static native void nativeSetDefaultBurst(long downBurstBytes, long upBurstBytes);

    public static native boolean nativeGetDirectStatsV2(long[] outStats);

    public static native boolean nativeGetUidStats(int uid, long[] outStats);

    /** Safely probes whether the loaded native libraries include the v2 Direct API. */
    public static boolean isDirectSupported() {
        try {
            return nativeV2ApiVersion() >= 2;
        } catch (UnsatisfiedLinkError | RuntimeException e) {
            return false;
        }
    }

    /** Safely probes whether the loaded native libraries include API v3 burst/telemetry. */
    public static boolean isBurstAndTelemetrySupported() {
        try {
            return nativeV2ApiVersion() >= 3;
        } catch (UnsatisfiedLinkError | RuntimeException e) {
            return false;
        }
    }
}
