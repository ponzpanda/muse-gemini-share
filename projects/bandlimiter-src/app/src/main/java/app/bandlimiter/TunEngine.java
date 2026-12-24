package app.bandlimiter;

/**
 * JNI bridge to the tun2socks c-shared library (package fixed for JNI symbol compatibility;
 * see SPEC.md §3.5 and engine-v2/ENGINE_V2.md).
 *
 * Preserves full backward compatibility with v0.6/v0.7.2 (nativeStart/nativeStop/nativeVersion)
 * while exposing the v2 Direct Engine per-UID API when a v2-enabled .so is loaded.
 */
public final class TunEngine {
    static {
        System.loadLibrary("tun2socks");
        System.loadLibrary("tun2socksjni");
    }

    public static final int STAT_BYTES_DOWN = 0;
    public static final int STAT_BYTES_UP = 1;
    public static final int STAT_DROPPED_UDP = 2;
    public static final int STAT_DNS_BYPASS = 3;
    public static final int STAT_UID_HITS = 4;
    public static final int STAT_UID_FALLBACKS = 5;
    public static final int STAT_COUNT = 6;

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

    /** Returns >= 2 when the loaded native library supports v2 Direct Engine. */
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

    /** Safely probes whether the loaded native libraries include the v2 Direct API. */
    public static boolean isDirectSupported() {
        try {
            return nativeV2ApiVersion() >= 2;
        } catch (UnsatisfiedLinkError | RuntimeException e) {
            return false;
        }
    }
}
