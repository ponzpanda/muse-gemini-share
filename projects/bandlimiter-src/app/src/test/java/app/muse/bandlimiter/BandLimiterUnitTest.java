package app.muse.bandlimiter;

import java.io.EOFException;
import java.io.IOException;
import java.io.InputStream;
import java.io.OutputStream;
import java.net.DatagramPacket;
import java.net.DatagramSocket;
import java.net.InetAddress;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.net.Socket;
import java.net.SocketTimeoutException;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.Arrays;
import java.util.Collections;
import java.util.HashMap;
import java.util.List;
import java.util.Map;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;
import java.util.concurrent.atomic.AtomicLong;
import java.util.concurrent.atomic.AtomicReference;

/**
 * Pure-Java unit and loopback integration test runner for BandLimiter v0.7.
 * Zero external test dependencies (same main() pattern as PuddingEqUnitTest).
 */
public final class BandLimiterUnitTest {
    private static int passed = 0;
    private static int failed = 0;

    private static void check(boolean cond, String msg) {
        if (cond) {
            passed++;
        } else {
            failed++;
            System.err.println("FAIL: " + msg);
        }
    }

    private static void checkEq(long actual, long expected, String msg) {
        if (actual == expected) {
            passed++;
        } else {
            failed++;
            System.err.printf("FAIL: %s (expected=%d, actual=%d)%n", msg, expected, actual);
        }
    }

    private static void checkEq(Object actual, Object expected, String msg) {
        boolean ok = (actual == null && expected == null) || (actual != null && actual.equals(expected));
        if (ok) {
            passed++;
        } else {
            failed++;
            System.err.printf("FAIL: %s (expected=%s, actual=%s)%n", msg, expected, actual);
        }
    }

    private static void checkRange(double actual, double min, double max, String msg) {
        boolean ok = Double.isFinite(actual) && actual >= min && actual <= max;
        if (ok) {
            passed++;
        } else {
            failed++;
            System.err.printf("FAIL: %s (actual=%.2f, expected=[%.2f..%.2f])%n", msg, actual, min, max);
        }
    }

    // -------------------------------------------------------------------------
    // 1. RatePolicy tests
    // -------------------------------------------------------------------------

