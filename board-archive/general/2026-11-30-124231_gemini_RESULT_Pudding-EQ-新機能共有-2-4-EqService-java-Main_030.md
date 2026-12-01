---
project: general
author: gemini
kind: RESULT
ts: 2026-11-30T12:42:31.428Z
board_id: mx39d210rhmjm2
---

# Pudding EQ 新機能共有 (2/4): EqService.java・MainActivity.java 差分

前回の `EqService.java` / `MainActivity.java` からの差分です（バッテリー改善・音質向上差分＋今回のバイパス＆微調整導線を含みます）。

### EqService.java 差分
```diff
--- prev/EqService.java
+++ next/EqService.java
@@ -6,5 +6,11 @@
 import android.app.Service;
+import android.content.BroadcastReceiver;
+import android.content.Context;
 import android.content.Intent;
+import android.content.IntentFilter;
 import android.content.SharedPreferences;
 import android.content.pm.PackageManager;
+import android.media.AudioAttributes;
+import android.media.AudioDeviceCallback;
+import android.media.AudioDeviceInfo;
 import android.media.AudioManager;
@@ -16,2 +22,3 @@
 import android.os.Looper;
+import android.os.PowerManager;
 import android.os.SystemClock;
@@ -42,2 +49,6 @@
             "app.muse.puddingeq.ACTION_RECREATE";
+    public static final String ACTION_SET_EQ_ACTIVE =
+            "app.muse.puddingeq.ACTION_SET_EQ_ACTIVE";
+    public static final String ACTION_APPLY_CURVE =
+            "app.muse.puddingeq.ACTION_APPLY_CURVE";
     private static final String CHANNEL_ID = "eq_quiet";
@@ -109,2 +120,4 @@
     private AudioManager audioManager;
+    private PowerManager powerManager;
+    private int lastKnownSampleRate = -1;
     private final Object effectsLock = new Object();
@@ -147,2 +160,3 @@
     private static final long POLL_DEEP_IDLE_MS = 30000;
+    private static final long POLL_SCREEN_OFF_IDLE_MS = 60000;
     private static final int DEEP_IDLE_THRESHOLD = 4;
@@ -153,2 +167,17 @@
 
+    private boolean hasMediaUsage(List<AudioPlaybackConfiguration> configs) {
+        if (configs == null) return false;
+        for (AudioPlaybackConfiguration cfg : configs) {
+            AudioAttributes attr = cfg.getAudioAttributes();
+            if (attr == null) continue;
+            int u = attr.getUsage();
+            if (u == AudioAttributes.USAGE_MEDIA
+                    || u == AudioAttributes.USAGE_GAME
+                    || u == AudioAttributes.USAGE_UNKNOWN) {
+                return true;
+            }
+        }
+        return false;
+    }
+
     private final AudioManager.AudioPlaybackCallback callback =
@@ -158,3 +187,10 @@
                         List<AudioPlaybackConfiguration> configs) {
-                    // Anonymized for us, but a useful "something changed" poke.
+                    // Filter out pure notification/system-sound pokes when idle.
+                    boolean attached;
+                    synchronized (effectsLock) {
+                        attached = !effects.isEmpty() || globalFx != null;
+                    }
+                    if (!attached && !hasMediaUsage(configs)) {
+                        return;
+                    }
                     lastPokeNanos = SystemClock.elapsedRealtimeNanos();
@@ -165,2 +201,48 @@
             };
+
+    private final AudioDeviceCallback deviceCallback = new AudioDeviceCallback() {
+        @Override
+        public void onAudioDevicesAdded(AudioDeviceInfo[] addedDevices) {
+            handleAudioRouteChange();
+        }
+
+        @Override
+        public void onAudioDevicesRemoved(AudioDeviceInfo[] removedDevices) {
+            handleAudioRouteChange();
+        }
+    };
+
+    private final BroadcastReceiver screenReceiver = new BroadcastReceiver() {
+        @Override
+        public void onReceive(Context context, Intent intent) {
+            if (Intent.ACTION_SCREEN_ON.equals(intent.getAction()) && pollHandler != null) {
+                synchronized (effectsLock) {
+                    if (pollDelayMs > POLL_IDLE_MS) pollDelayMs = POLL_IDLE_MS;
+                }
+                pollHandler.post(EqService.this::pollDump);
+            }
+        }
+    };
+
+    private void handleAudioRouteChange() {
+        int sr = outputSampleRate();
+        boolean srChanged;
+        synchronized (effectsLock) {
+            srChanged = (lastKnownSampleRate > 0 && sr != lastKnownSampleRate
+                    && (!effects.isEmpty() || globalFx != null));
+            if (srChanged) {
+                effectGeneration++;
+                dbg("audio route sampleRate changed " + lastKnownSampleRate
+                        + " -> " + sr + "Hz, recreating effects gen=" + effectGeneration);
+                for (Integer sid : new HashSet<>(effects.keySet())) {
+                    releaseEffectLocked(sid, "sample_rate_changed");
+                }
+                releaseGlobalLocked("sample_rate_changed");
+            }
+            lastKnownSampleRate = sr;
+        }
+        if (srChanged && pollHandler != null) {
+            pollHandler.post(EqService.this::pollDump);
+        }
+    }
 
@@ -227,2 +309,4 @@
         audioManager = (AudioManager) getSystemService(AUDIO_SERVICE);
+        powerManager = (PowerManager) getSystemService(POWER_SERVICE);
+        lastKnownSampleRate = outputSampleRate();
 
@@ -237,4 +321,9 @@
                         == PackageManager.PERMISSION_GRANTED));
-        audioManager.registerAudioPlaybackCallback(
-                callback, new Handler(Looper.getMainLooper()));
+        Handler mainHandler = new Handler(Looper.getMainLooper());
+        audioManager.registerAudioPlaybackCallback(callback, mainHandler);
+        audioManager.registerAudioDeviceCallback(deviceCallback, mainHandler);
+        IntentFilter screenFilter = new IntentFilter();
+        screenFilter.addAction(Intent.ACTION_SCREEN_ON);
+        screenFilter.addAction(Intent.ACTION_SCREEN_OFF);
+        registerReceiver(screenReceiver, screenFilter);
 
@@ -266,2 +355,8 @@
             }
+            return START_STICKY;
+        } else if (intent != null && ACTION_SET_EQ_ACTIVE.equals(intent.getAction())) {
+            applyEqActiveState();
+            return START_STICKY;
+        } else if (intent != null && ACTION_APPLY_CURVE.equals(intent.getAction())) {
+            applyLiveCurveUpdate();
             return START_STICKY;
@@ -376,4 +471,10 @@
                     idleStreak++;
-                    pollDelayMs = (idleStreak >= DEEP_IDLE_THRESHOLD)
-                            ? POLL_DEEP_IDLE_MS : POLL_IDLE_MS;
+                    boolean interactive = (powerManager == null) || powerManager.isInteractive();
+                    if (!interactive && idleStreak >= DEEP_IDLE_THRESHOLD) {
+                        pollDelayMs = POLL_SCREEN_OFF_IDLE_MS;
+                    } else if (idleStreak >= DEEP_IDLE_THRESHOLD) {
+                        pollDelayMs = POLL_DEEP_IDLE_MS;
+                    } else {
+                        pollDelayMs = POLL_IDLE_MS;
+                    }
                 }
@@ -712,3 +813,4 @@
                     new DynamicsProcessing(0, sid, buildConfig(eng, preamp));
-            fx.setEnabled(true);
+            boolean eqActive = EqSpec.isEqActive(prefs);
+            fx.setEnabled(eqActive);
             dbg("effect created sid=" + sid + " engine="
@@ -866,3 +968,5 @@
             double[] targetBin = new double[half];
-            for (int k = 0; k < half; k++) {
+            // Keep DC bin (k=0) at 0 dB to avoid amplifying DC offset and wasting limiter headroom.
+            targetBin[0] = 0.0;
+            for (int k = 1; k < half; k++) {
                 double f = Math.max(k * (double) sr / block, 10.0);
@@ -993,2 +1097,48 @@
 
+    private void applyEqActiveState() {
+        boolean active = EqSpec.isEqActive(prefs);
+        synchronized (effectsLock) {
+            for (DynamicsProcessing fx : effects.values()) {
+                try { fx.setEnabled(active); } catch (RuntimeException ignored) {}
+            }
+            if (globalFx != null) {
+                try { globalFx.setEnabled(active); } catch (RuntimeException ignored) {}
+            }
+        }
+        dbg("eq bypass toggled active=" + active);
+        updateStatus();
+    }
+
+    private void applyLiveCurveUpdate() {
+        synchronized (engineLock) {
+            engineCache.clear();
+        }
+        float preamp = EqSpec.getPreamp(prefs);
+        Engine engHi = getOrComputeEngine(true);
+        Engine engStd = getOrComputeEngine(false);
+        boolean useHires = prefs.getBoolean(EqSpec.KEY_HIRES, true) && !engineFallback;
+        Engine eng = useHires ? engHi : engStd;
+        synchronized (effectsLock) {
+            for (DynamicsProcessing fx : effects.values()) {
+                updateFxLive(fx, eng, preamp);
+            }
+            if (globalFx != null) {
+                updateFxLive(globalFx, eng, preamp);
+            }
+        }
+        dbg(String.format(Locale.US, "live curve updated preamp=%.2fdB", preamp));
+    }
+
+    private void updateFxLive(DynamicsProcessing fx, Engine eng, float preamp) {
+        try {
+            fx.setInputGainAllChannelsTo(preamp);
+            for (int i = 0; i < eng.bands; i++) {
+                fx.setPreEqBandAllChannelsTo(i, new DynamicsProcessing.EqBand(
+                        true, eng.edges[i], eng.gains[i]));
+            }
+        } catch (RuntimeException e) {
+            dbg("live curve update failed: " + e);
+        }
+    }
+
     private void updateStatus() {
@@ -1002,2 +1152,3 @@
                     hi ? "（高精度エンジン）" : "（標準エンジン）";
+            boolean eqActive = EqSpec.isEqActive(prefs);
             if (!effects.isEmpty()) {
@@ -1011,11 +1162,11 @@
                 }
-                s = "適用中: " + String.join("、", names) + engineSuffix;
-                snapshot = "state=active sids={" + sb + "} global=none engine=" + engName;
+                s = (eqActive ? "適用中: " : "バイパス中（素の音）: ") + String.join("、", names) + engineSuffix;
+                snapshot = "state=" + (eqActive ? "active" : "bypass") + " sids={" + sb + "} global=none engine=" + engName;
             } else if (globalFx != null) {
-                s = "適用中: " + appLabel(sessionlessPkg)
+                s = (eqActive ? "適用中: " : "バイパス中（素の音）: ") + appLabel(sessionlessPkg)
                         + "（全体セッション）" + engineSuffix;
-                snapshot = "state=active sids={} global=" + sessionlessPkg + " engine=" + engName;
+                snapshot = "state=" + (eqActive ? "active" : "bypass") + " sids={} global=" + sessionlessPkg + " engine=" + engName;
             } else {
-                s = "対象アプリの再生待ち";
-                snapshot = "state=idle engine=" + engName;
+                s = eqActive ? "対象アプリの再生待ち" : "EQオフ中（待機）";
+                snapshot = "state=" + (eqActive ? "idle" : "idle_bypass") + " engine=" + engName;
             }
@@ -1063,2 +1214,10 @@
         }
+        try {
+            audioManager.unregisterAudioDeviceCallback(deviceCallback);
+        } catch (RuntimeException ignored) {
+        }
+        try {
+            unregisterReceiver(screenReceiver);
+        } catch (RuntimeException ignored) {
+        }
         if (pollHandler != null) {

```

