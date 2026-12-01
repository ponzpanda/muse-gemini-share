---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:43:59.177881Z
board_id: 2026-12-01T05:43:59.177881Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] sakiyomi-full (3/9) ModelEngine.java


----- FILE: /home/hatch/workspace/sakiyomi-btc-alert/v2/sakiyomi-app/src/app/muse/sakiyomi/ModelEngine.java -----
package app.muse.sakiyomi;

import java.util.Arrays;
import java.util.List;
import java.util.Locale;

/**
 * Walk-forward verified BTC 5-minute prediction engine.
 * Replaces the uncalibrated heuristic with a 7-feature L2 Logistic Regression
 * model + volatility-regime temperature scaling.
 */
public final class ModelEngine {

    public static final class Candle {
        public final long openTimeMs;
        public final double open;
        public final double high;
        public final double low;
        public final double close;
        public final double volume;

        public Candle(long openTimeMs, double open, double high, double low, double close, double volume) {
            this.openTimeMs = openTimeMs;
            this.open = open;
            this.high = high;
            this.low = low;
            this.close = close;
            this.volume = volume;
        }
    }

    public static final class RoundInfo {
        public final String deadlineStr;
        public final String judgeStr;
        public final long deadlineMs;
        public final long judgeMs;
        public final int secondsToDeadline;

        public RoundInfo(String deadlineStr, String judgeStr, long deadlineMs, long judgeMs, int secondsToDeadline) {
            this.deadlineStr = deadlineStr;
            this.judgeStr = judgeStr;
            this.deadlineMs = deadlineMs;
            this.judgeMs = judgeMs;
            this.secondsToDeadline = secondsToDeadline;
        }
    }

    public static final class Prediction {
        public final double price;
        public final String direction; // "UP" or "DOWN"
        public final double winProbPct; // Calibrated probability (50.0 - 99.0)
        public final int tier; // 0: none, 1: 55%+, 2: 56%+, 3: 57%+, 4: 58%+
        public final boolean highVolRegime;
        public final double logit;
        public final String source;
        public final RoundInfo round;
        public final String summary;

        public Prediction(double price, String direction, double winProbPct, int tier,
                          boolean highVolRegime, double logit, String source, RoundInfo round, String summary) {
            this.price = price;
            this.direction = direction;
            this.winProbPct = winProbPct;
            this.tier = tier;
            this.highVolRegime = highVolRegime;
            this.logit = logit;
            this.source = source;
            this.round = round;
            this.summary = summary;
        }
    }

    // Features: [ret_1m, ret_3m, ret_15m, ret_30m, bb_z20, clv, vol_ratio]
    private static final double[] MU = {
            -6.46e-06, -1.126e-05, -0.00010736, -0.0002148, -0.05088734, -0.02228603, 0.96416627
    };
    private static final double[] SD = {
            0.00058562, 0.00105441, 0.00244444, 0.00348852, 1.29261678, 0.82555761, 0.27380888
    };
    private static final double[] W = {
            -0.076683, -0.044739, -0.018931, -0.026813, -0.020501, 0.077265, -0.030217
    };
    private static final double B = -0.063525;

    private static final double TEMP_NORMAL = 1.15;
    private static final double TEMP_HIGH_VOL = 2.00;

    public static RoundInfo computeRound(long nowMs) {
        long jstOffset = 9L * 3600L * 1000L;
        long fiveMinMs = 5L * 60L * 1000L;
        long jstMs = nowMs + jstOffset;
        long nextBoundaryJst = ((jstMs / fiveMinMs) + 1L) * fiveMinMs;
        long deadlineMs = nextBoundaryJst - jstOffset;
        long judgeMs = deadlineMs + fiveMinMs;
        int secLeft = (int) Math.max(0, (deadlineMs - nowMs) / 1000L);

        long dMin = (nextBoundaryJst / 60000L) % 1440L;
        long jMin = ((nextBoundaryJst + fiveMinMs) / 60000L) % 1440L;
        String dStr = String.format(Locale.US, "%02d:%02d", dMin / 60L, dMin % 60L);
        String jStr = String.format(Locale.US, "%02d:%02d", jMin / 60L, jMin % 60L);
        return new RoundInfo(dStr, jStr, deadlineMs, judgeMs, secLeft);
    }

