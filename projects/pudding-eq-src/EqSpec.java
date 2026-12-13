package app.muse.puddingeq;

import android.content.SharedPreferences;

import java.util.Arrays;
import java.util.HashSet;
import java.util.Locale;
import java.util.Set;

/** Shared constants: the Pudding curve defaults, bypass flag, and target apps. */
public final class EqSpec {
    public static final String PREFS = "eq";
    public static final String KEY_ENABLED = "enabled";
    /** Quick A/B bypass toggle without stopping the resident service. */
    public static final String KEY_EQ_ACTIVE = "eq_active";
    public static final String KEY_PREAMP = "preamp";
    public static final String KEY_STATUS = "status";
    public static final String KEY_DEBUG = "debug";
    /** v0.7: high-resolution engine (large FFT + 128 bin-aware bands). */
    public static final String KEY_HIRES = "hires_engine";
    /** One-time migration key that pins the settled curve into prefs. */
    public static final String KEY_FIXED_CURVE = "fixed_v13";

    /** Logical band center frequencies (Hz) of the fixed curve. */
    public static final float[] FREQS = {50f, 80f, 200f, 2500f, 4500f, 8200f};
    /**
     * Best default gains (dB). 2026-11-29 balance: the user first ran
     * preamp 0 dB and tried +0.5 over the settled +4.5 bass, but some
     * songs clipped, so they settled at +0.25 -> 50 Hz and the 80 Hz
     * shelf are +4.75. Everything else is the 2026-11-27 settled curve.
     */
    public static final float[] DEFAULT_GAINS = {4.75f, 4.75f, -4.5f, 3.0f, -2.5f, -5.0f};
    /** Default Q values from the settled curve (80 Hz is a low shelf). */
    public static final float[] DEFAULT_QS = {0.90f, 0.71f, 0.80f, 2.00f, 1.50f, 3.00f};
    /** Index of the low-shelf band (80 Hz); all others are peaking. */
    public static final int SHELF_INDEX = 1;
    /**
     * 2026-11-29: the summed curve peaks at +8.52 dB (46 Hz), so preamp
     * 0 dB can clip loud low-frequency content before Bluetooth encode.
     * -2.25 dB is the middle ground between 0 and -4.5 dB, recovering
     * headroom while keeping loudness (volume is made up on the phone
     * after decoding via absolute volume).
     */
    public static final float DEFAULT_PREAMP = -2.25f;

    /**
     * v1.4 safety-net limiter parameters (protects against clipping on
     * loud low-frequency peaks with -2.25 dB preamp; release 60 ms /
     * ratio 10:1 chosen to avoid pumping on consecutive bass hits).
     */
    public static final float LIMITER_THRESHOLD_DB = -1.0f;
    public static final float LIMITER_ATTACK_MS = 1.0f;
    public static final float LIMITER_RELEASE_MS = 60.0f;
    public static final float LIMITER_RATIO = 10.0f;
    public static final float LIMITER_POST_GAIN_DB = 0.0f;

    public static final float PREAMP_MIN = -6.0f;
    public static final float PREAMP_MAX = 0.0f;
    public static final float GAIN_MIN = -12f;
    public static final float GAIN_MAX = 6f;
    public static final float Q_MIN = 0.5f;
    public static final float Q_MAX = 4.0f;

    /** Apps whose audio sessions get the EQ. */
    public static final Set<String> TARGET_PACKAGES = new HashSet<>(Arrays.asList(
            "com.spotify.music",
            "com.google.android.youtube",
            "com.google.android.apps.youtube.music",
            "com.brave.browser",
            "com.sonyericsson.music"));

    public static String gainKey(int i) {
        return "gain_" + i;
    }

    public static String qKey(int i) {
        return "q_" + i;
    }

    public static boolean isEqActive(SharedPreferences p) {
        return p.getBoolean(KEY_EQ_ACTIVE, true);
    }

    public static float getPreamp(SharedPreferences p) {
        return p.getFloat(KEY_PREAMP, DEFAULT_PREAMP);
    }

    /**
     * Pin the best curve constants into prefs once, overwriting any values
     * left over from pre-v1.3 installs while keeping subsequent user tweaks.
     */
    public static void applyFixedCurve(SharedPreferences p) {
        if (p.getBoolean(KEY_FIXED_CURVE, false)) {
            return;
        }
        resetToBestCurve(p);
    }

    /** Reset preamp, gains, and Q values back to the settled best defaults. */
    public static void resetToBestCurve(SharedPreferences p) {
        SharedPreferences.Editor e = p.edit();
        e.putFloat(KEY_PREAMP, DEFAULT_PREAMP);
        for (int i = 0; i < FREQS.length; i++) {
            e.putFloat(gainKey(i), DEFAULT_GAINS[i]);
            e.putFloat(qKey(i), DEFAULT_QS[i]);
        }
        e.putBoolean(KEY_FIXED_CURVE, true);
        e.apply();
    }

    public static float[] getGains(SharedPreferences p) {
        float[] g = new float[FREQS.length];
        for (int i = 0; i < g.length; i++) {
            g[i] = p.getFloat(gainKey(i), DEFAULT_GAINS[i]);
        }
        return g;
    }

    public static float[] getQs(SharedPreferences p) {
        float[] q = new float[FREQS.length];
        for (int i = 0; i < q.length; i++) {
            q[i] = p.getFloat(qKey(i), DEFAULT_QS[i]);
        }
        return q;
    }

    public static String formatCurveSummary(SharedPreferences p) {
        float preamp = getPreamp(p);
        float[] g = getGains(p);
        float[] q = getQs(p);
        return String.format(Locale.US,
                "プリアンプ %+.2f dB / 安全網リミッター %.1f dB (1ms / 60ms / 10:1)\n"
                        + "50Hz %+.2f (Q%.2f) ・ 80Hz Shelf %+.2f (Q%.2f) ・ 200Hz %+.2f (Q%.2f)\n"
                        + "2500Hz %+.2f (Q%.2f) ・ 4500Hz %+.2f (Q%.2f) ・ 8200Hz %+.2f (Q%.2f)",
                preamp, LIMITER_THRESHOLD_DB,
                g[0], q[0], g[1], q[1], g[2], q[2],
                g[3], q[3], g[4], q[4], g[5], q[5]);
    }

    private EqSpec() {
    }
}

