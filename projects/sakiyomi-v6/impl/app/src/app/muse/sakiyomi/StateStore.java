package app.muse.sakiyomi;

import android.content.Context;
import android.content.SharedPreferences;

import org.json.JSONArray;
import org.json.JSONObject;

import java.time.Instant;
import java.util.Calendar;
import java.util.TimeZone;

/**
 * Shared prefs & cached state store for the thin v6 Android client.
 * Preserves legacy preference keys (vib_on, quiet_hours_on, auto_pip_on).
 * Never embeds ntfy topics or tokens in code; all values live in SharedPreferences.
 */
public final class StateStore {
    public static final String PREFS = "sakiyomi_prefs";

    // Preserved legacy keys from v4.19 SettingsActivity
    public static final String KEY_VIB = "vib_on";
    public static final String KEY_QUIET_HOURS = "quiet_hours_on";
    public static final String KEY_AUTO_PIP = "auto_pip_on";

    // User-configured server/ntfy connection keys (never hardcoded in APK)
    public static final String KEY_NTFY_SERVER_URL = "ntfy_server_url";
    public static final String KEY_NTFY_TOPIC = "ntfy_topic";
    public static final String KEY_NTFY_TOKEN = "ntfy_token";
    public static final String KEY_LAN_STATE_URL = "lan_state_url";
    public static final String KEY_LAN_STATE_TOKEN = "lan_state_token";

    // Cached state restored from ntfy cache / stream / optional LAN helper
    public static final String CACHE_GOLD_SIGNAL = "v6_cache_gold_signal";
    public static final String CACHE_BASE_SIGNAL = "v6_cache_base_signal";
    public static final String CACHE_RECENT_SETTLEMENTS = "v6_cache_recent_settlements";
    public static final String CACHE_TODAY_STATS = "v6_cache_today_stats";
    public static final String CACHE_LATEST_EVAL = "v6_cache_latest_eval";
    public static final String CACHE_SERVER_STATUS = "v6_cache_server_status";
    public static final String CACHE_SERVER_QUIET = "v6_cache_server_quiet";
    public static final String CACHE_DRIFT_ALERT = "v6_cache_drift_alert";
    public static final String CACHE_SOURCE = "v6_cache_source";
    public static final String CACHE_LIVE_PRICE = "v6_cache_live_price";
    public static final String CACHE_LAST_EVENT_MS = "v6_cache_last_event_ms";
    public static final String CACHE_LAST_EVENT_ID = "v6_cache_last_event_id";


    public static final String DEFAULT_NTFY_SERVER = "https://ntfy.sh";
    public static final String ACTION_STATE_UPDATED = "app.muse.sakiyomi.ACTION_STATE_UPDATED";
    // Self-hosted ntfy: STATUS every 60s, so freshness warnings are tight.
    public static final long WARN_AGE_MS = 3L * 60L * 1000L;    // 3 min without STATUS -> warn
    public static final long DANGER_AGE_MS = 5L * 60L * 1000L;  // 5 min -> stopped warning

    private StateStore() {}

    public static SharedPreferences prefs(Context ctx) {
        return ctx.getSharedPreferences(PREFS, Context.MODE_PRIVATE);
    }

    public static boolean isQuietHoursJst(Context ctx) {
        if (!prefs(ctx).getBoolean(KEY_QUIET_HOURS, true)) {
            return false;
        }
        Calendar cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Tokyo"));
        int h = cal.get(Calendar.HOUR_OF_DAY);
        return h >= 0 && h < 7;
    }

    /** "1分枠" / "5分枠" from horizon_label (default: production 1m). */
    public static String horizonText(JSONObject o) {
        return "5m".equals(o.optString("horizon_label", "1m")) ? "5分枠" : "1分枠";
    }

    public static int horizonMinutes(JSONObject o) {
        return "5m".equals(o.optString("horizon_label", "1m")) ? 5 : 1;
    }

    /** Entry = anchor candle close; settle = entry + horizon. */
    public static long entryMs(JSONObject o) {
        long anchorBar = o.optLong("anchor_bar_open_ms", 0L);
        if (anchorBar > 0L) return anchorBar + 60_000L;
        return parseIsoUtcMs(o.optString("ts_utc", ""), 0L);
    }

