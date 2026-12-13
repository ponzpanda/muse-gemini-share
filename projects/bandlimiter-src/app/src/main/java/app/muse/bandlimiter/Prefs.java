package app.muse.bandlimiter;

import android.content.Context;
import android.content.SharedPreferences;

public final class Prefs {
    public static final String FILE = "bandlimiter";
    public static final String KEY_ENABLED = "enabled";
    public static final String KEY_MODE = "mode"; // 0=auto, 1=always, 2=off
    public static final String KEY_BRAVE_KBPS = "brave_kbps";
    public static final String KEY_X_KBPS = "x_kbps";
    public static final String KEY_STATUS = "status";
    public static final String KEY_CUR_KBPS = "cur_kbps";
    public static final String KEY_SESSION_BYTES = "session_bytes";
    public static final String KEY_TODAY_BYTES = "today_bytes";
    public static final String KEY_TODAY_DATE = "today_date";

    public static final int MODE_AUTO = 0;
    public static final int MODE_ALWAYS = 1;
    public static final int MODE_OFF = 2;

    public static final String PKG_BRAVE = "com.brave.browser";
    public static final String PKG_X = "com.twitter.android";

    private Prefs() {}

    public static SharedPreferences get(Context c) {
        return c.getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    public static boolean enabled(Context c) {
        return get(c).getBoolean(KEY_ENABLED, false);
    }

    public static int mode(Context c) {
        return get(c).getInt(KEY_MODE, MODE_AUTO);
    }

    public static int braveKbps(Context c) {
        return get(c).getInt(KEY_BRAVE_KBPS, 500);
    }

    public static int xKbps(Context c) {
        return get(c).getInt(KEY_X_KBPS, 1000);
    }
}