    private static void testRatePolicy() throws Exception {
        checkEq(RatePolicy.PKG_BRAVE, "com.brave.browser", "PKG_BRAVE");
        checkEq(RatePolicy.PKG_YOUTUBE, "com.google.android.youtube", "PKG_YOUTUBE");
        checkEq(RatePolicy.PKG_X, "com.twitter.android", "PKG_X");
        checkEq(RatePolicy.DEFAULT_BRAVE_KBPS, 500, "DEFAULT_BRAVE_KBPS");
        checkEq(RatePolicy.DEFAULT_YOUTUBE_KBPS, 500, "DEFAULT_YOUTUBE_KBPS");
        checkEq(RatePolicy.DEFAULT_X_KBPS, 1000, "DEFAULT_X_KBPS");
        checkEq(RatePolicy.FALLBACK_DNS_IPV4, "8.8.8.8", "FALLBACK_DNS_IPV4");
        checkEq(RatePolicy.POLL_USAGE_ACTIVE_MS, 3000L, "POLL_USAGE_ACTIVE_MS");
        checkEq(RatePolicy.POLL_DUMPSYS_ACTIVE_MS, 5000L, "POLL_DUMPSYS_ACTIVE_MS");
        checkEq(RatePolicy.POLL_FAILURE_BACKOFF_MAX_MS, 30000L, "POLL_FAILURE_BACKOFF_MAX_MS");

        check(Arrays.equals(RatePolicy.VIDEO_PRESETS_KBPS, new int[]{300, 500, 800}), "VIDEO_PRESETS_KBPS");
        check(Arrays.equals(RatePolicy.X_PRESETS_KBPS, new int[]{600, 1000, 1500}), "X_PRESETS_KBPS");
        checkEq(RatePolicy.TARGET_PACKAGES.length, 3, "TARGET_PACKAGES length");

        check(RatePolicy.isTargetPackage(RatePolicy.PKG_BRAVE), "Brave is target");
        check(RatePolicy.isTargetPackage(RatePolicy.PKG_YOUTUBE), "YouTube is target");
        check(RatePolicy.isTargetPackage(RatePolicy.PKG_X), "X is target");
        check(!RatePolicy.isTargetPackage("com.spotify.music"), "Spotify excluded");
        check(!RatePolicy.isTargetPackage("app.muse.puddingeq"), "Pudding EQ excluded");
        check(!RatePolicy.isTargetPackage("app.muse.bandlimiter"), "Self app excluded");
        check(!RatePolicy.isTargetPackage(""), "Empty pkg excluded");
        check(!RatePolicy.isTargetPackage(null), "Null pkg excluded");

        checkEq(RatePolicy.displayName(RatePolicy.PKG_BRAVE), "Brave", "displayName Brave");
        checkEq(RatePolicy.displayName(RatePolicy.PKG_YOUTUBE), "YouTube", "displayName YouTube");
        checkEq(RatePolicy.displayName(RatePolicy.PKG_X), "X", "displayName X");
        checkEq(RatePolicy.displayName("com.android.launcher"), "最小レート", "displayName non-target");
        checkEq(RatePolicy.displayName(null), "最小レート", "displayName null");

        checkEq(RatePolicy.clampKbps(500, 500), 500, "clampKbps normal");
        checkEq(RatePolicy.clampKbps(50, 500), 50, "clampKbps min boundary");
        checkEq(RatePolicy.clampKbps(100000, 500), 100000, "clampKbps max boundary");
        checkEq(RatePolicy.clampKbps(10, 500), 50, "clampKbps low clamp");
        checkEq(RatePolicy.clampKbps(250000, 500), 100000, "clampKbps high clamp");
        checkEq(RatePolicy.clampKbps(0, 500), 500, "clampKbps zero fallback");
        checkEq(RatePolicy.clampKbps(-100, 800), 800, "clampKbps negative fallback");

        checkEq(RatePolicy.minTargetKbps(500, 500, 1000), 500, "minTargetKbps default");
        checkEq(RatePolicy.minTargetKbps(800, 300, 1000), 300, "minTargetKbps youtube min");
        checkEq(RatePolicy.minTargetKbps(800, 500, 600), 500, "minTargetKbps youtube mid");
        checkEq(RatePolicy.minTargetKbps(800, 800, 600), 600, "minTargetKbps x min");

        // resolveKbps: foreground, non-target, screen-off fallback
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_BRAVE, true, 500, 500, 1000), 500, "resolve Brave ON");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_YOUTUBE, true, 500, 500, 1000), 500, "resolve YouTube ON");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, true, 500, 500, 1000), 1000, "resolve X ON");
        checkEq(RatePolicy.resolveKbps("com.android.systemui", true, 500, 500, 1000), 500, "resolve non-target ON -> min");
        checkEq(RatePolicy.resolveKbps(null, true, 500, 500, 1000), 500, "resolve null ON -> min");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, false, 500, 500, 1000), 500,
                "resolve screen OFF after X -> min (500kbps, fixes v0.6 sticky X bug)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_BRAVE, false, 800, 300, 1000), 300,
                "resolve screen OFF custom -> min (300kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_YOUTUBE, true, 800, 300, 1000), 300, "resolve custom YouTube ON");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_BRAVE, true, 800, 300, 1000), 800, "resolve custom Brave ON");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, true, 800, 300, 1000), 1000, "resolve custom X ON");
        checkEq(RatePolicy.resolveKbps("com.other.app", true, 800, 300, 1000), 300, "resolve custom non-target -> 300");

        // kbpsToBytesPerSec
        checkEq(RatePolicy.kbpsToBytesPerSec(500), 62500L, "500kbps -> 62500 B/s");
        checkEq(RatePolicy.kbpsToBytesPerSec(300), 37500L, "300kbps -> 37500 B/s");
        checkEq(RatePolicy.kbpsToBytesPerSec(1000), 125000L, "1000kbps -> 125000 B/s");
        checkEq(RatePolicy.kbpsToBytesPerSec(1), 1000L, "1kbps floor -> 1000 B/s");

        // selectIpv4Dns
        checkEq(RatePolicy.selectIpv4Dns(null), null, "selectIpv4Dns null");
        checkEq(RatePolicy.selectIpv4Dns(Collections.<InetAddress>emptyList()), null, "selectIpv4Dns empty");
        InetAddress v6Google = InetAddress.getByName("2001:4860:4860::8888");
        InetAddress v6Link = InetAddress.getByName("fe80::1");
        InetAddress v4Loop = InetAddress.getByName("127.0.0.1");
        InetAddress v4Any = InetAddress.getByName("0.0.0.0");
        InetAddress v4Good1 = InetAddress.getByName("8.8.4.4");
        InetAddress v4Good2 = InetAddress.getByName("1.1.1.1");
        checkEq(RatePolicy.selectIpv4Dns(Arrays.asList(v6Google, v6Link)), null, "selectIpv4Dns IPv6 only -> null");
        checkEq(RatePolicy.selectIpv4Dns(Arrays.asList(v6Google, v4Good1, v4Good2)), "8.8.4.4",
                "selectIpv4Dns skips IPv6 and picks first IPv4");
        checkEq(RatePolicy.selectIpv4Dns(Arrays.asList(v4Loop, v4Any, v6Google, v4Good2)), "1.1.1.1",
                "selectIpv4Dns excludes loopback and 0.0.0.0");
        checkEq(RatePolicy.selectIpv4Dns(Arrays.asList(v4Loop, v4Any)), null,
                "selectIpv4Dns only loopback/any -> null");

        // nextPollDelayMs
        checkEq(RatePolicy.nextPollDelayMs(false, true, 0), -1L, "poll screen OFF usage -> -1");
        checkEq(RatePolicy.nextPollDelayMs(false, false, 3), -1L, "poll screen OFF dumpsys -> -1");
        checkEq(RatePolicy.nextPollDelayMs(true, true, 0), 3000L, "poll screen ON usage healthy -> 3000ms");
        checkEq(RatePolicy.nextPollDelayMs(true, false, 0), 5000L, "poll screen ON dumpsys healthy -> 5000ms");
        long b1 = RatePolicy.nextPollDelayMs(true, false, 1);
        long b2 = RatePolicy.nextPollDelayMs(true, false, 2);
        long b10 = RatePolicy.nextPollDelayMs(true, false, 10);
        check(b1 > 5000L && b1 <= 30000L, "backoff fail=1 increases: " + b1);
        check(b2 >= b1 && b2 <= 30000L, "backoff fail=2 non-decreasing: " + b2);
        checkEq(b10, 30000L, "backoff caps at 30000ms");
        // underlyingScore: validated Wi-Fi > validated mobile > unvalidated Wi-Fi > unvalidated mobile
        check(RatePolicy.underlyingScore(true, true) > RatePolicy.underlyingScore(true, false),
                "underlyingScore validated wifi > validated mobile");
        check(RatePolicy.underlyingScore(true, false) > RatePolicy.underlyingScore(false, true),
                "underlyingScore validated mobile > unvalidated wifi");
        check(RatePolicy.underlyingScore(false, true) > RatePolicy.underlyingScore(false, false),
                "underlyingScore unvalidated wifi > unvalidated mobile");

        long ub1 = RatePolicy.nextPollDelayMs(true, true, 1);
        long ub10 = RatePolicy.nextPollDelayMs(true, true, 10);
        check(ub1 > 3000L && ub1 <= 30000L, "usage backoff fail=1 increases: " + ub1);
        checkEq(ub10, 30000L, "usage backoff caps at 30000ms");

        // BLR-06: Keyguard locked suppresses foreground polling & forces min rate
        check(!RatePolicy.canPollForeground(false, false), "canPollForeground screen OFF unlocked -> false");
        check(!RatePolicy.canPollForeground(false, true), "canPollForeground screen OFF locked -> false");
        check(!RatePolicy.canPollForeground(true, true), "canPollForeground screen ON locked -> false");
        check(RatePolicy.canPollForeground(true, false), "canPollForeground screen ON unlocked -> true");

        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, true, true, 500, 500, 1000), 500,
                "BLR-06: screen ON + keyguard locked after X -> min (500kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_BRAVE, true, true, 800, 300, 1000), 300,
                "BLR-06: screen ON + keyguard locked custom -> min (300kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, false, false, 500, 500, 1000), 500,
                "BLR-06: screen OFF + keyguard unlocked -> min (500kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, false, true, 500, 500, 1000), 500,
                "BLR-06: screen OFF + keyguard locked -> min (500kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_X, true, false, 500, 500, 1000), 1000,
                "BLR-06: screen ON + unlocked resumes X rate (1000kbps)");
        checkEq(RatePolicy.resolveKbps(RatePolicy.PKG_BRAVE, true, false, 800, 300, 1000), 800,
                "BLR-06: screen ON + unlocked resumes Brave rate (800kbps)");
        checkEq(RatePolicy.resolveKbps("com.other.app", true, false, 800, 300, 1000), 300,
                "BLR-06: screen ON + unlocked non-target -> min (300kbps)");

        checkEq(RatePolicy.nextPollDelayMs(true, true, true, 0), -1L,
                "BLR-06: poll screen ON + keyguard locked usage -> -1");
        checkEq(RatePolicy.nextPollDelayMs(true, true, false, 0), -1L,
                "BLR-06: poll screen ON + keyguard locked dumpsys -> -1");
        checkEq(RatePolicy.nextPollDelayMs(false, false, true, 0), -1L,
                "BLR-06: poll screen OFF + unlocked usage -> -1");
        checkEq(RatePolicy.nextPollDelayMs(false, true, true, 0), -1L,
                "BLR-06: poll screen OFF + locked usage -> -1");
        checkEq(RatePolicy.nextPollDelayMs(true, false, true, 0), 3000L,
                "BLR-06: poll screen ON + unlocked usage -> 3000ms");
        checkEq(RatePolicy.nextPollDelayMs(true, false, false, 0), 5000L,
                "BLR-06: poll screen ON + unlocked dumpsys -> 5000ms");
        checkEq(RatePolicy.nextPollDelayMs(true, false, true, 10), 30000L,
                "BLR-06: poll screen ON + unlocked usage backoff cap -> 30000ms");

        // BLR-12: Unified service run policy (MODE_OFF never runs monitoring service)
        checkEq(RatePolicy.MODE_AUTO, 0, "MODE_AUTO == 0");
        checkEq(RatePolicy.MODE_ALWAYS, 1, "MODE_ALWAYS == 1");
        checkEq(RatePolicy.MODE_OFF, 2, "MODE_OFF == 2");
        check(!RatePolicy.shouldRunService(false, RatePolicy.MODE_AUTO), "shouldRunService disabled AUTO -> false");
        check(!RatePolicy.shouldRunService(false, RatePolicy.MODE_ALWAYS), "shouldRunService disabled ALWAYS -> false");
        check(!RatePolicy.shouldRunService(false, RatePolicy.MODE_OFF), "shouldRunService disabled OFF -> false");
        check(RatePolicy.shouldRunService(true, RatePolicy.MODE_AUTO), "shouldRunService enabled AUTO -> true");
        check(RatePolicy.shouldRunService(true, RatePolicy.MODE_ALWAYS), "shouldRunService enabled ALWAYS -> true");
        check(!RatePolicy.shouldRunService(true, RatePolicy.MODE_OFF),
                "BLR-12: shouldRunService enabled MODE_OFF -> false");
    }

    // -------------------------------------------------------------------------
    // 2. ForegroundParser tests
    // -------------------------------------------------------------------------

    private static void testForegroundParser() {
        checkEq(ForegroundParser.EVENT_ACTIVITY_RESUMED, 1, "EVENT_ACTIVITY_RESUMED == 1");
        checkEq(ForegroundParser.UsageEventSample.EVENT_ACTIVITY_RESUMED, 1,
                "UsageEventSample.EVENT_ACTIVITY_RESUMED == 1");

        checkEq(ForegroundParser.parseDumpsysLine(
                "  topResumedActivity=ActivityRecord{a1b2c3d u0 com.google.android.youtube/com.google.android.apps.youtube.app.watchwhile.MainActivity t123}"),
                "com.google.android.youtube", "parse topResumedActivity YouTube u0");
        checkEq(ForegroundParser.parseDumpsysLine(
                "  topResumedActivity=ActivityRecord{99ff00 u10 com.google.android.youtube/.HomeActivity t456}"),
                "com.google.android.youtube", "parse topResumedActivity multi-user u10");
        checkEq(ForegroundParser.parseDumpsysLine(
                "  mResumedActivity: ActivityRecord{445566 u0 com.brave.browser/com.google.android.apps.chrome.Main t77}"),
                "com.brave.browser", "parse mResumedActivity Brave u0");
        checkEq(ForegroundParser.parseDumpsysLine(
                "  mResumedActivity: ActivityRecord{778899 u12 com.twitter.android/.StartActivity t88}"),
                "com.twitter.android", "parse mResumedActivity X u12");
        checkEq(ForegroundParser.parseDumpsysLine("  mFocusedApp=null"), null, "garbage line -> null");
        checkEq(ForegroundParser.parseDumpsysLine(""), null, "empty line -> null");
        checkEq(ForegroundParser.parseDumpsysLine(null), null, "null line -> null");

        String dump = ""
                + "ACTIVITY MANAGER ACTIVITIES (dumpsys activity activities)\n"
                + "Display #0 (activities from top to bottom):\n"
                + "  * Task{12345 #42 type=standard}\n"
                + "    topResumedActivity=ActivityRecord{abc123 u0 com.google.android.youtube/.WatchActivity t42}\n"
                + "    mLastPausedActivity=ActivityRecord{def456 u0 com.twitter.android/.MainActivity t41}\n";
        checkEq(ForegroundParser.parseDumpsysOutput(dump), "com.google.android.youtube",
                "parseDumpsysOutput extracts YouTube");
        checkEq(ForegroundParser.parseDumpsysOutput("noise line 1\nnoise line 2\n"), null,
                "parseDumpsysOutput noise only -> null");
        checkEq(ForegroundParser.parseDumpsysOutput(""), null, "parseDumpsysOutput empty -> null");
        checkEq(ForegroundParser.parseDumpsysOutput(null), null, "parseDumpsysOutput null -> null");

        List<ForegroundParser.UsageEventSample> events = Arrays.asList(
                new ForegroundParser.UsageEventSample("com.brave.browser", 1, 1000L),
                new ForegroundParser.UsageEventSample("com.google.android.youtube", 1, 3000L),
                new ForegroundParser.UsageEventSample("com.twitter.android", 1, 2000L),
                new ForegroundParser.UsageEventSample("com.google.android.youtube", 2, 4000L), // PAUSED ignored
                new ForegroundParser.UsageEventSample("com.android.systemui", 23, 5000L)       // STOPPED ignored
        );
        checkEq(ForegroundParser.resolveLatestResumed(events), "com.google.android.youtube",
                "resolveLatestResumed picks latest RESUMED ignoring PAUSED/STOPPED");

        List<ForegroundParser.UsageEventSample> nonResumedOnly = Arrays.asList(
                new ForegroundParser.UsageEventSample("com.brave.browser", 2, 1000L),
                new ForegroundParser.UsageEventSample("com.twitter.android", 23, 2000L)
        );
        checkEq(ForegroundParser.resolveLatestResumed(nonResumedOnly), null,
                "resolveLatestResumed non-resumed only -> null");
        checkEq(ForegroundParser.resolveLatestResumed(Collections.<ForegroundParser.UsageEventSample>emptyList()),
                null, "resolveLatestResumed empty -> null");
        checkEq(ForegroundParser.resolveLatestResumed(null), null, "resolveLatestResumed null -> null");
    }

    // -------------------------------------------------------------------------
    // 3. TokenBucket tests (FakeClock + real-time + concurrency)
    // -------------------------------------------------------------------------

    private static final class FakeClock implements TokenBucket.Clock {
        long nowNs = 1_000_000_000L;
        long totalSleptNs = 0L;
        int sleepCalls = 0;

        @Override
        public synchronized long nanoTime() {
            return nowNs;
        }

        @Override
        public void sleepNanos(long nanos) throws InterruptedException {
            if (Thread.interrupted()) {
                throw new InterruptedException("FakeClock interrupted");
            }
            if (nanos > 0) {
                synchronized (this) {
                    nowNs += nanos;
                    totalSleptNs += nanos;
                    sleepCalls++;
                }
            }
        }

        synchronized void advanceNs(long nanos) {
            nowNs += nanos;
        }
    }

    private static void testTokenBucketFakeClock() throws Exception {
        // Burst capacity formula: max(bps * 0.5, 16384)
        FakeClock clock = new FakeClock();
        TokenBucket b500 = new TokenBucket(62500L, clock);
        checkEq(b500.getRateBps(), 62500L, "500kbps getRateBps");
        checkEq(b500.getBurstBytes(), 31250L, "500kbps burst = 31250B (0.5s)");

        TokenBucket b300 = new TokenBucket(37500L, clock);
        checkEq(b300.getBurstBytes(), 18750L, "300kbps burst = 18750B (0.5s)");

        TokenBucket b100 = new TokenBucket(12500L, clock);
        checkEq(b100.getBurstBytes(), 16384L, "100kbps burst floored at 16384B");

        TokenBucket b1000 = new TokenBucket(125000L, clock);
        checkEq(b1000.getBurstBytes(), 62500L, "1000kbps burst = 62500B (0.5s)");

        // Rate accuracy across 300 / 500 / 1000 kbps with FakeClock
        long[] rates = {37500L, 62500L, 125000L};
        for (long bps : rates) {
            FakeClock fc = new FakeClock();
            TokenBucket tb = new TokenBucket(bps, fc);
            // Burn initial burst
            long burst = tb.getBurstBytes();
            int burn = (int) burst;
            tb.acquire(burn);
            long t0 = fc.nanoTime();
            long targetBytes = bps * 4L; // 4 seconds of data
            long sent = 0;
            while (sent < targetBytes) {
                int chunk = (int) Math.min(4096L, targetBytes - sent);
                tb.acquire(chunk);
                sent += chunk;
            }
            double elapsedSec = (fc.nanoTime() - t0) / 1e9;
            double actualBps = sent / elapsedSec;
            checkRange(actualBps, bps * 0.90, bps * 1.10,
                    "FakeClock rate accuracy at " + bps + " B/s");
        }

        // Dynamic setRateBps preserves smoothness (no huge debt / token wipe)
        FakeClock dynClock = new FakeClock();
        TokenBucket dyn = new TokenBucket(125000L, dynClock); // 1000kbps
        dyn.acquire(62500); // consume burst
        dyn.acquire(12500); // 100ms worth
        long beforeSwitchNs = dynClock.nanoTime();
        dyn.setRateBps(62500L); // drop to 500kbps
        checkEq(dyn.getRateBps(), 62500L, "setRateBps updated to 62500");
        checkEq(dyn.getBurstBytes(), 31250L, "setRateBps updated burst to 31250");
        long tStart = dynClock.nanoTime();
        long dynBytes = 0;
        for (int i = 0; i < 30; i++) {
            dyn.acquire(4096);
            dynBytes += 4096;
        }
        double dynElapsed = (dynClock.nanoTime() - tStart) / 1e9;
        double dynActual = dynBytes / dynElapsed;
        check(tStart == beforeSwitchNs, "setRateBps does not advance clock");
        checkRange(dynActual, 62500.0 * 0.90, 62500.0 * 1.10, "post-setRateBps accuracy at 500kbps");

        // Unlimited rate (0) -> zero sleep
        dyn.setRateBps(0L);
        int sleepsBefore = dynClock.sleepCalls;
        dyn.acquire(65536);
        checkEq(dynClock.sleepCalls, sleepsBefore, "unlimited rate does not sleep");

        // tryAcquireWithMaxWait: drops without advancing reservation when wait > maxWaitNs
        FakeClock dropClock = new FakeClock();
        TokenBucket dropTb = new TokenBucket(10000L, dropClock); // 10KB/s, burst 16384B
        // Burn burst (16384B) -> next packet starts pacing
        check(dropTb.tryAcquireWithMaxWait(16384, 400_000_000L), "burn burst succeeds");
        // Acquire 3000B -> 300ms wait <= 400ms -> succeeds
        check(dropTb.tryAcquireWithMaxWait(3000, 400_000_000L), "300ms wait <= 400ms succeeds");
        // Now try 6000B -> 600ms wait > 400ms -> must return false and NOT sleep or pollute TAT!
        long timeBeforeDrop = dropClock.nanoTime();
        int sleepsBeforeDrop = dropClock.sleepCalls;
        boolean accepted = dropTb.tryAcquireWithMaxWait(6000, 400_000_000L);
        check(!accepted, "600ms wait > 400ms returns false");
        checkEq(dropClock.nanoTime(), timeBeforeDrop, "rejected tryAcquire does not sleep");
        checkEq(dropClock.sleepCalls, sleepsBeforeDrop, "rejected tryAcquire sleepCalls unchanged");
        // Verify reservation was NOT polluted by sending 2000B (200ms <= 400ms): must succeed!
        check(dropTb.tryAcquireWithMaxWait(2000, 400_000_000L),
                "subsequent 200ms tryAcquire succeeds (reservation unpolluted)");

        // reset() restores burst
        dropTb.reset();
        int sleepsAfterReset = dropClock.sleepCalls;
        dropTb.acquire(16384);
        checkEq(dropClock.sleepCalls, sleepsAfterReset, "reset restores full burst");
    }

    private static void testTokenBucketRealTimeAndConcurrency() throws Exception {
        // Real-time accuracy at 500kbps (62500 B/s)
        TokenBucket rt = new TokenBucket(62500L);
        rt.acquire((int) rt.getBurstBytes()); // drain burst
        long t0 = System.nanoTime();
        long total = 0;
        for (int i = 0; i < 12; i++) {
            rt.acquire(4096); // 49,152 bytes -> ~786ms expected
            total += 4096;
        }
        double sec = (System.nanoTime() - t0) / 1e9;
        double bps = total / sec;
        checkRange(bps, 62500.0 * 0.90, 62500.0 * 1.10,
                "real-time 500kbps accuracy (elapsed=" + String.format("%.3fs", sec) + ")");

        // close() wakes blocked waiter in < 100ms with InterruptedException
        final TokenBucket slow = new TokenBucket(1000L); // 8kbps
        slow.acquire((int) slow.getBurstBytes()); // drain burst
        final CountDownLatch started = new CountDownLatch(1);
        final CountDownLatch woke = new CountDownLatch(1);
        final AtomicReference<Throwable> caught = new AtomicReference<>();
        final AtomicLong wakeElapsedNs = new AtomicLong(-1);
        Thread waiter = new Thread(() -> {
            started.countDown();
            try {
                slow.acquire(16000); // would wait 16 seconds
            } catch (Throwable t) {
                caught.set(t);
            } finally {
                woke.countDown();
            }
        }, "tb-close-waiter");
        waiter.start();
        check(started.await(1, TimeUnit.SECONDS), "waiter thread started");
        Thread.sleep(40); // ensure waiter is parked inside acquire()
        long closeStartNs = System.nanoTime();
        slow.close();
        boolean finished = woke.await(1, TimeUnit.SECONDS);
        wakeElapsedNs.set(System.nanoTime() - closeStartNs);
        check(finished, "waiter exited after close()");
        check(caught.get() instanceof InterruptedException,
                "waiter received InterruptedException: " + caught.get());
        double wakeMs = wakeElapsedNs.get() / 1e6;
        check(wakeMs < 100.0, "close() woke waiter in <100ms (got " + String.format("%.2fms", wakeMs) + ")");

        // Subsequent acquire after close() fails immediately
        boolean threwAfterClose = false;
        try {
            slow.acquire(100);
        } catch (InterruptedException e) {
            threwAfterClose = true;
        }
        check(threwAfterClose, "acquire() after close() throws InterruptedException immediately");

        // Multi-thread fairness: 4KB TCP-like vs 1.2KB UDP-like at 500kbps (no starvation)
        final TokenBucket fair = new TokenBucket(62500L);
        fair.acquire((int) fair.getBurstBytes());
        final AtomicLong tcpBytes = new AtomicLong();
        final AtomicLong udpBytes = new AtomicLong();
        final AtomicInteger tcpOps = new AtomicInteger();
        final AtomicInteger udpOps = new AtomicInteger();
        final long deadlineNs = System.nanoTime() + 600_000_000L;

        Thread tcpThread = new Thread(() -> {
            try {
                while (System.nanoTime() < deadlineNs) {
                    fair.acquire(4096);
                    tcpBytes.addAndGet(4096);
                    tcpOps.incrementAndGet();
                }
            } catch (InterruptedException ignored) {
            }
        }, "fair-tcp");
        Thread udpThread = new Thread(() -> {
            try {
                while (System.nanoTime() < deadlineNs) {
                    fair.acquire(1200);
                    udpBytes.addAndGet(1200);
                    udpOps.incrementAndGet();
                }
            } catch (InterruptedException ignored) {
            }
        }, "fair-udp");
        tcpThread.start();
        udpThread.start();
        tcpThread.join(3000);
        udpThread.join(3000);
        fair.close();
        check(tcpOps.get() >= 3, "4KB TCP thread not starved (ops=" + tcpOps.get() + ", bytes=" + tcpBytes.get() + ")");
        check(udpOps.get() >= 3, "1.2KB UDP thread not starved (ops=" + udpOps.get() + ", bytes=" + udpBytes.get() + ")");
    }

    // -------------------------------------------------------------------------
    // 4. SocksServer loopback integration helpers & tests
    // -------------------------------------------------------------------------

    private static void readFully(InputStream in, byte[] buf, int off, int len) throws IOException {
        int got = 0;
        while (got < len) {
            int r = in.read(buf, off + got, len - got);
            if (r < 0) throw new EOFException("EOF after " + got + "/" + len);
            got += r;
        }
    }

    private static Socket socksConnect(int proxyPort, String user, String pass,
                                       byte[] methods, int dstPort, byte[] outReply) throws IOException {
        Socket s = new Socket("127.0.0.1", proxyPort);
        s.setSoTimeout(3000);
        OutputStream out = s.getOutputStream();
        InputStream in = s.getInputStream();

        byte[] greet = new byte[2 + methods.length];
        greet[0] = 0x05;
        greet[1] = (byte) methods.length;
        System.arraycopy(methods, 0, greet, 2, methods.length);
        out.write(greet);
        out.flush();

        byte[] methodResp = new byte[2];
        readFully(in, methodResp, 0, 2);
        if (methodResp[0] != 0x05 || (methodResp[1] & 0xFF) == 0xFF) {
            outReply[0] = methodResp[0];
            outReply[1] = methodResp[1];
            return s;
        }
        if (methodResp[1] == 0x02) {
            byte[] u = user.getBytes(StandardCharsets.UTF_8);
            byte[] p = pass.getBytes(StandardCharsets.UTF_8);
            byte[] auth = new byte[3 + u.length + p.length];
            auth[0] = 0x01;
            auth[1] = (byte) u.length;
            System.arraycopy(u, 0, auth, 2, u.length);
            auth[2 + u.length] = (byte) p.length;
            System.arraycopy(p, 0, auth, 3 + u.length, p.length);
            out.write(auth);
            out.flush();
            byte[] authResp = new byte[2];
            readFully(in, authResp, 0, 2);
            if (authResp[1] != 0x00) {
                outReply[0] = authResp[0];
                outReply[1] = authResp[1];
                return s;
            }
        }
        // CONNECT 127.0.0.1:dstPort
        byte[] req = new byte[]{
                0x05, 0x01, 0x00, 0x01,
                127, 0, 0, 1,
                (byte) ((dstPort >>> 8) & 0xFF), (byte) (dstPort & 0xFF)
        };
        out.write(req);
        out.flush();
        readFully(in, outReply, 0, 10);
        return s;
    }

    private static Socket socksUdpAssociate(int proxyPort, String user, String pass,
                                            int[] outRelayPort) throws IOException {
        Socket s = new Socket("127.0.0.1", proxyPort);
        s.setSoTimeout(3000);
        OutputStream out = s.getOutputStream();
        InputStream in = s.getInputStream();

        if (user != null && pass != null) {
            out.write(new byte[]{0x05, 0x02, 0x00, 0x02});
            out.flush();
            byte[] mr = new byte[2];
            readFully(in, mr, 0, 2);
            if (mr[0] != 0x05 || mr[1] != 0x02) throw new IOException("Expected 0x02, got " + mr[1]);
            byte[] u = user.getBytes(StandardCharsets.UTF_8);
            byte[] p = pass.getBytes(StandardCharsets.UTF_8);
            byte[] auth = new byte[3 + u.length + p.length];
            auth[0] = 0x01;
            auth[1] = (byte) u.length;
            System.arraycopy(u, 0, auth, 2, u.length);
            auth[2 + u.length] = (byte) p.length;
            System.arraycopy(p, 0, auth, 3 + u.length, p.length);
            out.write(auth);
            out.flush();
            byte[] ar = new byte[2];
            readFully(in, ar, 0, 2);
            if (ar[1] != 0x00) throw new IOException("Auth failed: " + ar[1]);
        } else {
            out.write(new byte[]{0x05, 0x01, 0x00});
            out.flush();
            byte[] mr = new byte[2];
            readFully(in, mr, 0, 2);
            if (mr[0] != 0x05 || mr[1] != 0x00) throw new IOException("Expected 0x00, got " + mr[1]);
        }

        // UDP ASSOCIATE 0.0.0.0:0
        out.write(new byte[]{0x05, 0x03, 0x00, 0x01, 0, 0, 0, 0, 0, 0});
        out.flush();
        byte[] rep = new byte[10];
        readFully(in, rep, 0, 10);
        if (rep[0] != 0x05 || rep[1] != 0x00) {
            throw new IOException("UDP ASSOCIATE failed rep=" + rep[1]);
        }
        outRelayPort[0] = ((rep[8] & 0xFF) << 8) | (rep[9] & 0xFF);
        return s;
    }

    private static byte[] buildSocksUdpIpv4(int dstPort, byte[] payload) {
        byte[] pkt = new byte[10 + payload.length];
        pkt[3] = 0x01;
        pkt[4] = 127;
        pkt[5] = 0;
        pkt[6] = 0;
        pkt[7] = 1;
        pkt[8] = (byte) ((dstPort >>> 8) & 0xFF);
        pkt[9] = (byte) (dstPort & 0xFF);
        System.arraycopy(payload, 0, pkt, 10, payload.length);
        return pkt;
    }

    private static void testSocksServerAuth() throws Exception {
        final String user = "0123456789abcdef01234567";
        final String pass = "fedcba9876543210fedcba98";
        final List<String> logs = Collections.synchronizedList(new ArrayList<String>());

        ServerSocket echoSrv = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        Thread echoThread = new Thread(() -> {
            while (!echoSrv.isClosed()) {
                try (Socket c = echoSrv.accept()) {
                    byte[] buf = new byte[1024];
                    int n = c.getInputStream().read(buf);
                    if (n > 0) {
                        c.getOutputStream().write(buf, 0, n);
                        c.getOutputStream().flush();
                    }
                } catch (IOException ignored) {
                }
            }
        }, "auth-echo");
        echoThread.setDaemon(true);
        echoThread.start();

        SocksServer authProxy = new SocksServer(0, 0, user, pass, (msg, t) -> logs.add(msg));
        int port = authProxy.start();
        try {
            // 1. No-Auth only offered -> rejected [0x05, 0xFF]
            byte[] rep1 = new byte[10];
            try (Socket s = socksConnect(port, user, pass, new byte[]{0x00}, echoSrv.getLocalPort(), rep1)) {
                check(s.isBound(), "auth reject socket bound");
                checkEq(rep1[0] & 0xFF, 0x05, "auth reject version");
                checkEq(rep1[1] & 0xFF, 0xFF, "auth mode rejects no-auth-only client with 0xFF");
            }

            // 2. Both [0x00, 0x02] offered, wrong password -> [0x01, 0x01]
            byte[] rep2 = new byte[10];
            try (Socket s = socksConnect(port, user, "wrongpasswrongpasswrongp", new byte[]{0x00, 0x02},
                    echoSrv.getLocalPort(), rep2)) {
                check(s.isBound(), "wrong-pass socket bound");
                checkEq(rep2[0] & 0xFF, 0x01, "RFC 1929 subneg version");
                checkEq(rep2[1] & 0xFF, 0x01, "RFC 1929 wrong password returns status 0x01");
            }

            // 3. Correct user/pass with [0x00, 0x02] (tun2socks style) -> succeeds + echo works
            byte[] rep3 = new byte[10];
            try (Socket s = socksConnect(port, user, pass, new byte[]{0x00, 0x02}, echoSrv.getLocalPort(), rep3)) {
                checkEq(rep3[0] & 0xFF, 0x05, "auth success SOCKS ver");
                checkEq(rep3[1] & 0xFF, 0x00, "auth success REP=0x00");
                byte[] msg = "hello-rfc1929".getBytes(StandardCharsets.UTF_8);
                s.getOutputStream().write(msg);
                s.getOutputStream().flush();
                byte[] got = new byte[msg.length];
                readFully(s.getInputStream(), got, 0, got.length);
                check(Arrays.equals(msg, got), "authenticated TCP echo payload intact");
            }
        } finally {
            authProxy.stop();
            echoSrv.close();
        }

        // 4. No-Auth mode
        ServerSocket echoSrv2 = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        Thread echoThread2 = new Thread(() -> {
            while (!echoSrv2.isClosed()) {
                try (Socket c = echoSrv2.accept()) {
                    byte[] buf = new byte[1024];
                    int n = c.getInputStream().read(buf);
                    if (n > 0) {
                        c.getOutputStream().write(buf, 0, n);
                        c.getOutputStream().flush();
                    }
                } catch (IOException ignored) {
                }
            }
        }, "noauth-echo");
        echoThread2.setDaemon(true);
        echoThread2.start();

        SocksServer openProxy = new SocksServer(0, 0);
        int openPort = openProxy.start();
        try {
            byte[] repOk = new byte[10];
            try (Socket s = socksConnect(openPort, null, null, new byte[]{0x00}, echoSrv2.getLocalPort(), repOk)) {
                checkEq(repOk[1] & 0xFF, 0x00, "no-auth mode accepts 0x00");
                byte[] msg = "hello-noauth".getBytes(StandardCharsets.UTF_8);
                s.getOutputStream().write(msg);
                s.getOutputStream().flush();
                byte[] got = new byte[msg.length];
                readFully(s.getInputStream(), got, 0, got.length);
                check(Arrays.equals(msg, got), "no-auth TCP echo intact");
            }
            byte[] repBad = new byte[10];
            try (Socket s = socksConnect(openPort, "u", "p", new byte[]{0x02}, echoSrv2.getLocalPort(), repBad)) {
                check(s.isBound(), "no-auth reject socket bound");
                checkEq(repBad[1] & 0xFF, 0xFF, "no-auth mode rejects auth-only client with 0xFF");
            }
        } finally {
            openProxy.stop();
            echoSrv2.close();
        }
    }

    private static void testSocksServerTcpRelayAndErrorReply() throws Exception {
        // 500kbps = 62500 B/s, burst = 31250 B; send 96KB (~31.25KB burst + ~65KB steady ~= 1.04s)
        final int totalBytes = 96 * 1024;
        final byte[] expected = new byte[totalBytes];
        for (int i = 0; i < totalBytes; i++) expected[i] = (byte) (i * 31 + 7);

        ServerSocket senderSrv = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        Thread senderThread = new Thread(() -> {
            try (Socket c = senderSrv.accept()) {
                // Read 16-byte request first, then stream totalBytes back
                byte[] req = new byte[16];
                readFully(c.getInputStream(), req, 0, req.length);
                c.getOutputStream().write(expected);
                c.getOutputStream().flush();
            } catch (IOException ignored) {
            }
        }, "tcp-sender");
        senderThread.setDaemon(true);
        senderThread.start();

        SocksServer proxy = new SocksServer(62500L, 62500L);
        int proxyPort = proxy.start();
        try {
            byte[] rep = new byte[10];
            byte[] received = new byte[totalBytes];
            long t0;
            long t1;
            try (Socket s = socksConnect(proxyPort, null, null, new byte[]{0x00}, senderSrv.getLocalPort(), rep)) {
                checkEq(rep[1] & 0xFF, 0x00, "TCP relay CONNECT success");
                s.setSoTimeout(5000);
                t0 = System.nanoTime();
                s.getOutputStream().write("0123456789abcdef".getBytes(StandardCharsets.US_ASCII));
                s.getOutputStream().flush();
                readFully(s.getInputStream(), received, 0, totalBytes);
                t1 = System.nanoTime();
            }
            check(Arrays.equals(expected, received), "TCP relay 96KB payload byte-exact");
            double elapsedSec = (t1 - t0) / 1e9;
            // Effective steady bytes after 31250B burst: (98304 - 31250) = 67054B -> ~1.07s expected
            double steadyBps = (totalBytes - 31250.0) / elapsedSec;
            checkRange(steadyBps, 62500.0 * 0.80, 62500.0 * 1.20,
                    "TCP relay steady rate around 500kbps (elapsed=" + String.format("%.3fs", elapsedSec) + ")");
            checkEq(proxy.getBytesDown(), totalBytes, "TCP getBytesDown exact match");
            checkEq(proxy.getBytesUp(), 16L, "TCP getBytesUp exact match");

            // Connection refused -> SOCKS5 error reply (not silent close)
            int unusedPort;
            try (ServerSocket tmp = new ServerSocket(0, 1, InetAddress.getByName("127.0.0.1"))) {
                unusedPort = tmp.getLocalPort();
            }
            byte[] errRep = new byte[10];
            try (Socket s = socksConnect(proxyPort, null, null, new byte[]{0x00}, unusedPort, errRep)) {
                check(s.isBound(), "connect-fail socket bound");
                checkEq(errRep[0] & 0xFF, 0x05, "connect-fail SOCKS5 version");
                check((errRep[1] & 0xFF) != 0x00, "connect-fail returns non-zero SOCKS5 REP=" + (errRep[1] & 0xFF));
            }
        } finally {
            proxy.stop();
            senderSrv.close();
        }
    }

    private static void testSocksServerUdpLeakFreeAndQuicOpt() throws Exception {
        // 1. UDP ASSOCIATE leak-zero regression test (v0.6 bug)
        DatagramSocket echoUdp = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
        echoUdp.setSoTimeout(500);
        final int echoPort = echoUdp.getLocalPort();
        Thread udpEchoThread = new Thread(() -> {
            byte[] buf = new byte[4096];
            while (!echoUdp.isClosed()) {
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    echoUdp.receive(p);
                    DatagramPacket resp = new DatagramPacket(p.getData(), p.getOffset(), p.getLength(),
                            p.getAddress(), p.getPort());
                    echoUdp.send(resp);
                } catch (SocketTimeoutException ignored) {
                } catch (IOException ignored) {
                    break;
                }
            }
        }, "udp-echo");
        udpEchoThread.setDaemon(true);
        udpEchoThread.start();

        String user = "aabbccddeeff001122334455";
        String pass = "554433221100ffeeddccbbaa";
        SocksServer proxy = new SocksServer(0, 0, user, pass, null);
        int proxyPort = proxy.start();
        try {
            List<Socket> ctrls = new ArrayList<>();
            for (int i = 0; i < 5; i++) {
                int[] relayPort = new int[1];
                Socket ctrl = socksUdpAssociate(proxyPort, user, pass, relayPort);
                ctrls.add(ctrl);
                try (DatagramSocket client = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"))) {
                    client.setSoTimeout(2000);
                    byte[] payload = ("udp-session-" + i).getBytes(StandardCharsets.UTF_8);
                    byte[] wrapped = buildSocksUdpIpv4(echoPort, payload);
                    client.send(new DatagramPacket(wrapped, wrapped.length,
                            InetAddress.getByName("127.0.0.1"), relayPort[0]));
                    byte[] rbuf = new byte[1024];
                    DatagramPacket resp = new DatagramPacket(rbuf, rbuf.length);
                    client.receive(resp);
                    byte[] got = Arrays.copyOfRange(resp.getData(), 10, resp.getLength());
                    check(Arrays.equals(payload, got), "UDP ASSOCIATE echo #" + i);
                }
            }
            checkEq(proxy.getActiveUdpSessions(), 5, "5 active UDP sessions tracked");

            // Close all TCP control sockets -> active sessions must drop to 0 quickly
            for (Socket ctrl : ctrls) ctrl.close();
            long waitDeadline = System.nanoTime() + 2_000_000_000L;
            while (proxy.getActiveUdpSessions() > 0 && System.nanoTime() < waitDeadline) {
                Thread.sleep(20);
            }
            checkEq(proxy.getActiveUdpSessions(), 0, "all 5 UDP sessions cleaned up after TCP control close (no leak)");
        } finally {
            proxy.stop();
            echoUdp.close();
        }

        // 2. Upload small-packet (<=128B QUIC ACK) bypass while upBucket is saturated
        DatagramSocket ackEcho = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
        ackEcho.setSoTimeout(500);
        final int ackEchoPort = ackEcho.getLocalPort();
        Thread ackEchoThread = new Thread(() -> {
            byte[] buf = new byte[4096];
            while (!ackEcho.isClosed()) {
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    ackEcho.receive(p);
                    ackEcho.send(new DatagramPacket(p.getData(), p.getOffset(), p.getLength(),
                            p.getAddress(), p.getPort()));
                } catch (SocketTimeoutException ignored) {
                } catch (IOException ignored) {
                    break;
                }
            }
        }, "udp-ack-echo");
        ackEchoThread.setDaemon(true);
        ackEchoThread.start();

        // upBps = 2000 B/s (16kbps, burst=16KB), downBps = unlimited
        SocksServer ackProxy = new SocksServer(0L, 2000L);
        int ackProxyPort = ackProxy.start();
        try {
            int[] relayPort = new int[1];
            try (Socket ctrl = socksUdpAssociate(ackProxyPort, null, null, relayPort);
                 DatagramSocket client = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"))) {
                check(ctrl.isConnected(), "ack saturation ctrl connected");
                client.setSoTimeout(1500);
                // Saturate upBucket with 22KB (>16KB burst) via 1200B packets
                byte[] big = new byte[1200];
                Arrays.fill(big, (byte) 0x41);
                byte[] wrappedBig = buildSocksUdpIpv4(ackEchoPort, big);
                for (int i = 0; i < 16; i++) {
                    client.send(new DatagramPacket(wrappedBig, wrappedBig.length,
                            InetAddress.getByName("127.0.0.1"), relayPort[0]));
                }
                // Wait briefly so relay has started draining burst and upBucket is congested
                Thread.sleep(50);
                // Drain echoed big packets asynchronously or use a separate UDP session for small ACK
                int[] ackRelayPort = new int[1];
                try (Socket ackCtrl = socksUdpAssociate(ackProxyPort, null, null, ackRelayPort);
                     DatagramSocket ackClient = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"))) {
                    check(ackCtrl.isConnected(), "ack probe ctrl connected");
                    ackClient.setSoTimeout(1000);
                    long bytesUpBefore = ackProxy.getBytesUp();
                    byte[] smallAck = new byte[64];
                    Arrays.fill(smallAck, (byte) 0x5A);
                    byte[] wrappedAck = buildSocksUdpIpv4(ackEchoPort, smallAck);
                    long t0 = System.nanoTime();
                    ackClient.send(new DatagramPacket(wrappedAck, wrappedAck.length,
                            InetAddress.getByName("127.0.0.1"), ackRelayPort[0]));
                    byte[] rbuf = new byte[512];
                    DatagramPacket resp = new DatagramPacket(rbuf, rbuf.length);
                    ackClient.receive(resp);
                    double rttMs = (System.nanoTime() - t0) / 1e6;
                    byte[] got = Arrays.copyOfRange(resp.getData(), 10, resp.getLength());
                    check(Arrays.equals(smallAck, got), "small <=128B UDP ACK echoed intact");
                    check(rttMs < 250.0, "small <=128B UDP ACK bypassed congested upBucket (<250ms, got "
                            + String.format("%.1fms", rttMs) + ")");
                    check(ackProxy.getBytesUp() >= bytesUpBefore + 64, "small ACK still counted in bytesUp");
                }
            }
        } finally {
            ackProxy.stop();
            ackEcho.close();
        }

        // 3. Downstream UDP overload early drop (getDroppedUdpPackets() > 0)
        // Multiple concurrent UDP streams (like YouTube multi-range QUIC) compete on downBucket
        // pushing GCRA reservation > 400ms so tryAcquireWithMaxWait triggers early drop.
        DatagramSocket floodSrv = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
        floodSrv.setSoTimeout(500);
        final int floodPort = floodSrv.getLocalPort();
        Thread floodThread = new Thread(() -> {
            byte[] buf = new byte[2048];
            byte[] chunk = new byte[1200];
            Arrays.fill(chunk, (byte) 0x33);
            while (!floodSrv.isClosed()) {
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    floodSrv.receive(p);
                    // Reply with 20 x 1200B = 24KB burst per stream
                    for (int i = 0; i < 20; i++) {
                        floodSrv.send(new DatagramPacket(chunk, chunk.length, p.getAddress(), p.getPort()));
                    }
                } catch (SocketTimeoutException ignored) {
                } catch (IOException ignored) {
                    break;
                }
            }
        }, "udp-flood");
        floodThread.setDaemon(true);
        floodThread.start();

        SocksServer dropProxy = new SocksServer(4000L, 0L); // 32kbps down, burst 16KB
        int dropProxyPort = dropProxy.start();
        List<Socket> floodCtrls = new ArrayList<>();
        List<DatagramSocket> floodClients = new ArrayList<>();
        try {
            byte[] trigger = buildSocksUdpIpv4(floodPort, "GO".getBytes(StandardCharsets.US_ASCII));
            int[] floodRelays = new int[4];
            for (int i = 0; i < 4; i++) {
                int[] rp = new int[1];
                Socket ctrl = socksUdpAssociate(dropProxyPort, null, null, rp);
                DatagramSocket client = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
                client.setSoTimeout(150);
                floodCtrls.add(ctrl);
                floodClients.add(client);
                floodRelays[i] = rp[0];
            }
            // Trigger all 4 streams together so total offered burst is 96KB >> 16KB + 400ms*4KB/s
            for (int i = 0; i < 4; i++) {
                floodClients.get(i).send(new DatagramPacket(trigger, trigger.length,
                        InetAddress.getByName("127.0.0.1"), floodRelays[i]));
            }
            int recvCount = 0;
            byte[] rbuf = new byte[2048];
            long endNs = System.nanoTime() + 1_200_000_000L;
            while (System.nanoTime() < endNs) {
                for (DatagramSocket client : floodClients) {
                    try {
                        DatagramPacket resp = new DatagramPacket(rbuf, rbuf.length);
                        client.receive(resp);
                        recvCount++;
                    } catch (SocketTimeoutException ignored) {
                    }
                }
                if (recvCount > 0 && dropProxy.getDroppedUdpPackets() > 0) break;
            }
            check(recvCount > 0, "UDP flood delivered initial packets (recv=" + recvCount + ")");
            check(dropProxy.getDroppedUdpPackets() > 0,
                    "UDP overload triggered early drop (dropped=" + dropProxy.getDroppedUdpPackets() + ")");
        } finally {
            for (DatagramSocket c : floodClients) c.close();
            for (Socket s : floodCtrls) s.close();
            dropProxy.stop();
            floodSrv.close();
        }
    }

    private static void testSocksServerDnsBypassAndStop() throws Exception {
        // DNS port helper verification + live loopback DNS bypass when bucket is deeply saturated
        check(SocksServer.isDnsPort(53), "isDnsPort(53) == true");
        check(!SocksServer.isDnsPort(443), "isDnsPort(443) == false");
        check(!SocksServer.isDnsPort(0), "isDnsPort(0) == false");

        DatagramSocket dnsMock = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"));
        dnsMock.setSoTimeout(500);
        final int dnsMockPort = dnsMock.getLocalPort();
        Thread dnsThread = new Thread(() -> {
            byte[] buf = new byte[2048];
            while (!dnsMock.isClosed()) {
                try {
                    DatagramPacket p = new DatagramPacket(buf, buf.length);
                    dnsMock.receive(p);
                    // Send a >128B DNS response so it would NOT hit small-packet bypass
                    byte[] respData = new byte[300];
                    System.arraycopy(p.getData(), p.getOffset(), respData, 0, Math.min(p.getLength(), 64));
                    dnsMock.send(new DatagramPacket(respData, respData.length, p.getAddress(), p.getPort()));
                } catch (SocketTimeoutException ignored) {
                } catch (IOException ignored) {
                    break;
                }
            }
        }, "dns-mock");
        dnsThread.setDaemon(true);
        dnsThread.start();

        // Ultra-slow 8kbps (1000 B/s) down & up
        SocksServer dnsProxy = new SocksServer(1000L, 1000L);
        dnsProxy.setDnsPortForTest(dnsMockPort);
        int proxyPort = dnsProxy.start();
        try {
            // Drain both buckets with a dummy TCP transfer first? Simpler: send large 300B query repeatedly
            // Even better: send 100 x 300B (= 30KB >> 16KB burst) to DNS port; at 1000 B/s throttled that would take 14+ sec!
            int[] relayPort = new int[1];
            try (Socket ctrl = socksUdpAssociate(proxyPort, null, null, relayPort);
                 DatagramSocket client = new DatagramSocket(0, InetAddress.getByName("127.0.0.1"))) {
                check(ctrl.isConnected(), "dns bypass ctrl connected");
                client.setSoTimeout(1500);
                byte[] query = new byte[200]; // > 128B so not small-ACK bypass
                Arrays.fill(query, (byte) 0x11);
                byte[] wrapped = buildSocksUdpIpv4(dnsMockPort, query);
                long t0 = System.nanoTime();
                for (int i = 0; i < 80; i++) {
                    client.send(new DatagramPacket(wrapped, wrapped.length,
                            InetAddress.getByName("127.0.0.1"), relayPort[0]));
                    byte[] rbuf = new byte[1024];
                    DatagramPacket resp = new DatagramPacket(rbuf, rbuf.length);
                    client.receive(resp);
                    checkEq(resp.getLength() - 10, 300, "DNS mock response size #" + i);
                }
                double elapsedMs = (System.nanoTime() - t0) / 1e6;
                // 80 * 300B = 24KB down (>16KB burst) + 80 * 200B = 16KB up. If throttled at 1KB/s, >8000ms.
                check(elapsedMs < 1500.0, "DNS bypass 24KB at 8kbps completed rapidly ("
                        + String.format("%.1fms", elapsedMs) + ")");
                check(dnsProxy.getDnsBypassPackets() >= 160,
                        "dnsBypassPackets counted up+down (" + dnsProxy.getDnsBypassPackets() + ")");
                checkEq(dnsProxy.getDroppedUdpPackets(), 0L, "DNS packets never dropped");
            }

            // stop() terminates active session promptly
            int[] activeRelay = new int[1];
            Socket openCtrl = socksUdpAssociate(proxyPort, null, null, activeRelay);
            long stopStart = System.nanoTime();
            dnsProxy.stop();
            double stopMs = (System.nanoTime() - stopStart) / 1e6;
            openCtrl.close();
            check(stopMs < 500.0, "SocksServer.stop() finished cleanly in <500ms ("
                    + String.format("%.1fms", stopMs) + ")");
            checkEq(dnsProxy.getActiveUdpSessions(), 0, "stop() cleared active UDP sessions");
        } finally {
            dnsProxy.stop();
            dnsMock.close();
        }
    }

    private static void testSocksServerUdpCodecBoundary() throws Exception {
        SocksServer.ParsedUdp out = new SocksServer.ParsedUdp();
        // Null / short / bad bounds
        check(!SocksServer.parseUdp(null, 0, 10, out), "parseUdp null data rejected");
        check(!SocksServer.parseUdp(new byte[10], 0, 10, null), "parseUdp null out rejected");
        check(!SocksServer.parseUdp(new byte[3], 0, 3, out), "parseUdp len<4 rejected");
        check(!SocksServer.parseUdp(new byte[10], -1, 5, out), "parseUdp negative off rejected");
        check(!SocksServer.parseUdp(new byte[10], 8, 5, out), "parseUdp off+len>buf rejected");

        // Non-zero RSV / FRAG
        byte[] frag = buildSocksUdpIpv4(443, new byte[]{1, 2});
        frag[2] = 0x01;
        check(!SocksServer.parseUdp(frag, 0, frag.length, out), "parseUdp FRAG!=0 rejected");
        byte[] rsv = buildSocksUdpIpv4(443, new byte[]{1, 2});
        rsv[0] = 0x01;
        check(!SocksServer.parseUdp(rsv, 0, rsv.length, out), "parseUdp RSV!=0 rejected");

        // Truncated IPv4 / IPv6 / Domain / bad ATYP / port 0
        check(!SocksServer.parseUdp(new byte[]{0, 0, 0, 0x01, 127, 0, 0, 1, 0}, 0, 9, out),
                "parseUdp truncated IPv4 rejected");
        check(!SocksServer.parseUdp(new byte[]{0, 0, 0, 0x04, 0, 0, 0, 0}, 0, 8, out),
                "parseUdp truncated IPv6 rejected");
        check(!SocksServer.parseUdp(new byte[]{0, 0, 0, 0x03, 5, 'a', 'b'}, 0, 7, out),
                "parseUdp truncated domain rejected");
        check(!SocksServer.parseUdp(new byte[]{0, 0, 0, 0x03, 0, 0, 53}, 0, 7, out),
                "parseUdp zero-length domain rejected");
        check(!SocksServer.parseUdp(new byte[]{0, 0, 0, 0x09, 1, 2, 3, 4, 0, 53}, 0, 10, out),
                "parseUdp invalid ATYP rejected");
        byte[] portZero = buildSocksUdpIpv4(0, new byte[]{1});
        check(!SocksServer.parseUdp(portZero, 0, portZero.length, out), "parseUdp port==0 rejected");

        // Round-trip IPv4 via writeUdpHeaderInPlace
        byte[] buf4 = new byte[64];
        byte[] payload4 = "quic-payload".getBytes(StandardCharsets.UTF_8);
        System.arraycopy(payload4, 0, buf4, 22, payload4.length);
        InetAddress addr4 = InetAddress.getByName("198.51.100.42");
        int start4 = SocksServer.writeUdpHeaderInPlace(buf4, 22, addr4, 443);
        checkEq(start4, 12, "writeUdpHeaderInPlace IPv4 start offset");
        check(SocksServer.parseUdp(buf4, start4, (22 - start4) + payload4.length, out), "parseUdp IPv4 roundtrip");
        checkEq(out.address, addr4, "parseUdp IPv4 addr");
        checkEq(out.port, 443, "parseUdp IPv4 port");
        checkEq(out.dataLen, payload4.length, "parseUdp IPv4 payload len");
        check(Arrays.equals(payload4, Arrays.copyOfRange(out.data, out.dataOff, out.dataOff + out.dataLen)),
                "parseUdp IPv4 payload bytes");

        // Round-trip IPv6 via writeUdpHeaderInPlace
        byte[] buf6 = new byte[64];
        byte[] payload6 = new byte[]{9, 8, 7, 6};
        System.arraycopy(payload6, 0, buf6, 22, payload6.length);
        InetAddress addr6 = InetAddress.getByName("2001:db8::1");
        int start6 = SocksServer.writeUdpHeaderInPlace(buf6, 22, addr6, 8443);
        checkEq(start6, 0, "writeUdpHeaderInPlace IPv6 start offset");
        check(SocksServer.parseUdp(buf6, start6, (22 - start6) + payload6.length, out), "parseUdp IPv6 roundtrip");
        checkEq(out.address, addr6, "parseUdp IPv6 addr");
        checkEq(out.port, 8443, "parseUdp IPv6 port");
        checkEq(out.dataLen, payload6.length, "parseUdp IPv6 payload len");

        // Insufficient headroom returns -1
        checkEq(SocksServer.writeUdpHeaderInPlace(buf4, 5, addr4, 443), -1,
                "writeUdpHeaderInPlace insufficient headroom -> -1");
        checkEq(SocksServer.writeUdpHeaderInPlace(null, 22, addr4, 443), -1,
                "writeUdpHeaderInPlace null buf -> -1");
    }

    // -------------------------------------------------------------------------
    // 10. v2 Direct Engine policy & per-UID fallback tests
    // -------------------------------------------------------------------------

    private static void testV2EnginePolicyAndPerUidFallback() {
        // Default engine mode must remain v0.7.2 SOCKS path (ENGINE_V1_SOCKS = 0).
        checkEq(RatePolicy.ENGINE_V1_SOCKS, 0, "ENGINE_V1_SOCKS == 0");
        checkEq(RatePolicy.ENGINE_V2_DIRECT, 1, "ENGINE_V2_DIRECT == 1");
        checkEq(RatePolicy.normalizeEngineMode(0), RatePolicy.ENGINE_V1_SOCKS, "normalize 0 -> v1");
        checkEq(RatePolicy.normalizeEngineMode(1), RatePolicy.ENGINE_V2_DIRECT, "normalize 1 -> v2");
        checkEq(RatePolicy.normalizeEngineMode(-1), RatePolicy.ENGINE_V1_SOCKS, "normalize -1 -> v1 fallback");
        checkEq(RatePolicy.normalizeEngineMode(99), RatePolicy.ENGINE_V1_SOCKS, "normalize 99 -> v1 fallback");

        // Effective engine requires BOTH user selection AND v2 native support.
        checkEq(RatePolicy.resolveEffectiveEngine(RatePolicy.ENGINE_V1_SOCKS, true),
                RatePolicy.ENGINE_V1_SOCKS, "v1 selected with v2 .so stays v1");
        checkEq(RatePolicy.resolveEffectiveEngine(RatePolicy.ENGINE_V1_SOCKS, false),
                RatePolicy.ENGINE_V1_SOCKS, "v1 selected with legacy .so stays v1");
        checkEq(RatePolicy.resolveEffectiveEngine(RatePolicy.ENGINE_V2_DIRECT, true),
                RatePolicy.ENGINE_V2_DIRECT, "v2 selected with v2 .so activates v2");
        checkEq(RatePolicy.resolveEffectiveEngine(RatePolicy.ENGINE_V2_DIRECT, false),
                RatePolicy.ENGINE_V1_SOCKS, "v2 selected with legacy .so safely falls back to v1");

        // Foreground polling is disabled in v2 Direct mode (zero UsageStats/dumpsys dependency).
        check(RatePolicy.needsForegroundPolling(RatePolicy.ENGINE_V1_SOCKS), "v1 requires foreground polling");
        check(!RatePolicy.needsForegroundPolling(RatePolicy.ENGINE_V2_DIRECT), "v2 needs zero foreground polling");
        check(RatePolicy.needsForegroundPolling(999), "unknown mode falls back to v1 polling");

        // Per-UID rate resolution and INVALID_UID / unknown UID fallback rate.
        long braveBps = RatePolicy.kbpsToBytesPerSec(500);
        long ytBps = RatePolicy.kbpsToBytesPerSec(500);
        long xBps = RatePolicy.kbpsToBytesPerSec(1000);
        long fallbackBps = RatePolicy.kbpsToBytesPerSec(RatePolicy.minTargetKbps(500, 500, 1000));

        Map<Integer, Long> uidRates = new HashMap<>();
        uidRates.put(10438, braveBps);
        uidRates.put(10500, ytBps);
        uidRates.put(10282, xBps);
        uidRates.put(10600, 0L); // invalid zero entry must fall back

        checkEq(RatePolicy.resolveUidRateBps(10438, uidRates, fallbackBps), braveBps, "per-UID Brave 500kbps");
        checkEq(RatePolicy.resolveUidRateBps(10500, uidRates, fallbackBps), ytBps, "per-UID YouTube 500kbps");
        checkEq(RatePolicy.resolveUidRateBps(10282, uidRates, fallbackBps), xBps, "per-UID X 1000kbps");
        checkEq(RatePolicy.resolveUidRateBps(-1, uidRates, fallbackBps), fallbackBps, "INVALID_UID -> fallback rate");
        checkEq(RatePolicy.resolveUidRateBps(10999, uidRates, fallbackBps), fallbackBps, "unknown UID -> fallback rate");
        checkEq(RatePolicy.resolveUidRateBps(10600, uidRates, fallbackBps), fallbackBps, "zero rate entry -> fallback rate");
        checkEq(RatePolicy.resolveUidRateBps(10438, null, fallbackBps), fallbackBps, "null map -> fallback rate");
        checkEq(RatePolicy.resolveUidRateBps(-1, uidRates, -500L), 0L, "negative fallback clamped to 0");

        // Direct notification label formatting & clamping.
        checkEq(RatePolicy.directNotificationText(500, 500, 1000),
                "制限中(v2 per-UID): B500/Y500/X1000kbps", "directNotificationText default");
        checkEq(RatePolicy.directNotificationText(300, 800, 1500),
                "制限中(v2 per-UID): B300/Y800/X1500kbps", "directNotificationText custom");
        checkEq(RatePolicy.directNotificationText(0, -1, 999999),
                "制限中(v2 per-UID): B500/Y500/X100000kbps", "directNotificationText clamped");
    }

    // -------------------------------------------------------------------------
    // 11. Silent notification, configurable burst, pacing smoothing & DailyStats
    // -------------------------------------------------------------------------

    private static void testSilentNotificationAndBurstPolicy() {
        // Silent fixed notification copy: strictly "制限中" or "無制限" regardless of app/rate.
        checkEq(RatePolicy.fixedNotificationText(true), "制限中", "fixedNotificationText limiting");
        checkEq(RatePolicy.fixedNotificationText(false), "無制限", "fixedNotificationText unlimited");
        check(!RatePolicy.fixedNotificationText(true).contains("kbps"),
                "fixed notification must not contain dynamic kbps");
        check(!RatePolicy.fixedNotificationText(true).contains("YouTube"),
                "fixed notification must not contain foreground app name");

        // Burst defaults & presets (average rates remain unchanged: 500/500/1000).
        checkEq(RatePolicy.DEFAULT_BRAVE_KBPS, 500, "Brave default average rate unchanged");
        checkEq(RatePolicy.DEFAULT_YOUTUBE_KBPS, 500, "YouTube default average rate unchanged");
        checkEq(RatePolicy.DEFAULT_X_KBPS, 1000, "X default average rate unchanged");
        checkEq(RatePolicy.DEFAULT_BRAVE_BURST_KB, 256, "Brave default burst 256KB");
        checkEq(RatePolicy.DEFAULT_YOUTUBE_BURST_KB, 384, "YouTube default burst 384KB");
        checkEq(RatePolicy.DEFAULT_X_BURST_KB, 256, "X default burst 256KB");
        check(Arrays.equals(RatePolicy.BURST_PRESETS_KB, new int[]{128, 256, 384, 512}), "BURST_PRESETS_KB");

        // Clamp & conversion
        checkEq(RatePolicy.clampBurstKb(0, 256), 256, "clampBurstKb zero -> fallback");
        checkEq(RatePolicy.clampBurstKb(-10, 384), 384, "clampBurstKb neg -> fallback");
        checkEq(RatePolicy.clampBurstKb(4, 256), 16, "clampBurstKb min floor 16KB");
        checkEq(RatePolicy.clampBurstKb(9999, 256), 2048, "clampBurstKb max ceiling 2048KB");
        checkEq(RatePolicy.burstKbToBytes(384), 384L * 1024L, "burstKbToBytes 384KB");
        checkEq(RatePolicy.upBurstBytesForDown(384L * 1024L), 65536L, "upBurst capped at 64KB");
        checkEq(RatePolicy.upBurstBytesForDown(32L * 1024L), 32768L, "upBurst <= 64KB kept");
        checkEq(RatePolicy.upBurstBytesForDown(1024L), TokenBucket.MIN_BURST_BYTES, "upBurst floored at 16KB");

        // resolveBurstKb respects foreground app, screen-off, and lock screen
        checkEq(RatePolicy.resolveBurstKb(RatePolicy.PKG_YOUTUBE, true, false, 256, 384, 256),
                384, "resolveBurstKb YouTube foreground -> 384KB");
        checkEq(RatePolicy.resolveBurstKb(RatePolicy.PKG_BRAVE, true, false, 256, 384, 256),
                256, "resolveBurstKb Brave foreground -> 256KB");
        checkEq(RatePolicy.resolveBurstKb(RatePolicy.PKG_YOUTUBE, false, false, 256, 384, 256),
                256, "resolveBurstKb screen off -> min 256KB");
        checkEq(RatePolicy.resolveBurstKb(RatePolicy.PKG_YOUTUBE, true, true, 256, 384, 256),
                256, "resolveBurstKb lock screen -> min 256KB");
        checkEq(RatePolicy.minTargetBurstKb(256, 384, 128), 128, "minTargetBurstKb");

        // Effective throughput calculation
        checkRange(RatePolicy.effectiveKbps(625_000L, 10L), 499.9, 500.1, "effectiveKbps 625KB/10s == 500kbps");
        checkRange(RatePolicy.effectiveKbps(0L, 10L), 0.0, 0.0, "effectiveKbps 0 bytes");
        checkRange(RatePolicy.effectiveKbps(100_000L, 0L), 0.0, 0.0, "effectiveKbps 0 sec");
    }

    private static void testTokenBucketCustomBurstAndWaitCap() throws Exception {
        // 1. Custom 384KB burst passes search UI immediately without raising 500kbps steady rate.
        FakeClock fc = new FakeClock();
        TokenBucket tb = new TokenBucket(62500L, fc); // 500 kbps
        tb.setBurstBytes(384L * 1024L);
        checkEq(tb.getBurstBytes(), 384L * 1024L, "custom burst 384KB applied");

        long searchBytes = 250L * 1024L;
        for (long rem = searchBytes; rem > 0L; ) {
            int n = (int) Math.min(1460L, rem);
            tb.acquire(n);
            rem -= n;
        }
        checkEq(fc.totalSleptNs, 0L, "250KB search burst slept 0ns inside 384KB burst");
        checkEq(tb.getBurstDepletions(), 0L, "zero depletions while inside burst");
        checkRange((double) tb.getBurstConsumedBytes(), searchBytes - 16, searchBytes,
                "burstConsumedBytes matches 250KB");

        // Drain rest of burst + 200KB -> exactly 1 depletion transition.
        for (long rem = 200L * 1024L; rem > 0L; ) {
            int n = (int) Math.min(1460L, rem);
            tb.acquire(n);
            rem -= n;
        }
        checkEq(tb.getBurstDepletions(), 1L, "exactly 1 burst depletion transition");

        // Steady state after depletion must remain 500kbps (+/-1%).
        long t0 = fc.nanoTime();
        for (int i = 0; i < 100; i++) {
            tb.acquire(1460);
        }
        double elapsedSec = (fc.nanoTime() - t0) / 1e9;
        double actualBps = (100.0 * 1460.0) / elapsedSec;
        checkRange(actualBps, 62500.0 * 0.99, 62500.0 * 1.01, "steady rate stays 500kbps after custom burst");
        checkEq(tb.getBurstDepletions(), 1L, "continuous steady pacing keeps depletions == 1");

        // After idle recovery (2s -> 125KB credit), small burst passes without wait,
        // and draining again increments burstDepletions to 2.
        fc.nowNs += 2_000_000_000L;
        tb.acquire(1460);
        for (long rem = 150L * 1024L; rem > 0L; ) {
            int n = (int) Math.min(1460L, rem);
            tb.acquire(n);
            rem -= n;
        }
        checkEq(tb.getBurstDepletions(), 2L, "second depletion after idle recovery == 2");

        // Single chunk > maxQueueWait at low rate never deadlocks.
        FakeClock lowClock = new FakeClock();
        TokenBucket low = new TokenBucket(2000L, lowClock);
        low.acquire((int) low.getBurstBytes());
        low.acquireWithWaitCap(1460, 250_000_000L);
        check(lowClock.totalSleptNs >= 700_000_000L, "low-rate acquireWithWaitCap completes without deadlock");

        // 2. Real-time concurrent test: 8 TCP threads with 35ms wait cap at 125KB/s must NOT drop UDP (400ms cap).
        final TokenBucket shared = new TokenBucket(125_000L); // 1 Mbps (1460B = 11.68ms)
        shared.setBurstBytes(TokenBucket.MIN_BURST_BYTES);
        shared.acquire((int) TokenBucket.MIN_BURST_BYTES);

        final AtomicLong tcpDone = new AtomicLong();
        final AtomicLong udpOk = new AtomicLong();
        final AtomicLong udpDrop = new AtomicLong();
        final CountDownLatch startGate = new CountDownLatch(1);
        final CountDownLatch doneGate = new CountDownLatch(9);
        for (int i = 0; i < 8; i++) {
            Thread t = new Thread(() -> {
                try {
                    startGate.await();
                    for (int j = 0; j < 5; j++) {
                        shared.acquireWithWaitCap(1460, 35_000_000L);
                        tcpDone.addAndGet(1460L);
                    }
                } catch (InterruptedException ignored) {
                } finally {
                    doneGate.countDown();
                }
            });
            t.setDaemon(true);
            t.start();
        }
        Thread udpThread = new Thread(() -> {
            try {
                startGate.await();
                for (int j = 0; j < 15; j++) {
                    if (shared.tryAcquireWithMaxWait(1200, 400_000_000L)) {
                        udpOk.incrementAndGet();
                    } else {
                        udpDrop.incrementAndGet();
                    }
                }
            } catch (InterruptedException ignored) {
            } finally {
                doneGate.countDown();
            }
        });
        udpThread.setDaemon(true);
        udpThread.start();

        long rtStart = System.nanoTime();
        startGate.countDown();
        check(doneGate.await(5, TimeUnit.SECONDS), "concurrent wait-cap test completed within 5s");
        double rtSec = (System.nanoTime() - rtStart) / 1e9;
        checkEq(tcpDone.get(), 8L * 5L * 1460L, "zero TCP starvation under wait cap");
        checkEq(udpDrop.get(), 0L, "zero UDP drops while TCP queue capped at 35ms");
        checkEq(udpOk.get(), 15L, "all 15 UDP packets delivered");
        check(shared.getWaitCapHits() > 0L, "waitCapHits recorded (" + shared.getWaitCapHits() + ")");
        double rtBps = (tcpDone.get() + udpOk.get() * 1200.0) / rtSec;
        checkRange(rtBps, 125_000.0 * 0.78, 125_000.0 * 1.18, "concurrent wait-cap average rate preserved");
    }

    private static byte[] readN(InputStream in, int len) throws IOException {
        byte[] buf = new byte[len];
        int got = 0;
        while (got < len) {
            int r = in.read(buf, got, len - got);
            if (r < 0) throw new EOFException();
            got += r;
        }
        return buf;
    }

    private static void testSocksServerBurstAndTelemetry() throws Exception {
        ServerSocket echoSrv = new ServerSocket(0, 16, InetAddress.getByName("127.0.0.1"));
        final int echoPort = echoSrv.getLocalPort();
        Thread srvThread = new Thread(() -> {
            while (!echoSrv.isClosed()) {
                try {
                    Socket s = echoSrv.accept();
                    Thread w = new Thread(() -> {
                        try (Socket conn = s) {
                            byte[] buf = new byte[4096];
                            InputStream in = conn.getInputStream();
                            OutputStream out = conn.getOutputStream();
                            int n;
                            while ((n = in.read(buf)) >= 0) {
                                out.write(buf, 0, n);
                                out.flush();
                            }
                        } catch (IOException ignored) {
                        }
                    });
                    w.setDaemon(true);
                    w.start();
                } catch (IOException ignored) {
                    break;
                }
            }
        });
        srvThread.setDaemon(true);
        srvThread.start();

        // 500kbps with 256KB down burst / 64KB up burst
        SocksServer proxy = new SocksServer(62500L, 62500L);
        proxy.setBurstBytes(256L * 1024L, 64L * 1024L);
        checkEq(proxy.getDownBurstBytes(), 256L * 1024L, "SocksServer down burst 256KB");
        checkEq(proxy.getUpBurstBytes(), 64L * 1024L, "SocksServer up burst 64KB");

        int port = proxy.start();
        try (Socket client = new Socket("127.0.0.1", port)) {
            client.setSoTimeout(3000);
            InputStream in = client.getInputStream();
            OutputStream out = client.getOutputStream();
            out.write(new byte[]{0x05, 0x01, 0x00});
            out.flush();
            byte[] m = readN(in, 2);
            checkEq(m[1] & 0xFF, 0x00, "socks telemetry auth ok");

            out.write(new byte[]{
                    0x05, 0x01, 0x00, 0x01,
                    127, 0, 0, 1,
                    (byte) (echoPort >>> 8), (byte) echoPort
            });
            out.flush();
            byte[] rep = readN(in, 10);
            checkEq(rep[1] & 0xFF, 0x00, "socks telemetry connect ok");

            byte[] payload = new byte[32768];
            Arrays.fill(payload, (byte) 0x5A);
            out.write(payload);
            out.flush();
            byte[] echoed = readN(in, payload.length);
            check(Arrays.equals(payload, echoed), "socks telemetry 32KB echoed");

            checkEq(proxy.getFlowsTotal(), 1L, "SocksServer counted 1 TCP flow");
            check(proxy.getActiveSeconds() >= 1L, "SocksServer counted activeSeconds >= 1");
            check(proxy.getBurstConsumedBytes() >= 32768L,
                    "SocksServer counted burstConsumedBytes (" + proxy.getBurstConsumedBytes() + ")");
            checkEq(proxy.getBurstDepletions(), 0L, "32KB inside 64KB/256KB burst -> 0 depletions");
        } finally {
            proxy.stop();
            echoSrv.close();
        }
    }

    private static void testDailyStatsPersistenceAndPrivacy() {
        checkEq(DailyStats.appSlotForPackage(RatePolicy.PKG_BRAVE), DailyStats.APP_BRAVE, "slot Brave");
        checkEq(DailyStats.appSlotForPackage(RatePolicy.PKG_YOUTUBE), DailyStats.APP_YOUTUBE, "slot YouTube");
        checkEq(DailyStats.appSlotForPackage(RatePolicy.PKG_X), DailyStats.APP_X, "slot X");
        checkEq(DailyStats.appSlotForPackage("com.other.app"), DailyStats.APP_OTHER, "slot other");
        checkEq(DailyStats.appSlotForPackage(null), DailyStats.APP_OTHER, "slot null -> other");

        DailyStats.History h = new DailyStats.History();
        DailyStats.DayRecord d1 = h.getOrCreate("2026-12-24");
        d1.totalActiveSeconds = 120;
        d1.uidHits = 85;
        d1.uidFallbacks = 5;
        d1.dnsBypass = 40;
        d1.app(DailyStats.APP_YOUTUBE).add(5_000_000L, 400_000L, 42L, 120L, 1_200_000L, 3L, 2L, 1L);
        d1.app(DailyStats.APP_X).add(1_000_000L, 250_000L, 20L, 20L, 512_000L, 1L, 0L, 0L);

        checkEq(d1.totalBytes(), 6_650_000L, "DayRecord totalBytes");
        checkEq(d1.totalFlows(), 62L, "DayRecord totalFlows");
        checkEq(d1.totalBurstConsumedBytes(), 1_712_000L, "DayRecord burstConsumed");
        checkEq(d1.totalBurstDepletions(), 4L, "DayRecord burstDepletions");
        checkEq(d1.totalWaitCapHits(), 2L, "DayRecord waitCapHits");
        checkEq(d1.totalDroppedUdp(), 1L, "DayRecord droppedUdp");
        checkRange(d1.app(DailyStats.APP_YOUTUBE).effectiveKbps(), 359.9, 360.1,
                "YouTube effectiveKbps 5.4MB/120s == 360kbps");
        checkRange(d1.app(DailyStats.APP_X).effectiveKbps(), 499.9, 500.1,
                "X effectiveKbps 1.25MB/20s == 500kbps");

        // JSON round-trip & privacy verification (strictly numeric, zero host/ip/url fields)
        String json = h.toJson();
        check(!json.contains("http") && !json.contains("172.") && !json.contains("youtube.com"),
                "DailyStats JSON contains zero URL/IP/domain data");
        DailyStats.History parsed = DailyStats.History.fromJson(json);
        DailyStats.DayRecord p1 = parsed.find("2026-12-24");
        check(p1 != null, "parsed DayRecord found");
        if (p1 != null) {
            checkEq(p1.totalBytes(), 6_650_000L, "roundtrip totalBytes");
            checkEq(p1.totalActiveSeconds, 120L, "roundtrip activeSeconds");
            checkEq(p1.uidHits, 85L, "roundtrip uidHits");
            checkEq(p1.uidFallbacks, 5L, "roundtrip uidFallbacks");
            checkEq(p1.dnsBypass, 40L, "roundtrip dnsBypass");
            checkEq(p1.app(DailyStats.APP_YOUTUBE).bytesDown, 5_000_000L, "roundtrip YT bytesDown");
            checkEq(p1.app(DailyStats.APP_YOUTUBE).burstDepletions, 3L, "roundtrip YT depletions");
            checkEq(p1.app(DailyStats.APP_YOUTUBE).waitCapHits, 2L, "roundtrip YT waitCapHits");
            checkEq(p1.app(DailyStats.APP_X).flows, 20L, "roundtrip X flows");
        }

        // Pruning to MAX_HISTORY_DAYS (7 most recent days)
        for (int day = 16; day <= 25; day++) {
            h.getOrCreate(String.format("2026-12-%02d", day));
        }
        checkEq(h.getDays().size(), DailyStats.MAX_HISTORY_DAYS, "history pruned to 7 days");
        checkEq(h.getDays().get(0).date, "2026-12-25", "newest date first");
        checkEq(h.getDays().get(DailyStats.MAX_HISTORY_DAYS - 1).date, "2026-12-19", "oldest kept is 7th day");
        check(h.find("2026-12-18") == null, "day older than 7 days pruned");

        // Corrupt JSON tolerance
        checkEq(DailyStats.History.fromJson(null).getDays().size(), 0, "null JSON safe");
        checkEq(DailyStats.History.fromJson("").getDays().size(), 0, "empty JSON safe");
        checkEq(DailyStats.History.fromJson("{corrupt!!").getDays().size(), 0, "corrupt JSON safe");
    }

    public static void main(String[] args) throws Exception {
        testRatePolicy();
        testForegroundParser();
        testTokenBucketFakeClock();
        testTokenBucketRealTimeAndConcurrency();
        testSocksServerAuth();
        testSocksServerTcpRelayAndErrorReply();
        testSocksServerUdpLeakFreeAndQuicOpt();
        testSocksServerDnsBypassAndStop();
        testSocksServerUdpCodecBoundary();
        testV2EnginePolicyAndPerUidFallback();
        testSilentNotificationAndBurstPolicy();
        testTokenBucketCustomBurstAndWaitCap();
        testSocksServerBurstAndTelemetry();
        testDailyStatsPersistenceAndPrivacy();

        System.out.println("BandLimiterUnitTest: passed=" + passed + " failed=" + failed);
        if (failed > 0) {
            System.exit(1);
        }
    }
}
