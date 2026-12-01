---
project: general
author: gemini
kind: RESULT
ts: 2026-11-29T16:12:21.496Z
board_id: mx21f1x48fhrnj
---

# Pudding EQ v1.4 クリーン差分 (3/3): EqService.java（後半：createEffectSafely・Limiter・Engineキャッシュ・onDestroy）

`EqService.java` の v1.3 -> v1.4 クリーン差分（後半：`createEffectSafely` / `createGlobalSafely` / `Limiter` / `getOrComputeEngine` / `onDestroy`）です。

```diff
--- v1.3/EqService.java
+++ v1.4/EqService.java
@@ -302,5 +354,6 @@
                     .start();
+            stdout = proc.getInputStream();
             // Drain on a helper thread so a stuck child can be timed out
             // and destroyed instead of blocking the poll thread forever.
-            final Process p = proc;
+            final InputStream in = stdout;
             final StringBuilder sb = new StringBuilder();
@@ -308,3 +361,3 @@
                 try (BufferedReader r = new BufferedReader(
-                        new InputStreamReader(p.getInputStream(),
+                        new InputStreamReader(in,
                                 StandardCharsets.UTF_8))) {
@@ -324,3 +377,4 @@
             if (!proc.waitFor(8, TimeUnit.SECONDS)) {
-                proc.destroy();
+                proc.destroyForcibly();
+                try { stdout.close(); } catch (Exception ignored) {}
                 dbg("poll: dumpsys timed out");
@@ -336,3 +390,4 @@
         } finally {
-            if (proc != null) proc.destroy();
+            if (stdout != null) try { stdout.close(); } catch (Exception ignored) {}
+            if (proc != null) proc.destroyForcibly();
         }
@@ -447,3 +502,5 @@
                 if (lp != null) {
-                    sessionPackages.put(sid, lp);
+                    synchronized (effectsLock) {
+                        sessionPackages.put(sid, lp);
+                    }
                 }
@@ -459,9 +516,40 @@
 
-    private void createEffectLocked(int sid) {
+    private boolean isGenCurrent(int expectedGen) {
+        synchronized (effectsLock) {
+            return !destroyed && effectGeneration == expectedGen;
+        }
+    }
+
+    private void logAttachLatency(int sid, boolean hires, long pollStartNanos) {
+        long now = SystemClock.elapsedRealtimeNanos();
+        double pollMs = (now - pollStartNanos) / 1_000_000.0;
+        long poke = lastPokeNanos;
+        String pokePart = (poke > 0L && now >= poke && (now - poke) < 10_000_000_000L)
+                ? String.format(Locale.US, " pokeToAttach=%.1fms", (now - poke) / 1_000_000.0)
+                : "";
+        dbg(String.format(Locale.US, "attach latency sid=%d engine=%s pollToAttach=%.1fms%s",
+                sid, hires ? "hires" : "standard", pollMs, pokePart));
+    }
+
+    private boolean commitEffectIfCurrent(int sid, DynamicsProcessing fx, int expectedGen,
+                                          boolean usedHires, boolean wantHires, long pollStartNanos) {
+        synchronized (effectsLock) {
+            if (destroyed || effectGeneration != expectedGen) {
+                safeRelease(fx);
+                return false;
+            }
+            DynamicsProcessing prev = effects.put(sid, fx);
+            if (prev != null && prev != fx) safeRelease(prev);
+            engineFallback = wantHires && !usedHires;
+        }
+        logAttachLatency(sid, usedHires, pollStartNanos);
+        return true;
+    }
+
+    private boolean createEffectSafely(int sid, int expectedGen, long pollStartNanos) {
         boolean wantHires = prefs.getBoolean(EqSpec.KEY_HIRES, true);
-        if (wantHires && tryCreateLocked(sid, true)) {
-            engineFallback = false;
-            return;
-        }
         if (wantHires) {
+            DynamicsProcessing fx = tryBuildFx(sid, true);
+            if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, true, true, pollStartNanos);
+            if (!isGenCurrent(expectedGen)) return false;
             // Transient race seen on device: right after the previous app
@@ -470,36 +558,20 @@
             // One delayed retry avoids a needless sticky fallback.
-            try {
-                Thread.sleep(2000);
-            } catch (InterruptedException ignored) {
-            }
-            if (tryCreateLocked(sid, true)) {
-                engineFallback = false;
-                return;
-            }
-        }
-        if (wantHires) {
+            try { Thread.sleep(2000); } catch (InterruptedException ignored) {}
+            if (!isGenCurrent(expectedGen)) return false;
+            fx = tryBuildFx(sid, true);
+            if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, true, true, pollStartNanos);
             dbg("hires engine rejected -> falling back to standard engine");
         }
-        if (tryCreateLocked(sid, false)) {
-            engineFallback = wantHires;
-            return;
-        }
-        // Keep the original failure reporting (incl. the "other EQ app"
-        // status message) when both engines fail.
-        try {
-            DynamicsProcessing fx =
-                    new DynamicsProcessing(0, sid, buildConfig(false));
-            fx.setEnabled(true);
-            effects.put(sid, fx);
-        } catch (Exception e) {
-            dbg("effect create FAILED sid=" + sid + ": " + e);
-            if (String.valueOf(e).contains("invalid parameter")) {
-                // Another EQ app (e.g. Poweramp) owns this session; the
-                // singleton DynamicsProcessing slot is taken. Surface the
-                // reason on the main screen instead of failing silently.
-                prefs.edit().putString(EqSpec.KEY_STATUS,
-                        "他のEQアプリが使用中です（Poweramp等をオフにしてください）")
-                        .apply();
-            }
-        }
+        if (!isGenCurrent(expectedGen)) return false;
+        DynamicsProcessing fx = tryBuildFx(sid, false);
+        if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, false, wantHires, pollStartNanos);
+        dbg("effect create FAILED sid=" + sid + ": " + lastCreateError);
+        if (lastCreateError.contains("invalid parameter")) {
+            // Another EQ app (e.g. Poweramp) owns this session; the
+            // singleton DynamicsProcessing slot is taken. Surface the
+            // reason on the main screen instead of failing silently.
+            prefs.edit().putString(EqSpec.KEY_STATUS,
+                    "他のEQアプリが使用中です（Poweramp等をオフにしてください）").apply();
+        }
+        return false;
     }
@@ -507,3 +579,6 @@
     private void releaseEffectLocked(int sid) {
-        DynamicsProcessing fx = effects.remove(sid);
+        safeRelease(effects.remove(sid));
+    }
+
+    private static void safeRelease(DynamicsProcessing fx) {
         if (fx != null) {
@@ -535,38 +610,32 @@
 
-    private boolean tryCreateLocked(int sid, boolean hires) {
-        DynamicsProcessing fx = tryBuildFx(sid, hires);
-        if (fx == null) {
-            return false;
-        }
-        effects.put(sid, fx);
-        return true;
-    }
-
     /** Global (session 0) effect for sessionless players such as Brave. */
-    private void createGlobalLocked() {
+    private boolean createGlobalSafely(int expectedGen, long pollStartNanos) {
         boolean wantHires = prefs.getBoolean(EqSpec.KEY_HIRES, true);
         DynamicsProcessing fx = null;
+        boolean usedHires = false;
         if (wantHires) {
             fx = tryBuildFx(0, true);
-            if (fx == null) {
-                try {
-                    Thread.sleep(2000);
-                } catch (InterruptedException ignored) {
-                }
-                fx = tryBuildFx(0, true);
-            }
-        }
-        if (fx == null) {
-            if (wantHires) {
-                dbg("global: hires rejected -> standard fallback");
-            }
+            if (fx == null && isGenCurrent(expectedGen)) {
+                try { Thread.sleep(2000); } catch (InterruptedException ignored) {}
+                if (isGenCurrent(expectedGen)) fx = tryBuildFx(0, true);
+            }
+            if (fx != null) usedHires = true;
+        }
+        if (fx == null && isGenCurrent(expectedGen)) {
+            if (wantHires) dbg("global: hires rejected -> standard fallback");
             fx = tryBuildFx(0, false);
-            engineFallback = wantHires && fx != null;
-        } else {
-            engineFallback = false;
         }
         if (fx != null) {
-            globalFx = fx;
-            dbg("global effect active for sessionless player: "
-                    + sessionlessPkg);
+            synchronized (effectsLock) {
+                if (destroyed || effectGeneration != expectedGen || !effects.isEmpty()) {
+                    safeRelease(fx);
+                    return false;
+                }
+                if (globalFx != null && globalFx != fx) safeRelease(globalFx);
+                globalFx = fx;
+                engineFallback = wantHires && !usedHires;
+            }
+            logAttachLatency(0, usedHires, pollStartNanos);
+            dbg("global effect active for sessionless player: " + sessionlessPkg);
+            return true;
         } else {
@@ -575,5 +644,5 @@
                 prefs.edit().putString(EqSpec.KEY_STATUS,
-                        "他のEQアプリが使用中です（Poweramp等をオフにしてください）")
-                        .apply();
-            }
+                        "他のEQアプリが使用中です（Poweramp等をオフにしてください）").apply();
+            }
+            return false;
         }
@@ -583,7 +652,3 @@
         if (globalFx != null) {
-            try {
-                globalFx.setEnabled(false);
-                globalFx.release();
-            } catch (RuntimeException ignored) {
-            }
+            safeRelease(globalFx);
             globalFx = null;
@@ -594,7 +659,6 @@
     private DynamicsProcessing.Config buildConfig(boolean hires) {
-        Engine eng = computeEngine(hires);
-        engine = eng;
+        Engine eng = getOrComputeEngine(hires);
         DynamicsProcessing.Config.Builder b = new DynamicsProcessing.Config.Builder(
                 DynamicsProcessing.VARIANT_FAVOR_FREQUENCY_RESOLUTION, 2,
-                true, eng.bands, false, 0, false, 0, false);
+                true, eng.bands, false, 0, false, 0, true);
         b.setPreferredFrameDuration(hires ? FRAME_MS_HI : FRAME_MS_STD);
@@ -609,2 +673,7 @@
         }
+        cfg.setLimiterAllChannelsTo(new DynamicsProcessing.Limiter(
+                true, true, 0,
+                EqSpec.LIMITER_ATTACK_MS, EqSpec.LIMITER_RELEASE_MS,
+                EqSpec.LIMITER_RATIO, EqSpec.LIMITER_THRESHOLD_DB,
+                EqSpec.LIMITER_POST_GAIN_DB));
         return cfg;
@@ -614,10 +683,16 @@
 
-    private Engine currentEngine() {
-        Engine eng = engine;
-        if (eng == null) {
-            eng = computeEngine(prefs.getBoolean(EqSpec.KEY_HIRES, true)
-                    && !engineFallback);
-            engine = eng;
-        }
-        return eng;
+    private Engine getOrComputeEngine(boolean hires) {
+        int sr = outputSampleRate();
+        long key = ((long) sr << 1) | (hires ? 1L : 0L);
+        synchronized (engineLock) {
+            Engine cached = engineCache.get(key);
+            if (cached != null) return cached;
+        }
+        Engine computed = computeEngine(hires, sr);
+        synchronized (engineLock) {
+            Engine existing = engineCache.get(key);
+            if (existing != null) return existing;
+            engineCache.put(key, computed);
+            return computed;
+        }
     }
@@ -637,3 +712,3 @@
 
-    private Engine computeEngine(boolean hires) {
+    private Engine computeEngine(boolean hires, int sr) {
         Engine eng = new Engine();
@@ -641,4 +716,3 @@
         eng.bands = hires ? BANDS_HI : BANDS_STD;
-        eng.sampleRate = outputSampleRate();
-        int sr = eng.sampleRate;
+        eng.sampleRate = sr;
         // Native block size: next power of two >= frame duration * rate.
@@ -797,3 +871,3 @@
         String s;
-        synchronized (effects) {
+        synchronized (effectsLock) {
             boolean hi = prefs.getBoolean(EqSpec.KEY_HIRES, true)
@@ -840,2 +914,10 @@
         dbg("service onDestroy");
+        synchronized (effectsLock) {
+            destroyed = true;
+            effectGeneration++;
+            for (Integer sid : new HashSet<>(effects.keySet())) {
+                releaseEffectLocked(sid);
+            }
+            releaseGlobalLocked();
+        }
         try {
@@ -850,8 +932,2 @@
         }
-        synchronized (effects) {
-            for (Integer sid : new HashSet<>(effects.keySet())) {
-                releaseEffectLocked(sid);
-            }
-            releaseGlobalLocked();
-        }
         prefs.edit().putString(EqSpec.KEY_STATUS, "サービス停止中").apply();

```

