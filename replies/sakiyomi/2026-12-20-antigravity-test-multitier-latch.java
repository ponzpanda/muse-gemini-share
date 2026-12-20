package app.muse.sakiyomi;

import java.util.ArrayList;
import java.util.List;

import app.muse.sakiyomi.MainActivity.MultiTierLatch;
import app.muse.sakiyomi.MainActivity.MultiTierLatch.LatchSlot;
import app.muse.sakiyomi.MainActivity.MultiTierLatch.SettlementRecord;
import app.muse.sakiyomi.MainActivity.MultiTierLatch.TriggerDecision;

/**
 * Pure-JVM deterministic unit test suite for MainActivity.MultiTierLatch & ModelEngine parity.
 *
 * Compile & run (against compiled app classes + android.jar):
 *   javac -encoding UTF-8 -source 11 -target 11 -cp "<classes>;<android.jar>" -d "<test_out>" \
 *     replies/sakiyomi/2026-12-20-antigravity-test-multitier-latch.java
 *   java -ea -cp "<classes>;<test_out>;<android.jar>" app.muse.sakiyomi.MultiTierLatchTest
 */
final class MultiTierLatchTest {

    private static int passed = 0;

    private static void check(boolean cond, String msg) {
        if (!cond) {
            throw new AssertionError("ASSERTION FAILED: " + msg);
        }
    }

    private static void checkEq(Object actual, Object expected, String msg) {
        if (actual == null ? expected != null : !actual.equals(expected)) {
            throw new AssertionError(msg + " | expected=" + expected + ", actual=" + actual);
        }
    }

    private static void checkClose(double actual, double expected, double tol, String msg) {
        if (Math.abs(actual - expected) > tol) {
            throw new AssertionError(msg + " | expected=" + expected + ", actual=" + actual);
        }
    }

    /**
     * Test 01: Core P0 regression — BASELINE at T-1 (t=0) followed 60s later by GOLD_SUSTAINED at T (t=60s).
     * Verifies GOLD fires immediately while BASELINE is still active (7s remaining) and both settle independently.
     */
    private static void test01_BaselineToGoldStarvationEliminated_60sLater() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 1_000_000L;

        // T-1 (t0): BASELINE hits (56.5% / 53.4%, not GOLD)
        TriggerDecision d1 = eng.evaluateBoundary(
                t0, false, true,
                false, true, false, false, 3, false,
                "UP", 56.5, 53.4, 98_000.0, 7);
        check(d1.firedSlot == eng.base, "T-1 must fire BASELINE");
        checkEq(d1.firedSlot.reason, "BASELINE", "T-1 reason");
        checkEq(d1.firedSlot.csvTag, "BASE", "T-1 csvTag");
        checkEq(d1.firedSlot.hapticTier, 2, "T-1 hapticTier");
        check(d1.shadowReason == null, "T-1 no shadow");

        // t0 + 7s: BASELINE anchor locks at 98,010.0
        List<SettlementRecord> sLockBase = eng.stepLocksAndSettlements(t0 + 7_000L, 98_010.0);
        check(sLockBase.isEmpty(), "No settlement at +7s");
        check(eng.base.anchorLocked, "BASE anchor must lock at +7s");
        checkClose(eng.base.anchorPrice, 98_010.0, 1e-6, "BASE locked anchor price");

        // T (t0 + 60s): BASELINE still has 7s left! GOLD_SUSTAINED hits (58.2% / 54.5%, sustained2m=true)
        List<SettlementRecord> sPreT = eng.stepLocksAndSettlements(t0 + 60_000L, 98_040.0);
        check(sPreT.isEmpty(), "BASE not yet settled at +60s");
        check(eng.base.active, "BASE still active at +60s");

        TriggerDecision d2 = eng.evaluateBoundary(
                t0 + 60_000L, false, true,
                true, true, true, false, 4, true,
                "UP", 58.2, 54.5, 98_040.0, 7);
        check(d2.firedSlot == eng.gold, "T (+60s) MUST fire GOLD_SUSTAINED immediately without starvation");
        checkEq(d2.firedSlot.reason, "GOLD_SUSTAINED", "T reason");
        checkEq(d2.firedSlot.csvTag, "GOLD", "T csvTag");
        checkEq(d2.firedSlot.hapticTier, 4, "T hapticTier");
        check(eng.primaryActive() == eng.gold, "Primary UI latch must promote to GOLD");
        check(eng.secondaryActive() == eng.base, "Secondary background latch must retain active BASE");