    public static long settleMs(JSONObject o) {
        long entry = entryMs(o);
        return entry > 0L ? entry + horizonMinutes(o) * 60_000L : 0L;
    }

    public static String jstHm(long epochMs) {
        if (epochMs <= 0L) return "--:--";
        Calendar cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Tokyo"));
        cal.setTimeInMillis(epochMs);
        return String.format(java.util.Locale.US, "%02d:%02d",
                cal.get(Calendar.HOUR_OF_DAY), cal.get(Calendar.MINUTE));
    }

    public static long parseIsoUtcMs(String isoUtc, long fallbackMs) {
        if (isoUtc == null || isoUtc.isEmpty()) {
            return fallbackMs;
        }
        try {
            return Instant.parse(isoUtc).toEpochMilli();
        } catch (Exception ignored) {
            return fallbackMs;
        }
    }

    /**
     * Ingests a JSON payload received from ntfy message body (signal/2, settlement/1, status/1)
     * or from optional LAN /v6/state (state/1).
     * Returns true if this event is a new non-duplicate live SIGNAL event worth notifying.
     */
    public static boolean ingestPayload(Context ctx, String rawJson, boolean fromCachePoll) {
        if (rawJson == null || rawJson.trim().isEmpty()) {
            return false;
        }
        try {
            JSONObject obj = new JSONObject(rawJson);
            String schema = obj.optString("schema", "");
            String eventType = obj.optString("event_type", "");
            SharedPreferences sp = prefs(ctx);
            SharedPreferences.Editor ed = sp.edit();
            long nowMs = System.currentTimeMillis();

            if ("state/1".equals(schema)) {
                long tsMs = parseIsoUtcMs(obj.optString("server_ts_utc", ""), nowMs);
                ed.putString(CACHE_SERVER_STATUS, obj.optString("status", "UNKNOWN"));
                ed.putBoolean(CACHE_SERVER_QUIET, obj.optBoolean("quiet_hours_jst", false));
                ed.putString(CACHE_SOURCE, obj.optString("source", ""));
                if (!obj.isNull("live_price")) {
                    ed.putString(CACHE_LIVE_PRICE, String.valueOf(obj.optDouble("live_price")));
                }
                JSONObject health = obj.optJSONObject("health");
                if (health != null) {
                    ed.putBoolean(CACHE_DRIFT_ALERT, health.optBoolean("drift_alert", false));
                }
                JSONObject todayStats = obj.optJSONObject("today_stats");
                if (todayStats != null) {
                    ed.putString(CACHE_TODAY_STATS, todayStats.toString());
                }
                JSONObject latestEval = obj.optJSONObject("latest_eval");
                if (latestEval != null) {
                    ed.putString(CACHE_LATEST_EVAL, latestEval.toString());
                }
                JSONArray recent = obj.optJSONArray("recent_settlements");
                if (recent != null) {
                    ed.putString(CACHE_RECENT_SETTLEMENTS, recent.toString());
                }
                // Rebuild active latches cleanly from authoritative state snapshot
                ed.remove(CACHE_GOLD_SIGNAL);
                ed.remove(CACHE_BASE_SIGNAL);
                JSONArray latches = obj.optJSONArray("active_latches");
                if (latches != null) {
                    for (int i = 0; i < latches.length(); i++) {
                        JSONObject s = latches.optJSONObject(i);
                        if (s == null) continue;
                        String tier = s.optString("tier_label", "");
                        if ("GOLD_SUSTAINED".equals(tier)) {
                            ed.putString(CACHE_GOLD_SIGNAL, s.toString());
                        } else if ("BASELINE".equals(tier)) {
                            ed.putString(CACHE_BASE_SIGNAL, s.toString());
                        }
                    }
                }
                updateLastEventMs(sp, ed, tsMs);
                ed.apply();
                return false;
            }

            if ("signal/2".equals(schema) || "SIGNAL".equals(eventType)) {
                String tier = obj.optString("tier_label", "");
                if (!"GOLD_SUSTAINED".equals(tier) && !"BASELINE".equals(tier)) {
                    return false; // Thin app ignores shadow/EXP payloads
                }
                String eventId = obj.optString("event_id", "");
                String prevId = sp.getString(CACHE_LAST_EVENT_ID, "");
                long tsMs = parseIsoUtcMs(obj.optString("ts_utc", ""), nowMs);
                long expMs = parseIsoUtcMs(obj.optString("expires_at_utc", ""), tsMs + 60_000L);
                obj.put("expires_at_ms", expMs);

                if ("GOLD_SUSTAINED".equals(tier)) {
                    ed.putString(CACHE_GOLD_SIGNAL, obj.toString());
                } else {
                    ed.putString(CACHE_BASE_SIGNAL, obj.toString());
                }
                if (!obj.isNull("anchor_price")) {
                    ed.putString(CACHE_LIVE_PRICE, String.valueOf(obj.optDouble("anchor_price")));
                }
                ed.putString(CACHE_SOURCE, obj.optString("source", ""));
                updateLastEventMs(sp, ed, tsMs);
                // Quiet-hours suppression is decided here by the user's
                // toggle (NtfyService checks isQuietHoursJst), not by the
                // server's quiet_suppressed flag.
                boolean isNewLive = (!fromCachePoll)
                        && !eventId.isEmpty()
                        && !eventId.equals(prevId)
                        && !"SILENT_LOG".equals(obj.optString("priority", ""));
                if (isNewLive) {
                    ed.putString(CACHE_LAST_EVENT_ID, eventId);
                }
                ed.apply();
                return isNewLive;
            }

            if ("settlement/1".equals(schema) || "SETTLEMENT".equals(eventType)) {
                String tier = obj.optString("tier_label", "");
                if (!"GOLD_SUSTAINED".equals(tier) && !"BASELINE".equals(tier)) {
                    return false;
                }
                String parentId = obj.optString("parent_event_id", "");
                // Clear matching active latch if settled
                clearLatchIfMatches(sp, ed, CACHE_GOLD_SIGNAL, parentId);
                clearLatchIfMatches(sp, ed, CACHE_BASE_SIGNAL, parentId);
                prependRecentSettlement(sp, ed, obj);
                JSONObject todayStats = obj.optJSONObject("today_stats");
                if (todayStats != null) {
                    ed.putString(CACHE_TODAY_STATS, todayStats.toString());
                }
                JSONArray recent = obj.optJSONArray("recent_settlements");
                if (recent != null && recent.length() > 0) {
                    ed.putString(CACHE_RECENT_SETTLEMENTS, recent.toString());
                }
                long tsMs = parseIsoUtcMs(obj.optString("ts_utc", ""), nowMs);
                updateLastEventMs(sp, ed, tsMs);
                ed.apply();
                return false;
            }

            if ("status/1".equals(schema) || "STATUS".equals(eventType)) {
                long tsMs = parseIsoUtcMs(obj.optString("ts_utc", ""), nowMs);
                ed.putString(CACHE_SERVER_STATUS, obj.optString("status", "UNKNOWN"));
                ed.putBoolean(CACHE_SERVER_QUIET, obj.optBoolean("quiet_hours_jst", false));
                ed.putBoolean(CACHE_DRIFT_ALERT, obj.optBoolean("drift_alert", false));
                ed.putString(CACHE_SOURCE, obj.optString("source", ""));
                if (!obj.isNull("live_price")) {
                    ed.putString(CACHE_LIVE_PRICE, String.valueOf(obj.optDouble("live_price")));
                }
                JSONObject todayStats = obj.optJSONObject("today_stats");
                if (todayStats != null) {
                    ed.putString(CACHE_TODAY_STATS, todayStats.toString());
                }
                JSONObject latestEval = obj.optJSONObject("latest_eval");
                if (latestEval != null) {
                    ed.putString(CACHE_LATEST_EVAL, latestEval.toString());
                }
                JSONArray recent = obj.optJSONArray("recent_settlements");
                if (recent != null && recent.length() > 0) {
                    ed.putString(CACHE_RECENT_SETTLEMENTS, recent.toString());
                }
                JSONArray latches = obj.optJSONArray("active_latches");
                if (latches != null) {
                    ed.remove(CACHE_GOLD_SIGNAL);
                    ed.remove(CACHE_BASE_SIGNAL);
                    for (int i = 0; i < latches.length(); i++) {
                        JSONObject s = latches.optJSONObject(i);
                        if (s == null) continue;
                        String tier = s.optString("tier_label", "");
                        if ("GOLD_SUSTAINED".equals(tier)) {
                            ed.putString(CACHE_GOLD_SIGNAL, s.toString());
                        } else if ("BASELINE".equals(tier)) {
                            ed.putString(CACHE_BASE_SIGNAL, s.toString());
                        }
                    }
                }
                updateLastEventMs(sp, ed, tsMs);
                ed.apply();
                return false;
            }
        } catch (Exception ignored) {
            return false;
        }
        return false;
    }

