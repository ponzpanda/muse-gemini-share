package app.bandlimiter;

/** JNI bridge to the tun2socks c-shared library (see engine-spike/ENGINE.md). */
public final class TunEngine {
    static {
        System.loadLibrary("tun2socks");
        System.loadLibrary("tun2socksjni");
    }

    private TunEngine() {}

    /** Returns 0 on success, negative error codes on validation failure. */
    public static native int nativeStart(int tunFd, String proxyUrl, int mtu, String logLevel);

    public static native void nativeStop();

    public static native String nativeVersion();
}
