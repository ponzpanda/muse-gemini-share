package app.muse.bandlimiter;

import android.content.Context;
import android.content.SharedPreferences;

import java.time.LocalDate;

public final class Prefs {
    public static final String FILE = "bandlimiter";
    public static final String KEY_ENABLED = "enabled";
    public static final String KEY_MODE = "mode"; // 0=auto, 1=always, 2=off
    public static final String KEY_BRAVE_KBPS = "brave_kbps";
    public static final String KEY_YOUTUBE_KBPS = "youtube_kbps";
    public static final String KEY_X_KBPS = "x_kbps";
    public static final String KEY_BRAVE_BURST_KB = "brave_burst_kb";
    public static final String KEY_YOUTUBE_BURST_KB = "youtube_burst_kb";
    public static final String KEY_X_BURST_KB = "x_burst_kb";
    public static final String KEY_STATUS = "status";
    public static final String KEY_CUR_KBPS = "cur_kbps";
    public static final String KEY_CUR_PKG = "cur_pkg";
    public static final String KEY_FG_SOURCE = "fg_source";
    public static final String KEY_SESSION_BYTES = "session_bytes";
    public static final String KEY_TODAY_BYTES = "today_bytes";
    public static final String KEY_TODAY_DATE = "today_date";
    public static final String KEY_DROPPED_UDP = "dropped_udp";
    public static final String KEY_DNS_BYPASS = "dns_bypass";
    public static final String KEY_ENGINE_MODE = "engine_mode"; // 0=v1 socks (default), 1=v2 direct
    public static final String KEY_ACTIVE_ENGINE = "active_engine";
    public static final String KEY_UID_HITS = "uid_hits";
    public static final String KEY_UID_FALLBACKS = "uid_fallbacks";

    // Session & daily numeric telemetry (privacy-safe: no IPs, domains, URLs, or PII)
    public static final String KEY_SESSION_FLOWS = "session_flows";
    public static final String KEY_SESSION_ACTIVE_SEC = "session_active_sec";
    public static final String KEY_SESSION_BURST_CONSUMED = "session_burst_consumed";
    public static final String KEY_SESSION_BURST_DEPLETIONS = "session_burst_depletions";
    public static final String KEY_SESSION_WAIT_CAP_HITS = "session_wait_cap_hits";
    public static final String KEY_DAILY_STATS_JSON = "daily_stats_json";

    public static final int MODE_AUTO = RatePolicy.MODE_AUTO;
    public static final int MODE_ALWAYS = RatePolicy.MODE_ALWAYS;
    public static final int MODE_OFF = RatePolicy.MODE_OFF;

    public static final int ENGINE_V1_SOCKS = RatePolicy.ENGINE_V1_SOCKS;
    public static final int ENGINE_V2_DIRECT = RatePolicy.ENGINE_V2_DIRECT;

    public static final String PKG_BRAVE = RatePolicy.PKG_BRAVE;
    public static final String PKG_YOUTUBE = RatePolicy.PKG_YOUTUBE;
    public static final String PKG_X = RatePolicy.PKG_X;

    private Prefs() {}

    public static SharedPreferences get(Context c) {
        return c.getSharedPreferences(FILE, Context.MODE_PRIVATE);
    }

    public static boolean enabled(Context c) {
        return get(c).getBoolean(KEY_ENABLED, false);
    }

    public static int mode(Context c) {
        int m = get(c).getInt(KEY_MODE, MODE_AUTO);
        if (m != MODE_AUTO && m != MODE_ALWAYS && m != MODE_OFF) {
            return MODE_AUTO;
        }
        return m;
    }

    public static int braveKbps(Context c) {
        return RatePolicy.clampKbps(
                get(c).getInt(KEY_BRAVE_KBPS, RatePolicy.DEFAULT_BRAVE_KBPS),
                RatePolicy.DEFAULT_BRAVE_KBPS);
    }

    public static int youtubeKbps(Context c) {
        return RatePolicy.clampKbps(
                get(c).getInt(KEY_YOUTUBE_KBPS, RatePolicy.DEFAULT_YOUTUBE_KBPS),
                RatePolicy.DEFAULT_YOUTUBE_KBPS);
    }