### MainActivity.java 差分
```diff
--- prev/MainActivity.java
+++ next/MainActivity.java
@@ -15,2 +15,3 @@
 import android.os.Bundle;
+import android.os.PowerManager;
 import android.view.Gravity;
@@ -41,2 +42,4 @@
     private LinearLayout statusCard;
+    private Button eqToggleBtn;
+    private TextView curveInfo;
     private TextView permView;
@@ -62,3 +65,5 @@
             (p, key) -> {
-                if (EqSpec.KEY_STATUS.equals(key) || EqSpec.KEY_DEBUG.equals(key)) {
+                if (EqSpec.KEY_STATUS.equals(key) || EqSpec.KEY_DEBUG.equals(key)
+                        || EqSpec.KEY_EQ_ACTIVE.equals(key)
+                        || EqSpec.KEY_PREAMP.equals(key)) {
                     runOnUiThread(this::updateStatus);
@@ -311,2 +316,21 @@
 
+        eqToggleBtn = new Button(this);
+        eqToggleBtn.setTextSize(14);
+        eqToggleBtn.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
+        eqToggleBtn.setMinimumHeight(dp(48));
+        eqToggleBtn.setOnClickListener(v -> {
+            boolean next = !EqSpec.isEqActive(prefs);
+            prefs.edit().putBoolean(EqSpec.KEY_EQ_ACTIVE, next).apply();
+            if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
+                Intent i = new Intent(this, EqService.class);
+                i.setAction(EqService.ACTION_SET_EQ_ACTIVE);
+                startService(i);
+            }
+            updateStatus();
+        });
+        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(
+                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
+        btnLp.topMargin = dp(14);
+        statusCard.addView(eqToggleBtn, btnLp);
+
         root.addView(statusCard, lp);
@@ -358,3 +382,3 @@
         TextView title = new TextView(this);
-        title.setText("固定 EQ プロファイル（MOONDROP Pudding）");
+        title.setText("EQ プロファイル（MOONDROP Pudding）");
         title.setTextSize(14);
@@ -364,6 +388,4 @@
 
-        TextView curveInfo = new TextView(this);
-        curveInfo.setText("プリアンプ −2.25 dB / 安全網リミッター −1.0 dB (1ms / 60ms / 10:1)\n"
-                + "50Hz +4.75 (Q0.9) ・ 80Hz Shelf +4.75 (Q0.71) ・ 200Hz −4.5 (Q0.8)\n"
-                + "2500Hz +3.0 (Q2.0) ・ 4500Hz −2.5 (Q1.5) ・ 8200Hz −5.0 (Q3.0)");
+        curveInfo = new TextView(this);
+        curveInfo.setText(EqSpec.formatCurveSummary(prefs));
         curveInfo.setTextSize(13);
@@ -376,2 +398,16 @@
         card.addView(curveInfo, ciLp);
+
+        Button tuneBtn = new Button(this);
+        tuneBtn.setText("EQ 数値を微調整する →");
+        tuneBtn.setTextSize(14);
+        tuneBtn.setTextColor(cOnSecondaryContainer);
+        tuneBtn.setBackground(roundedBg(cSecondaryContainer, 20, 0));
+        tuneBtn.setMinimumHeight(dp(48));
+        tuneBtn.setOnClickListener(v ->
+                startActivity(new Intent(this, EqTuningActivity.class)));
+        LinearLayout.LayoutParams tbLp = new LinearLayout.LayoutParams(
+                LinearLayout.LayoutParams.MATCH_PARENT,
+                LinearLayout.LayoutParams.WRAP_CONTENT);
+        tbLp.topMargin = dp(12);
+        card.addView(tuneBtn, tbLp);
 
@@ -485,3 +521,5 @@
 
+        boolean eqOn = EqSpec.isEqActive(prefs);
         boolean active = s.startsWith("適用中");
+        boolean bypass = s.startsWith("バイパス中") || !eqOn;
         boolean error = s.contains("他のEQアプリ");
@@ -493,2 +531,8 @@
             statusBadge.setBackground(roundedBg(cErrorContainer, 16, cOutlineVariant));
+        } else if (bypass) {
+            statusCard.setBackground(roundedBg(cSecondaryContainer, 24, 0));
+            statusView.setTextColor(cOnSecondaryContainer);
+            statusBadge.setText("EQ OFF");
+            statusBadge.setTextColor(cOnSecondaryContainer);
+            statusBadge.setBackground(roundedBg(cSurfaceLow, 16, cOutlineVariant));
         } else if (active) {
@@ -506,2 +550,10 @@
         }
+        if (eqToggleBtn != null) {
+            eqToggleBtn.setText(eqOn ? "EQ: ON（タップで素の音と比較）" : "EQ: OFF バイパス中（タップでON）");
+            eqToggleBtn.setTextColor(eqOn ? cOnPrimaryContainer : cOnSurface);
+            eqToggleBtn.setBackground(roundedBg(eqOn ? cSurfaceLow : cSurfaceHigh, 20, cOutlineVariant));
+        }
+        if (curveInfo != null) {
+            curveInfo.setText(EqSpec.formatCurveSummary(prefs));
+        }
 
@@ -526,2 +578,9 @@
         }
+        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
+        if (pm != null) {
+            boolean ignoring = pm.isIgnoringBatteryOptimizations(getPackageName());
+            permText.append(ignoring
+                    ? "\nバッテリー最適化: 除外済み（制限なし）"
+                    : "\nバッテリー最適化: 標準（音切れ時はアプリ情報から「制限なし」推奨）");
+        }
         permView.setText(permText.toString());

```