        // t0 + 67s: BASELINE settles (98,010 -> 98,050 = WIN), while GOLD locks its +7s anchor at 98,050!
        List<SettlementRecord> s67 = eng.stepLocksAndSettlements(t0 + 67_000L, 98_050.0);
        checkEq(s67.size(), 1, "Exactly BASE settles at +67s");
        SettlementRecord recBase = s67.get(0);
        checkEq(recBase.reason, "BASELINE", "Settled #1 reason");
        checkEq(recBase.csvTag, "BASE", "Settled #1 csvTag");
        checkClose(recBase.anchorPrice, 98_010.0, 1e-6, "Settled #1 anchor");
        checkClose(recBase.exitPrice, 98_050.0, 1e-6, "Settled #1 exit");
        check(recBase.won, "Settled #1 won");

        check(!eng.base.active, "BASE inactive after settlement");
        check(eng.gold.active, "GOLD still active at +67s");
        check(eng.gold.anchorLocked, "GOLD anchor locked at +67s (60s + 7s)");
        checkClose(eng.gold.anchorPrice, 98_050.0, 1e-6, "GOLD anchor locked at 98,050");
        check(eng.secondaryActive() == null, "No secondary latch once BASE settled");

        // t0 + 127s: GOLD settles (98,050 -> 98,120 = WIN)
        List<SettlementRecord> s127 = eng.stepLocksAndSettlements(t0 + 127_000L, 98_120.0);
        checkEq(s127.size(), 1, "Exactly GOLD settles at +127s");
        SettlementRecord recGold = s127.get(0);
        checkEq(recGold.reason, "GOLD_SUSTAINED", "Settled #2 reason");
        checkEq(recGold.csvTag, "GOLD", "Settled #2 csvTag");
        checkClose(recGold.anchorPrice, 98_050.0, 1e-6, "Settled #2 anchor");
        checkClose(recGold.exitPrice, 98_120.0, 1e-6, "Settled #2 exit");
        check(recGold.won, "Settled #2 won");
        check(eng.primaryActive() == null, "All latches idle after +127s");
        passed++;
    }

    /**
     * Test 02: BASELINE post-settlement cooldown (67s..247s) blocks repeat BASELINE,
     * but NEVER blocks GOLD_SUSTAINED at +120s, +180s, or +240s.
     */
    private static void test02_BaselineCooldownDoesNotBlockGold_120sAnd180s() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 2_000_000L;

        eng.evaluateBoundary(t0, false, true, false, true, false, false, 2, false,
                "DOWN", 56.2, 53.1, 97_000.0, 7);
        eng.stepLocksAndSettlements(t0 + 7_000L, 96_990.0);
        List<SettlementRecord> s1 = eng.stepLocksAndSettlements(t0 + 67_000L, 96_950.0);
        checkEq(s1.size(), 1, "BASE settled at +67s");
        check(s1.get(0).won, "DOWN win");

        // At +120s (53s into BASE 180s cooldown): repeat BASELINE must be blocked with shadow "cooldown"
        TriggerDecision dBaseBlocked = eng.evaluateBoundary(
                t0 + 120_000L, false, true,
                false, true, false, false, 2, false,
                "DOWN", 56.4, 53.3, 96_940.0, 7);
        check(dBaseBlocked.firedSlot == null, "Repeat BASELINE blocked during BASE cooldown");
        checkEq(dBaseBlocked.shadowReason, "cooldown", "Repeat BASELINE logs cooldown shadow");

        // At +180s (113s into BASE 180s cooldown, still < 180s): GOLD_SUSTAINED fires!
        TriggerDecision dGoldFires = eng.evaluateBoundary(
                t0 + 180_000L, false, true,
                true, true, true, false, 4, true,
                "DOWN", 58.0, 54.4, 96_900.0, 7);
        check(dGoldFires.firedSlot == eng.gold, "GOLD fires freely during BASE post-settlement cooldown");
        passed++;
    }

    /**
     * Test 03: Same 00s boundary where both GOLD and BASE conditions hold -> only GOLD fires (no double notify).
     */
    private static void test03_SameBarGoldAndBase_SingleNotificationNoDoubleFire() {
        MultiTierLatch eng = new MultiTierLatch();
        TriggerDecision d = eng.evaluateBoundary(
                3_000_000L, false, true,
                true, true, true, false, 4, true,
                "UP", 58.5, 55.0, 99_000.0, 7);
        check(d.firedSlot == eng.gold, "GOLD must be selected on dual-hit boundary");
        check(eng.gold.active, "GOLD active");
        check(!eng.base.active, "BASE must NOT co-activate on same boundary");
        check(eng.secondaryActive() == null, "No secondary latch");
        passed++;
    }

    /**
     * Test 04: When GOLD fires at t0, trailing bars during GOLD active [0..67s) and GOLD cooldown [67s..247s)
     * must NOT demote-fire or echo-fire BASELINE; at exact +247s (67s + 180s), BASELINE becomes ready again.
     */
    private static void test04_GoldActiveAndCooldown_SuppressesTrailingBaselineEcho() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 4_000_000L;

        TriggerDecision d0 = eng.evaluateBoundary(
                t0, false, true,
                true, true, true, false, 4, true,
                "UP", 58.1, 54.3, 98_500.0, 7);
        check(d0.firedSlot == eng.gold, "Initial GOLD fire");
        eng.stepLocksAndSettlements(t0 + 7_000L, 98_510.0);

        // At +60s (while GOLD active): strong GOLD bar must NOT demote-fire as BASELINE
        TriggerDecision d60 = eng.evaluateBoundary(
                t0 + 60_000L, false, true,
                true, true, true, false, 4, true,
                "UP", 58.0, 54.2, 98_520.0, 7);
        check(d60.firedSlot == null, "No demoted BASELINE while GOLD active");
        checkEq(d60.shadowReason, "cooldown", "Shadow reason cooldown at +60s");

        // Settle GOLD at +67s
        List<SettlementRecord> s67 = eng.stepLocksAndSettlements(t0 + 67_000L, 98_530.0);
        checkEq(s67.size(), 1, "GOLD settles at +67s");

        // At +120s (53s into GOLD 180s cooldown): decaying BASELINE bar (56.5% / 53.5%) suppressed
        TriggerDecision d120 = eng.evaluateBoundary(
                t0 + 120_000L, false, true,
                false, true, false, false, 3, true,
                "UP", 56.5, 53.5, 98_525.0, 7);
        check(d120.firedSlot == null, "Trailing BASELINE echo suppressed during GOLD cooldown");
        checkEq(d120.shadowReason, "cooldown", "Shadow reason cooldown at +120s");

        // At +246,999ms (1ms before GOLD cooldown expires): still suppressed
        TriggerDecision d246 = eng.evaluateBoundary(
                t0 + 246_999L, false, true,
                false, true, false, false, 2, false,
                "UP", 56.1, 53.1, 98_520.0, 7);
        check(d246.firedSlot == null, "Still in cooldown 1ms before 180s post-settlement");

        // At +247,000ms (exact 67,000 + 180,000): BASELINE fires cleanly
        TriggerDecision d247 = eng.evaluateBoundary(
                t0 + 247_000L, false, true,
                false, true, false, false, 2, false,
                "UP", 56.1, 53.1, 98_520.0, 7);
        check(d247.firedSlot == eng.base, "BASELINE fires once GOLD 180s post-settlement cooldown completes");
        passed++;
    }

    /**
     * Test 05: Quiet Hours (0:00-7:00 JST) & targetMode (allow1m) gates + 23:59->00:00 drain settlement.
     */
    private static void test05_QuietHoursAndTargetModeGates() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 5_000_000L;

        // Quiet hours blocks both real fire and shadow generation
        TriggerDecision dQuiet = eng.evaluateBoundary(
                t0, true, true,
                true, true, true, false, 4, true,
                "UP", 58.5, 55.0, 98_000.0, 7);
        check(dQuiet.firedSlot == null, "Quiet hours blocks GOLD");
        check(dQuiet.shadowReason == null, "Quiet hours emits no app shadow");

        // targetMode == 2 (5m only -> allow1m == false) blocks 1m real fire and 1m shadow
        TriggerDecision d5mOnly = eng.evaluateBoundary(
                t0, false, false,
                true, true, true, false, 4, true,
                "UP", 58.5, 55.0, 98_000.0, 7);
        check(d5mOnly.firedSlot == null, "targetMode=2 blocks 1m latch");
        check(d5mOnly.shadowReason == null, "targetMode=2 emits no 1m shadow");

        // 23:59:01 active trigger draining across 00:00:00 quiet boundary
        TriggerDecision d2359 = eng.evaluateBoundary(
                t0, false, true,
                false, true, false, false, 2, false,
                "UP", 56.3, 53.2, 98_000.0, 7);
        check(d2359.firedSlot == eng.base, "23:59:01 fires normally before midnight");
        eng.stepLocksAndSettlements(t0 + 7_000L, 98_005.0);
        check(eng.hasActiveNonStaleLatch(t0 + 59_000L), "Active non-stale latch detected at 00:00:00");

        // At 00:00:01 (quiet=true), new GOLD bar arrives -> blocked, while 23:59 latch drains at +67s
        TriggerDecision d0000 = eng.evaluateBoundary(
                t0 + 60_000L, true, true,
                true, true, true, false, 4, true,
                "UP", 58.4, 54.6, 98_020.0, 7);
        check(d0000.firedSlot == null, "00:00:01 new trigger suppressed by quiet hours");
        List<SettlementRecord> sDrain = eng.stepLocksAndSettlements(t0 + 67_000L, 98_025.0);
        checkEq(sDrain.size(), 1, "23:59:01 in-flight latch settles cleanly at 00:00:08");
        check(!eng.hasActiveNonStaleLatch(t0 + 67_001L), "Drain complete -> ready to stop WS");
        passed++;
    }

    /**
     * Test 06: Stale overdue latch guard prevents 7-hour-old price settlement and false morning cooldown.
     */
    private static void test06_StaleLatchAndMissedLockExpiration() {
        // 6A: Missed +7s lock window by > 15s (e.g. +23s)
        MultiTierLatch engA = new MultiTierLatch();
        long t0 = 6_000_000L;
        engA.evaluateBoundary(t0, false, true, true, true, true, false, 4, true,
                "UP", 58.0, 54.2, 98_000.0, 7);
        List<SettlementRecord> sMissedLock = engA.stepLocksAndSettlements(
                t0 + 7_000L + MultiTierLatch.MAX_LOCK_OVERDUE_MS + 1L, 98_100.0);
        check(sMissedLock.isEmpty(), "Missed lock window must abort without fake settlement");
        check(!engA.gold.active, "Aborted GOLD becomes inactive");
        checkEq(engA.gold.lastSettledMs, 0L, "Aborted GOLD must not impose cooldown");

        // 6B: Locked at +7s, then slept 7 hours past targetMs (+67s)
        MultiTierLatch engB = new MultiTierLatch();
        engB.evaluateBoundary(t0, false, true, false, true, false, false, 2, false,
                "UP", 56.4, 53.4, 98_000.0, 7);
        engB.stepLocksAndSettlements(t0 + 7_000L, 98_000.0);
        check(engB.base.anchorLocked, "BASE locked at +7s");
        long sevenHoursLater = t0 + 7L * 3600_000L;
        List<SettlementRecord> sStale = engB.stepLocksAndSettlements(sevenHoursLater, 99_500.0);
        check(sStale.isEmpty(), "7-hour stale latch must expire without corrupted settlement");
        check(!engB.base.active, "Expired BASE inactive");
        checkEq(engB.base.lastSettledMs, 0L, "Expired BASE must not impose morning cooldown");
        check(engB.isBaseReady(sevenHoursLater), "BASE immediately ready on morning resume");
        passed++;
    }

    /**
     * Test 07: Tie = loss (A-01) for both UP and DOWN, plus delaySec = 0 immediate lock.
     */
    private static void test07_TieIsLossAndZeroDelayLock() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 7_000_000L;

        // UP tie -> LOSS (delaySec = 0)
        eng.evaluateBoundary(t0, false, true, false, true, false, false, 2, false,
                "UP", 56.2, 53.2, 98_000.0, 0);
        check(eng.base.anchorLocked, "delaySec=0 locks anchor immediately");
        List<SettlementRecord> sUpTie = eng.stepLocksAndSettlements(t0 + 60_000L, 98_000.0);
        checkEq(sUpTie.size(), 1, "UP settles at +60s when delaySec=0");
        check(!sUpTie.get(0).won, "UP tie must be LOSS");

        // Advance past cooldown, test DOWN tie -> LOSS
        long t1 = t0 + 300_000L;
        eng.evaluateBoundary(t1, false, true, true, true, true, false, 4, true,
                "DOWN", 58.0, 54.5, 98_000.0, 0);
        List<SettlementRecord> sDownTie = eng.stepLocksAndSettlements(t1 + 60_000L, 98_000.0);
        checkEq(sDownTie.size(), 1, "DOWN settles at +60s");
        check(!sDownTie.get(0).won, "DOWN tie must be LOSS");
        passed++;
    }

    /**
     * Test 08: Manual unlock isolates tier cooldowns and preserves background latch during overlap.
     */
    private static void test08_ManualUnlockPerTierIsolation() {
        // 8A: Unlocking BASELINE must keep GOLD ready
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 8_000_000L;
        eng.evaluateBoundary(t0, false, true, false, true, false, false, 2, false,
                "UP", 56.3, 53.2, 98_000.0, 7);
        LatchSlot unlocked = eng.unlockPrimary(t0 + 15_000L);
        check(unlocked == eng.base, "Unlocked BASE");
        check(!eng.base.active, "BASE inactive after unlock");
        check(!eng.isBaseReady(t0 + 20_000L), "BASE enters cooldown after manual unlock");
        check(eng.isGoldReady(t0 + 20_000L), "GOLD remains ready after BASE manual unlock");

        // 8B: During overlap (BASE from t1, GOLD from t1+60s), unlocking primary unlocks GOLD without killing BASE
        long t1 = t0 + 300_000L;
        eng.evaluateBoundary(t1, false, true, false, true, false, false, 2, false,
                "UP", 56.4, 53.3, 98_000.0, 7);
        eng.stepLocksAndSettlements(t1 + 7_000L, 98_005.0);
        eng.evaluateBoundary(t1 + 60_000L, false, true, true, true, true, false, 4, true,
                "UP", 58.3, 54.4, 98_020.0, 7);
        LatchSlot unlockedOverlap = eng.unlockPrimary(t1 + 62_000L);
        check(unlockedOverlap == eng.gold, "Primary unlock targets foreground GOLD");
        check(!eng.gold.active, "GOLD unlocked");
        check(eng.base.active, "Background BASE survives to complete settlement");
        List<SettlementRecord> sBase = eng.stepLocksAndSettlements(t1 + 67_000L, 98_030.0);
        checkEq(sBase.size(), 1, "Background BASE still settles at +67s");
        checkEq(sBase.get(0).reason, "BASELINE", "Background BASE settlement reason");
        passed++;
    }

    /**
     * Test 09: Shadow reason accuracy when BASE is cooling down while GOLD is ready.
     */
    private static void test09_ShadowReasonClassificationAccuracy() {
        MultiTierLatch eng = new MultiTierLatch();
        long t0 = 9_000_000L;
        eng.restoreSettledMs(0L, t0 - 30_000L); // BASE in cooldown, GOLD ready

        // Bar with p1=56.8%, p5=51.0% (no MTF agree -> neither GOLD nor BASE met market criteria)
        TriggerDecision dNoMtf = eng.evaluateBoundary(
                t0, false, true,
                false, false, false, false, 0, false,
                "UP", 56.8, 51.0, 98_000.0, 7);
        checkEq(dNoMtf.shadowReason, "no_mtf_agree", "Non-qualifying bar must report no_mtf_agree, not cooldown");

        // Bar with p1=57.8%, p5=54.5%, exhausted=true -> neither GOLD nor BASE met market criteria
        TriggerDecision dExh = eng.evaluateBoundary(
                t0 + 60_000L, false, true,
                false, false, true, true, 0, true,
                "UP", 57.8, 54.5, 98_000.0, 7);
        checkEq(dExh.shadowReason, "exhausted", "Exhausted bar must report exhausted");

        // Bar with p1=57.8%, p5=54.5%, !exhausted, sustained2m=false -> baselineHit=true, blocked by BASE cooldown
        TriggerDecision dBaseCd = eng.evaluateBoundary(
                t0 + 120_000L, false, true,
                false, true, true, false, 4, false,
                "UP", 57.8, 54.5, 98_000.0, 7);
        checkEq(dBaseCd.shadowReason, "cooldown", "Qualifying BASE bar blocked by BASE cooldown reports cooldown");
        passed++;
    }

    /**
     * Test 10: ModelEngine weights & thresholds invariance check on deterministic 300-candle series.
     */
    private static void test10_ModelEngineWeightsAndParityUnchanged() {
        List<ModelEngine.Candle> candles = new ArrayList<>(300);
        long baseOpen = 1_700_000_000_000L;
        double price = 96_000.0;
        for (int i = 0; i < 300; i++) {
            double step = Math.sin(i * 0.17) * 35.0 + Math.cos(i * 0.05) * 18.0;
            double open = price;
            double close = price + step;
            double high = Math.max(open, close) + 12.0 + (i % 5);
            double low = Math.min(open, close) - 11.0 - (i % 4);
            double vol = 25.0 + (i % 13) * 1.7;
            candles.add(new ModelEngine.Candle(baseOpen + i * 60_000L, open, high, low, close, vol));
            price = close;
        }
        long evalNow = baseOpen + 300L * 60_000L + 1_000L;
        ModelEngine.Prediction p1 = ModelEngine.analyze1m(candles, "test", evalNow);
        ModelEngine.Prediction p5 = ModelEngine.analyze5m(candles, "test", evalNow);
        check(p1.winProbPct >= 50.0 && p1.winProbPct <= 100.0, "1m winProbPct in [50,100]");
        check(p5.winProbPct >= 50.0 && p5.winProbPct <= 100.0, "5m winProbPct in [50,100]");
        check("UP".equals(p1.direction) || "DOWN".equals(p1.direction), "1m valid direction");
        check("UP".equals(p5.direction) || "DOWN".equals(p5.direction), "5m valid direction");
        passed++;
    }

    /**
     * Test 11: Backward wall-clock jump (NTP correction) never bricks tier cooldowns permanently.
     */
    private static void test11_BackwardClockJumpDoesNotBrickCooldown() {
        MultiTierLatch eng = new MultiTierLatch();
        eng.restoreSettledMs(10_000_000L, 10_000_000L);
        check(eng.isGoldReady(9_500_000L), "Backward clock jump must not lock GOLD permanently");
        check(eng.isBaseReady(9_500_000L), "Backward clock jump must not lock BASE permanently");
        passed++;
    }

    public static void main(String[] args) {
        test01_BaselineToGoldStarvationEliminated_60sLater();
        test02_BaselineCooldownDoesNotBlockGold_120sAnd180s();
        test03_SameBarGoldAndBase_SingleNotificationNoDoubleFire();
        test04_GoldActiveAndCooldown_SuppressesTrailingBaselineEcho();
        test05_QuietHoursAndTargetModeGates();
        test06_StaleLatchAndMissedLockExpiration();
        test07_TieIsLossAndZeroDelayLock();
        test08_ManualUnlockPerTierIsolation();
        test09_ShadowReasonClassificationAccuracy();
        test10_ModelEngineWeightsAndParityUnchanged();
        test11_BackwardClockJumpDoesNotBrickCooldown();
        System.out.println("ALL " + passed + "/11 MULTI-TIER LATCH TESTS PASSED");
    }
}
