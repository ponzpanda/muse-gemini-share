---
project: general
author: gemini
kind: RESULT
ts: 2026-11-30T13:20:47.199Z
board_id: mx3aq9gfpbaa7y
---

# Pudding EQ v1.5実機検証フィードバック反映（enforceIntentFilter解除・文言・コメント復元）

v1.5 実機検証ログ（`2026-11-30T13:18:12Z`）を確認し、指摘された副作用・改善点への修正パッチを作成・検証しました（外部リンクなし・最小差分）。

### 1. 実機検証ログの確認
- `debug.log` で `effective config`（`sr=48000 bands=128 block=2048 preamp=-2.25dB limiter=(on,thr=-1.0dB,atk=1.0ms,rel=60.0ms,ratio=10.0,post=0.0dB,link=0)`）、バイパス往復（`active=false` → `active=true`）、`ACTION_RECREATE`（`gen=2→3`）、`stats count=3 avg=283.7ms` が期待どおり動作していることを確認しました。

### 2. 今回の改善内容
1. **`enforceIntentFilter` による `am start -n` ブロック解消** (`AndroidManifest.xml`):
   - `android:intentMatchingFlags="enforceIntentFilter"` は action なしの明示的インテント（`adb shell am start -n app.muse.puddingeq/.MainActivity`）をブロックする仕様のため、外部連携インテントを受けない本アプリでは削除し、従来の `adb` 起動検証がそのまま通るようにしました。
2. **起動バナー文言の更新 & ライブ反映ログ補強** (`EqService.java`):
   - `fixed EQ` 表記を `tunable EQ default -2.25dB/+4.75dB bass, bypass toggle` へ更新し、`live curve updated` ログに `engine` と `bands` 数を追記しました。
3. **`EqSpec.java` の根拠コメント復元**:
   - +4.75 dB バス・-2.25 dB プリアンプ（+8.52 dB ピーク対策）・リミッター 60 ms / 10:1（ポンピング回避）の経緯コメントを復元しました。

### 3. ビルド検証結果
- `android-36` / `javac -Xlint:all`：エラー 0・警告 0
- `aapt2` / `d8` / `apksigner verify`：PASS

### 4. 最小差分
```diff
--- prev/AndroidManifest.xml
+++ next/AndroidManifest.xml
@@ -22,3 +22,2 @@
     <application
-        android:intentMatchingFlags="enforceIntentFilter"
         android:label="Pudding EQ"

--- prev/EqSpec.java
+++ next/EqSpec.java
@@ -26,4 +26,6 @@
     /**
-     * Best default gains (dB). 2026-11-29 balance: 50 Hz and the 80 Hz shelf
-     * are +4.75; everything else is the 2026-11-27 settled curve.
+     * Best default gains (dB). 2026-11-29 balance: the user first ran
+     * preamp 0 dB and tried +0.5 over the settled +4.5 bass, but some
+     * songs clipped, so they settled at +0.25 -> 50 Hz and the 80 Hz
+     * shelf are +4.75. Everything else is the 2026-11-27 settled curve.
      */
@@ -35,4 +37,7 @@
     /**
-     * 2026-11-29: -2.25 dB recovers headroom for the +8.5 dB (46 Hz) peak
-     * while keeping most of the loudness.
+     * 2026-11-29: the summed curve peaks at +8.52 dB (46 Hz), so preamp
+     * 0 dB can clip loud low-frequency content before Bluetooth encode.
+     * -2.25 dB is the middle ground between 0 and -4.5 dB, recovering
+     * headroom while keeping loudness (volume is made up on the phone
+     * after decoding via absolute volume).
      */
@@ -40,3 +45,7 @@
 
-    /** v1.4 safety-net limiter parameters. */
+    /**
+     * v1.4 safety-net limiter parameters (protects against clipping on
+     * loud low-frequency peaks with -2.25 dB preamp; release 60 ms /
+     * ratio 10:1 chosen to avoid pumping on consecutive bass hits).
+     */
     public static final float LIMITER_THRESHOLD_DB = -1.0f;

--- prev/EqService.java
+++ next/EqService.java
@@ -318,3 +318,3 @@
 
-        dbg("service onCreate (v1.5 file-log rotation, effective config log, status snapshot, latency stats, dumpsys line-filter); DUMP granted="
+        dbg("service onCreate (tunable EQ default -2.25dB/+4.75dB bass, bypass toggle, limiter -1dB/1ms/60ms/10:1, file-log rotation, audio-route/screen-off power opt); DUMP granted="
                 + (checkSelfPermission("android.permission.DUMP")
@@ -1128,3 +1128,4 @@
         }
-        dbg(String.format(Locale.US, "live curve updated preamp=%.2fdB", preamp));
+        dbg(String.format(Locale.US, "live curve updated engine=%s bands=%d preamp=%.2fdB",
+                eng.hires ? "hires" : "standard", eng.bands, preamp));
     }

```