    public static int xKbps(Context c) {
        return RatePolicy.clampKbps(
                get(c).getInt(KEY_X_KBPS, RatePolicy.DEFAULT_X_KBPS),
                RatePolicy.DEFAULT_X_KBPS);
    }

    public static int braveBurstKb(Context c) {
        return RatePolicy.clampBurstKb(
                get(c).getInt(KEY_BRAVE_BURST_KB, RatePolicy.DEFAULT_BRAVE_BURST_KB),
                RatePolicy.DEFAULT_BRAVE_BURST_KB);
    }

    public static int youtubeBurstKb(Context c) {
        return RatePolicy.clampBurstKb(
                get(c).getInt(KEY_YOUTUBE_BURST_KB, RatePolicy.DEFAULT_YOUTUBE_BURST_KB),
                RatePolicy.DEFAULT_YOUTUBE_BURST_KB);
    }

    public static int xBurstKb(Context c) {
        return RatePolicy.clampBurstKb(
                get(c).getInt(KEY_X_BURST_KB, RatePolicy.DEFAULT_X_BURST_KB),
                RatePolicy.DEFAULT_X_BURST_KB);
    }

    public static String todayDateString() {
        return LocalDate.now().toString();
    }

    public static long todayBytes(Context c) {
        SharedPreferences sp = get(c);
        String today = todayDateString();
        if (!today.equals(sp.getString(KEY_TODAY_DATE, ""))) {
            return 0L;
        }
        return Math.max(0L, sp.getLong(KEY_TODAY_BYTES, 0L));
    }

    public static String fgSource(Context c) {
        return get(c).getString(KEY_FG_SOURCE, "未検出");
    }

    public static String curPkg(Context c) {
        return get(c).getString(KEY_CUR_PKG, "");
    }

    public static long droppedUdp(Context c) {
        return Math.max(0L, get(c).getLong(KEY_DROPPED_UDP, 0L));
    }

    public static long dnsBypass(Context c) {
        return Math.max(0L, get(c).getLong(KEY_DNS_BYPASS, 0L));
    }

    public static int engineMode(Context c) {
        return RatePolicy.normalizeEngineMode(get(c).getInt(KEY_ENGINE_MODE, ENGINE_V1_SOCKS));
    }

    public static int activeEngine(Context c) {
        return RatePolicy.normalizeEngineMode(get(c).getInt(KEY_ACTIVE_ENGINE, ENGINE_V1_SOCKS));
    }

    public static long uidHits(Context c) {
        return Math.max(0L, get(c).getLong(KEY_UID_HITS, 0L));
    }

    public static long uidFallbacks(Context c) {
        return Math.max(0L, get(c).getLong(KEY_UID_FALLBACKS, 0L));
    }

    public static long sessionFlows(Context c) {
        return Math.max(0L, get(c).getLong(KEY_SESSION_FLOWS, 0L));
    }

    public static long sessionActiveSec(Context c) {
        return Math.max(0L, get(c).getLong(KEY_SESSION_ACTIVE_SEC, 0L));
    }

    public static long sessionBurstConsumed(Context c) {
        return Math.max(0L, get(c).getLong(KEY_SESSION_BURST_CONSUMED, 0L));
    }

    public static long sessionBurstDepletions(Context c) {
        return Math.max(0L, get(c).getLong(KEY_SESSION_BURST_DEPLETIONS, 0L));
    }

    public static long sessionWaitCapHits(Context c) {
        return Math.max(0L, get(c).getLong(KEY_SESSION_WAIT_CAP_HITS, 0L));
    }

    public static DailyStats.History dailyStatsHistory(Context c) {
        return DailyStats.History.fromJson(get(c).getString(KEY_DAILY_STATS_JSON, ""));
    }

    public static String engineLabel(int engineMode) {
        return (engineMode == ENGINE_V2_DIRECT)
                ? "v2 Direct（per-UID）"
                : "v0.7.2（SOCKS5・既定）";
    }

    public static String modeLabel(int mode) {
        if (mode == MODE_ALWAYS) return "ON固定";
        if (mode == MODE_OFF) return "解除";
        return "自動";
    }
}
