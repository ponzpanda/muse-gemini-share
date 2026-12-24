package app.muse.bandlimiter;

import java.util.ArrayList;
import java.util.Collections;
import java.util.List;

/**
 * Pure-Java privacy-preserving daily telemetry aggregator for BandLimiter.
 *
 * Stores ONLY numeric traffic/pacing counters grouped by date (YYYY-MM-DD) and
 * target app slot (brave / youtube / x / other). Never stores IPs, hostnames,
 * URLs, search queries, or user identifiers.
 */
public final class DailyStats {
    public static final int APP_BRAVE = 0;
    public static final int APP_YOUTUBE = 1;
    public static final int APP_X = 2;
    public static final int APP_OTHER = 3;
    public static final int APP_COUNT = 4;

    public static final String[] APP_KEYS = { "brave", "youtube", "x", "other" };
    public static final String[] APP_LABELS = { "Brave", "YouTube", "X", "その他" };

    public static final int MAX_HISTORY_DAYS = 7;

    private DailyStats() {}

    public static int appSlotForPackage(String pkg) {
        if (RatePolicy.PKG_BRAVE.equals(pkg)) return APP_BRAVE;
        if (RatePolicy.PKG_YOUTUBE.equals(pkg)) return APP_YOUTUBE;
        if (RatePolicy.PKG_X.equals(pkg)) return APP_X;
        return APP_OTHER;
    }

    public static final class AppCounters {
        public long bytesDown;
        public long bytesUp;
        public long flows;
        public long activeSeconds;
        public long burstConsumedBytes;
        public long burstDepletions;
        public long waitCapHits;
        public long droppedUdp;

        public void add(
                long dBytesDown,
                long dBytesUp,
                long dFlows,
                long dActiveSec,
                long dBurstConsumed,
                long dBurstDepletions,
                long dWaitCapHits,
                long dDroppedUdp) {
            if (dBytesDown > 0L) bytesDown += dBytesDown;
            if (dBytesUp > 0L) bytesUp += dBytesUp;
            if (dFlows > 0L) flows += dFlows;
            if (dActiveSec > 0L) activeSeconds += dActiveSec;
            if (dBurstConsumed > 0L) burstConsumedBytes += dBurstConsumed;
            if (dBurstDepletions > 0L) burstDepletions += dBurstDepletions;
            if (dWaitCapHits > 0L) waitCapHits += dWaitCapHits;
            if (dDroppedUdp > 0L) droppedUdp += dDroppedUdp;
        }

        public long totalBytes() {
            return bytesDown + bytesUp;
        }

        public double effectiveKbps() {
            return RatePolicy.effectiveKbps(totalBytes(), activeSeconds);
        }

        public boolean isEmpty() {
            return bytesDown == 0L && bytesUp == 0L && flows == 0L
                    && activeSeconds == 0L && burstConsumedBytes == 0L
                    && burstDepletions == 0L && waitCapHits == 0L && droppedUdp == 0L;
        }

        public AppCounters copy() {
            AppCounters c = new AppCounters();
            c.bytesDown = bytesDown;
            c.bytesUp = bytesUp;
            c.flows = flows;
            c.activeSeconds = activeSeconds;
            c.burstConsumedBytes = burstConsumedBytes;
            c.burstDepletions = burstDepletions;
            c.waitCapHits = waitCapHits;
            c.droppedUdp = droppedUdp;
            return c;
        }
    }

    public static final class DayRecord {
        public final String date;
        public final AppCounters[] apps = new AppCounters[APP_COUNT];
        public long totalActiveSeconds;
        public long uidHits;
        public long uidFallbacks;
        public long dnsBypass;

        public DayRecord(String date) {
            this.date = (date != null) ? date : "";
            for (int i = 0; i < APP_COUNT; i++) {
                apps[i] = new AppCounters();
            }
        }

        public AppCounters app(int slot) {
            if (slot < 0 || slot >= APP_COUNT) {
                return apps[APP_OTHER];
            }
            return apps[slot];
        }