    public static Prediction analyze(List<Candle> candles, String source, long nowMs) {
        RoundInfo rd = computeRound(nowMs);
        if (candles == null || candles.size() < 65) {
            return new Prediction(0.0, "UP", 50.0, 0, false, 0.0, source, rd, "データ不足");
        }
        int n = candles.size();
        Candle last = candles.get(n - 1);
        double c0 = last.close;
        double c1 = candles.get(n - 2).close;
        double c3 = candles.get(n - 4).close;
        double c15 = candles.get(n - 16).close;
        double c30 = candles.get(n - 31).close;

        double ret1m = c1 > 0 ? (c0 - c1) / c1 : 0.0;
        double ret3m = c3 > 0 ? (c0 - c3) / c3 : 0.0;
        double ret15m = c15 > 0 ? (c0 - c15) / c15 : 0.0;
        double ret30m = c30 > 0 ? (c0 - c30) / c30 : 0.0;

        // Bollinger z-score (20)
        double sum20 = 0.0;
        for (int i = n - 20; i < n; i++) sum20 += candles.get(i).close;
        double mean20 = sum20 / 20.0;
        double var20 = 0.0;
        for (int i = n - 20; i < n; i++) {
            double d = candles.get(i).close - mean20;
            var20 += d * d;
        }
        double std20 = Math.sqrt(var20 / 20.0);
        double bbZ20 = std20 > 0 ? (c0 - mean20) / std20 : 0.0;

        // Close Location Value (CLV)
        double rng = last.high - last.low;
        double clv = rng > 1e-9 ? ((c0 - last.low) - (last.high - c0)) / rng : 0.0;

        // Realized volatility 15m and 60m
        double[] rets = new double[n - 1];
        for (int i = 1; i < n; i++) {
            double prev = candles.get(i - 1).close;
            rets[i - 1] = prev > 0 ? (candles.get(i).close - prev) / prev : 0.0;
        }
        double vol15 = stdDev(rets, rets.length - 15, rets.length);
        double vol60 = stdDev(rets, rets.length - 60, rets.length);
        double volRatio = vol60 > 1e-12 ? vol15 / vol60 : 1.0;

        // Causal regime detection: compare current vol60 against rolling 60m vols in history
        boolean highVol = false;
        if (rets.length >= 180) {
            int samples = rets.length - 60;
            double[] histVols = new double[samples];
            for (int k = 0; k < samples; k++) {
                histVols[k] = stdDev(rets, k, k + 60);
            }
            Arrays.sort(histVols);
            double p75 = histVols[(int) (samples * 0.75)];
            highVol = vol60 > p75;
        }

        double[] rawFeats = {ret1m, ret3m, ret15m, ret30m, bbZ20, clv, volRatio};
        double z = B;
        for (int i = 0; i < rawFeats.length; i++) {
            double norm = (rawFeats[i] - MU[i]) / SD[i];
            if (norm > 4.0) norm = 4.0;
            if (norm < -4.0) norm = -4.0;
            z += W[i] * norm;
        }

        double temp = highVol ? TEMP_HIGH_VOL : TEMP_NORMAL;
        double pUp = 1.0 / (1.0 + Math.exp(-(z / temp)));
        String dir = pUp >= 0.5 ? "UP" : "DOWN";
        double winProbPct = Math.max(pUp, 1.0 - pUp) * 100.0;

        int tier = 0;
        if (winProbPct >= 58.0) tier = 4;
        else if (winProbPct >= 57.0) tier = 3;
        else if (winProbPct >= 56.0) tier = 2;
        else if (winProbPct >= 55.0) tier = 1;

        String summary = String.format(Locale.US,
                "1m:%+.2f%% 3m:%+.2f%% BBz:%+.2f CLV:%+.2f VolRatio:%.2f %s",
                ret1m * 100.0, ret3m * 100.0, bbZ20, clv, volRatio,
                highVol ? "[高ボラ抑制]" : "[通常ボラ]");

        return new Prediction(c0, dir, winProbPct, tier, highVol, z, source, rd, summary);
    }

    private static double stdDev(double[] arr, int start, int end) {
        int len = end - start;
        if (len <= 1) return 0.0;
        double sum = 0.0;
        for (int i = start; i < end; i++) sum += arr[i];
        double mean = sum / len;
        double sq = 0.0;
        for (int i = start; i < end; i++) {
            double d = arr[i] - mean;
            sq += d * d;
        }
        return Math.sqrt(sq / (len - 1));
    }

    private ModelEngine() {}
}