    private static void updateLastEventMs(SharedPreferences sp, SharedPreferences.Editor ed, long tsMs) {
        long prev = sp.getLong(CACHE_LAST_EVENT_MS, 0L);
        if (tsMs > prev) {
            ed.putLong(CACHE_LAST_EVENT_MS, tsMs);
        }
    }

    private static void clearLatchIfMatches(
            SharedPreferences sp,
            SharedPreferences.Editor ed,
            String cacheKey,
            String parentEventId) {
        if (parentEventId == null || parentEventId.isEmpty()) return;
        String raw = sp.getString(cacheKey, "");
        if (raw.isEmpty()) return;
        try {
            JSONObject s = new JSONObject(raw);
            if (parentEventId.equals(s.optString("event_id", ""))) {
                ed.remove(cacheKey);
            }
        } catch (Exception ignored) {
        }
    }

    private static void prependRecentSettlement(
            SharedPreferences sp,
            SharedPreferences.Editor ed,
            JSONObject settlement) {
        String eventId = settlement.optString("parent_event_id", settlement.optString("event_id", ""));
        JSONArray updated = new JSONArray();
        JSONObject item = new JSONObject();
        try {
            item.put("event_id", eventId);
            item.put("settled_at_jst", settlement.optString("settled_at_jst", ""));
            item.put("tier_label", settlement.optString("tier_label", ""));
            item.put("direction", settlement.optString("direction", ""));
            item.put("horizon_label", settlement.optString("horizon_label", "1m"));
            item.put("anchor_price", settlement.optDouble("anchor_price", 0.0));
            item.put("exit_price", settlement.optDouble("exit_price", 0.0));
            item.put("won", settlement.optBoolean("won", false));
        } catch (Exception ignored) {
            return;
        }
        updated.put(item);
        try {
            JSONArray old = new JSONArray(sp.getString(CACHE_RECENT_SETTLEMENTS, "[]"));
            for (int i = 0; i < old.length() && updated.length() < 5; i++) {
                JSONObject o = old.optJSONObject(i);
                if (o == null) continue;
                if (!eventId.isEmpty() && eventId.equals(o.optString("event_id", ""))) {
                    continue;
                }
                updated.put(o);
            }
        } catch (Exception ignored) {
        }
        ed.putString(CACHE_RECENT_SETTLEMENTS, updated.toString());
    }

    public static JSONObject getActiveSignal(Context ctx, String cacheKey, long nowMs) {
        String raw = prefs(ctx).getString(cacheKey, "");
        if (raw.isEmpty()) return null;
        try {
            JSONObject s = new JSONObject(raw);
            long expMs = s.optLong("expires_at_ms", 0L);
            if (expMs <= 0L) {
                expMs = parseIsoUtcMs(s.optString("expires_at_utc", ""), 0L);
                s.put("expires_at_ms", expMs);
            }
            if (expMs > 0L && nowMs > expMs + 30_000L) {
                return null;
            }
            return s;
        } catch (Exception ignored) {
            return null;
        }
    }
}