        public long totalBytesDown() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].bytesDown;
            return sum;
        }

        public long totalBytesUp() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].bytesUp;
            return sum;
        }

        public long totalBytes() {
            return totalBytesDown() + totalBytesUp();
        }

        public long totalFlows() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].flows;
            return sum;
        }

        public long totalBurstConsumedBytes() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].burstConsumedBytes;
            return sum;
        }

        public long totalBurstDepletions() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].burstDepletions;
            return sum;
        }

        public long totalWaitCapHits() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].waitCapHits;
            return sum;
        }

        public long totalDroppedUdp() {
            long sum = 0L;
            for (int i = 0; i < APP_COUNT; i++) sum += apps[i].droppedUdp;
            return sum;
        }

        public double effectiveKbps() {
            long sec = totalActiveSeconds;
            if (sec <= 0L) {
                for (int i = 0; i < APP_COUNT; i++) {
                    if (apps[i].activeSeconds > sec) {
                        sec = apps[i].activeSeconds;
                    }
                }
            }
            return RatePolicy.effectiveKbps(totalBytes(), sec);
        }
    }

    public static final class History {
        private final List<DayRecord> days = new ArrayList<>();

        public List<DayRecord> getDays() {
            return Collections.unmodifiableList(days);
        }

        /**
         * Returns the DayRecord for {@code date}, creating and pruning to
         * {@link #MAX_HISTORY_DAYS} (most recent dates kept) if absent.
         */
        public DayRecord getOrCreate(String date) {
            if (date == null || date.isEmpty()) {
                return new DayRecord("");
            }
            for (DayRecord d : days) {
                if (date.equals(d.date)) {
                    return d;
                }
            }
            DayRecord rec = new DayRecord(date);
            days.add(rec);
            days.sort((a, b) -> b.date.compareTo(a.date)); // newest first
            while (days.size() > MAX_HISTORY_DAYS) {
                days.remove(days.size() - 1);
            }
            return rec;
        }

        public DayRecord find(String date) {
            if (date == null || date.isEmpty()) return null;
            for (DayRecord d : days) {
                if (date.equals(d.date)) {
                    return d;
                }
            }
            return null;
        }

        public String toJson() {
            StringBuilder sb = new StringBuilder(512);
            sb.append("{\"v\":1,\"days\":[");
            for (int i = 0; i < days.size(); i++) {
                if (i > 0) sb.append(',');
                DayRecord d = days.get(i);
                sb.append("{\"date\":\"");
                appendEscaped(sb, d.date);
                sb.append("\",\"active_s\":").append(Math.max(0L, d.totalActiveSeconds));
                sb.append(",\"uid_hits\":").append(Math.max(0L, d.uidHits));
                sb.append(",\"uid_fb\":").append(Math.max(0L, d.uidFallbacks));
                sb.append(",\"dns_bypass\":").append(Math.max(0L, d.dnsBypass));
                sb.append(",\"apps\":{");
                for (int a = 0; a < APP_COUNT; a++) {
                    if (a > 0) sb.append(',');
                    AppCounters c = d.apps[a];
                    sb.append('"').append(APP_KEYS[a]).append("\":{")
                            .append("\"dn\":").append(Math.max(0L, c.bytesDown))
                            .append(",\"up\":").append(Math.max(0L, c.bytesUp))
                            .append(",\"fl\":").append(Math.max(0L, c.flows))
                            .append(",\"as\":").append(Math.max(0L, c.activeSeconds))
                            .append(",\"bc\":").append(Math.max(0L, c.burstConsumedBytes))
                            .append(",\"bd\":").append(Math.max(0L, c.burstDepletions))
                            .append(",\"wc\":").append(Math.max(0L, c.waitCapHits))
                            .append(",\"dr\":").append(Math.max(0L, c.droppedUdp))
                            .append('}');
                }
                sb.append("}}");
            }
            sb.append("]}");
            return sb.toString();
        }

        public static History fromJson(String json) {
            History h = new History();
            if (json == null || json.isEmpty()) {
                return h;
            }
            try {
                JsonReader r = new JsonReader(json);
                r.skipWs();
                if (!r.consume('{')) return h;
                while (r.hasNext()) {
                    r.skipWs();
                    if (r.peek() == '}') {
                        r.pos++;
                        break;
                    }
                    String key = r.readString();
                    if (key == null) break;
                    r.skipWs();
                    if (!r.consume(':')) break;
                    if ("days".equals(key)) {
                        r.skipWs();
                        if (r.consume('[')) {
                            while (r.hasNext()) {
                                r.skipWs();
                                if (r.peek() == ']') {
                                    r.pos++;
                                    break;
                                }
                                DayRecord rec = readDayRecord(r);
                                if (rec != null && !rec.date.isEmpty()) {
                                    DayRecord dst = h.getOrCreate(rec.date);
                                    dst.totalActiveSeconds = rec.totalActiveSeconds;
                                    dst.uidHits = rec.uidHits;
                                    dst.uidFallbacks = rec.uidFallbacks;
                                    dst.dnsBypass = rec.dnsBypass;
                                    for (int i = 0; i < APP_COUNT; i++) {
                                        dst.apps[i] = rec.apps[i].copy();
                                    }
                                }
                                r.skipWs();
                                r.consume(',');
                            }
                        } else {
                            r.skipValue();
                        }
                    } else {
                        r.skipValue();
                    }
                    r.skipWs();
                    r.consume(',');
                }
            } catch (RuntimeException ignored) {
                // Corrupt preferences must never crash startup; return partial/empty history.
            }
            return h;
        }

        private static DayRecord readDayRecord(JsonReader r) {
            r.skipWs();
            if (!r.consume('{')) {
                r.skipValue();
                return null;
            }
            String date = "";
            long activeS = 0L;
            long uidHits = 0L;
            long uidFb = 0L;
            long dnsBypass = 0L;
            AppCounters[] apps = new AppCounters[APP_COUNT];
            for (int i = 0; i < APP_COUNT; i++) apps[i] = new AppCounters();

            while (r.hasNext()) {
                r.skipWs();
                if (r.peek() == '}') {
                    r.pos++;
                    break;
                }
                String k = r.readString();
                if (k == null) break;
                r.skipWs();
                if (!r.consume(':')) break;
                switch (k) {
                    case "date":
                        String s = r.readString();
                        if (s != null) date = s;
                        break;
                    case "active_s":
                        activeS = Math.max(0L, r.readLong());
                        break;
                    case "uid_hits":
                        uidHits = Math.max(0L, r.readLong());
                        break;
                    case "uid_fb":
                        uidFb = Math.max(0L, r.readLong());
                        break;
                    case "dns_bypass":
                        dnsBypass = Math.max(0L, r.readLong());
                        break;
                    case "apps":
                        readAppsMap(r, apps);
                        break;
                    default:
                        r.skipValue();
                        break;
                }
                r.skipWs();
                r.consume(',');
            }
            DayRecord rec = new DayRecord(date);
            rec.totalActiveSeconds = activeS;
            rec.uidHits = uidHits;
            rec.uidFallbacks = uidFb;
            rec.dnsBypass = dnsBypass;
            for (int i = 0; i < APP_COUNT; i++) {
                rec.apps[i] = apps[i];
            }
            return rec;
        }

        private static void readAppsMap(JsonReader r, AppCounters[] apps) {
            r.skipWs();
            if (!r.consume('{')) {
                r.skipValue();
                return;
            }
            while (r.hasNext()) {
                r.skipWs();
                if (r.peek() == '}') {
                    r.pos++;
                    break;
                }
                String appKey = r.readString();
                if (appKey == null) break;
                r.skipWs();
                if (!r.consume(':')) break;
                int slot = -1;
                for (int i = 0; i < APP_COUNT; i++) {
                    if (APP_KEYS[i].equals(appKey)) {
                        slot = i;
                        break;
                    }
                }
                if (slot >= 0) {
                    readAppCounters(r, apps[slot]);
                } else {
                    r.skipValue();
                }
                r.skipWs();
                r.consume(',');
            }
        }

        private static void readAppCounters(JsonReader r, AppCounters out) {
            r.skipWs();
            if (!r.consume('{')) {
                r.skipValue();
                return;
            }
            while (r.hasNext()) {
                r.skipWs();
                if (r.peek() == '}') {
                    r.pos++;
                    break;
                }
                String k = r.readString();
                if (k == null) break;
                r.skipWs();
                if (!r.consume(':')) break;
                long v = Math.max(0L, r.readLong());
                switch (k) {
                    case "dn": out.bytesDown = v; break;
                    case "up": out.bytesUp = v; break;
                    case "fl": out.flows = v; break;
                    case "as": out.activeSeconds = v; break;
                    case "bc": out.burstConsumedBytes = v; break;
                    case "bd": out.burstDepletions = v; break;
                    case "wc": out.waitCapHits = v; break;
                    case "dr": out.droppedUdp = v; break;
                    default: break;
                }
                r.skipWs();
                r.consume(',');
            }
        }
    }

    private static void appendEscaped(StringBuilder sb, String s) {
        if (s == null) return;
        for (int i = 0; i < s.length(); i++) {
            char ch = s.charAt(i);
            if (ch == '"' || ch == '\\') {
                sb.append('\\').append(ch);
            } else if (ch >= 0x20) {
                sb.append(ch);
            }
        }
    }

    /** Minimal zero-dependency JSON reader for DailyStats persistence. */
    private static final class JsonReader {
        final String s;
        int pos;

        JsonReader(String s) {
            this.s = s;
        }

        boolean hasNext() {
            return pos < s.length();
        }

        char peek() {
            return hasNext() ? s.charAt(pos) : '\0';
        }

        void skipWs() {
            while (pos < s.length()) {
                char c = s.charAt(pos);
                if (c == ' ' || c == '\t' || c == '\n' || c == '\r') {
                    pos++;
                } else {
                    break;
                }
            }
        }

        boolean consume(char expected) {
            if (pos < s.length() && s.charAt(pos) == expected) {
                pos++;
                return true;
            }
            return false;
        }

        String readString() {
            skipWs();
            if (!consume('"')) return null;
            StringBuilder sb = new StringBuilder();
            while (pos < s.length()) {
                char c = s.charAt(pos++);
                if (c == '"') {
                    return sb.toString();
                }
                if (c == '\\' && pos < s.length()) {
                    sb.append(s.charAt(pos++));
                } else {
                    sb.append(c);
                }
            }
            return null;
        }

        long readLong() {
            skipWs();
            int start = pos;
            if (pos < s.length() && s.charAt(pos) == '-') pos++;
            while (pos < s.length()) {
                char c = s.charAt(pos);
                if (c >= '0' && c <= '9') {
                    pos++;
                } else {
                    break;
                }
            }
            if (pos == start) return 0L;
            try {
                return Long.parseLong(s.substring(start, pos));
            } catch (NumberFormatException e) {
                return 0L;
            }
        }

        void skipValue() {
            skipWs();
            if (!hasNext()) return;
            char c = peek();
            if (c == '"') {
                readString();
            } else if (c == '{') {
                pos++;
                int depth = 1;
                while (hasNext() && depth > 0) {
                    char ch = s.charAt(pos++);
                    if (ch == '"') {
                        pos--;
                        readString();
                    } else if (ch == '{') {
                        depth++;
                    } else if (ch == '}') {
                        depth--;
                    }
                }
            } else if (c == '[') {
                pos++;
                int depth = 1;
                while (hasNext() && depth > 0) {
                    char ch = s.charAt(pos++);
                    if (ch == '"') {
                        pos--;
                        readString();
                    } else if (ch == '[') {
                        depth++;
                    } else if (ch == ']') {
                        depth--;
                    }
                }
            } else {
                while (hasNext()) {
                    char ch = s.charAt(pos);
                    if (ch == ',' || ch == '}' || ch == ']' || ch == ' ' || ch == '\n' || ch == '\r' || ch == '\t') {
                        break;
                    }
                    pos++;
                }
            }
        }
    }
}
