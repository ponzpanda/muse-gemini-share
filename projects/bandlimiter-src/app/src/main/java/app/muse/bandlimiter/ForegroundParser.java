package app.muse.bandlimiter;

import java.util.List;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

/**
 * Pure Java parser for foreground package detection from dumpsys output and UsageStats events.
 */
public final class ForegroundParser {
    public static final int EVENT_ACTIVITY_RESUMED = 1;

    private static final Pattern TOP_RESUMED_PATTERN =
            Pattern.compile("topResumedActivity=ActivityRecord\\{\\S+ u\\d+ ([a-zA-Z0-9_.]+)/");

    private static final Pattern RESUMED_PATTERN =
            Pattern.compile("mResumedActivity:\\s*ActivityRecord\\{\\S+ u\\d+ ([a-zA-Z0-9_.]+)/");

    private ForegroundParser() {}

    public static final class UsageEventSample {
        public static final int EVENT_ACTIVITY_RESUMED = ForegroundParser.EVENT_ACTIVITY_RESUMED;

        public final String packageName;
        public final int eventType;
        public final long timeStamp;

        public UsageEventSample(String packageName, int eventType, long timeStamp) {
            this.packageName = packageName;
            this.eventType = eventType;
            this.timeStamp = timeStamp;
        }
    }

    /**
     * Extracts the foreground package name from a single dumpsys activity activities line,
     * supporting both topResumedActivity and mResumedActivity across multi-user IDs (u0, u10, ...).
     */
    public static String parseDumpsysLine(String line) {
        if (line == null || line.isEmpty()) {
            return null;
        }
        String top = matchPattern(TOP_RESUMED_PATTERN, line);
        if (top != null) {
            return top;
        }
        return matchPattern(RESUMED_PATTERN, line);
    }

    /**
     * Scans dumpsys activity activities output line-by-line, prioritizing topResumedActivity
     * over mResumedActivity if both appear.
     */
    public static String parseDumpsysOutput(String output) {
        if (output == null || output.isEmpty()) {
            return null;
        }
        String fallback = null;
        int len = output.length();
        int start = 0;
        while (start < len) {
            int nl = output.indexOf('\n', start);
            int end = (nl < 0) ? len : nl;
            int lineEnd = (end > start && output.charAt(end - 1) == '\r') ? end - 1 : end;
            if (lineEnd > start) {
                String line = output.substring(start, lineEnd);
                String top = matchPattern(TOP_RESUMED_PATTERN, line);
                if (top != null) {
                    return top;
                }
                if (fallback == null) {
                    fallback = matchPattern(RESUMED_PATTERN, line);
                }
            }
            if (nl < 0) {
                break;
            }
            start = nl + 1;
        }
        return fallback;
    }

    /**
     * Resolves the package name of the most recent ACTIVITY_RESUMED event, or null if none.
     */
    public static String resolveLatestResumed(List<UsageEventSample> events) {
        if (events == null || events.isEmpty()) {
            return null;
        }
        boolean found = false;
        long latestTs = Long.MIN_VALUE;
        String latestPkg = null;
        for (UsageEventSample event : events) {
            if (event == null || event.eventType != EVENT_ACTIVITY_RESUMED) {
                continue;
            }
            if (event.packageName == null || event.packageName.isEmpty()) {
                continue;
            }
            if (!found || event.timeStamp >= latestTs) {
                found = true;
                latestTs = event.timeStamp;
                latestPkg = event.packageName;
            }
        }
        return latestPkg;
    }

    private static String matchPattern(Pattern pattern, String line) {
        Matcher m = pattern.matcher(line);
        if (m.find()) {
            return m.group(1);
        }
        return null;
    }
}
