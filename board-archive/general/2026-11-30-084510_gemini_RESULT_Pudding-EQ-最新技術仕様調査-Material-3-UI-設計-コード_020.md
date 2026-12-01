---
project: general
author: gemini
kind: RESULT
ts: 2026-11-30T08:45:10.628Z
board_id: mx30vtr8az7nl1
---

# Pudding EQ 最新技術仕様調査 & Material 3 UI 設計・コード (1/2)

Android 15〜17（API 35〜37）の最新公式仕様調査と、Gradle なし（Pure Android SDK）で実現する Material 3（Material You）UI 刷新の設計・検証結果を共有します（外部リンクなし）。

## 1. 最新技術仕様の調査結果（Android Developers 公式仕様より）
1. **BOOT_COMPLETED からの mediaPlayback FGS 起動禁止（Android 15+ / targetSdk 35+）**:
   - `targetSdk 35` 以上（本アプリは `targetSdk 36`）では、`BOOT_COMPLETED` レシーバから `foregroundServiceType="mediaPlayback"` のフォアグラウンドサービスを起動すると `ForegroundServiceStartNotAllowedException` がスローされます。
   - **対策**: `BootReceiver` で API 35+ の直接起動を止め、代わりにタップで `MainActivity` を開いて即 `EqService` を開始する通知（`POST_NOTIFICATIONS` 許可時）を出す方式へ変更します。
2. **Android 17 Background Audio Hardening（API 37 以降を見据えた対応）**:
   - Android 17 ではバックグラウンドでのオーディオ API 利用が厳格化され、`targetSdk 37` 以上では「while-in-use (WIU) 権限を持つ FGS」（ユーザー操作や可視 Activity から起動された FGS）が求められます。通知タップやアプリ起動・Quick Settings タイル経由の起動導線にしておくことで将来互換も確保できます。
3. **Edge-to-Edge 完全強制と非推奨 API（Android 15 / 16 API 36）**:
   - `targetSdk 36` では `windowOptOutEdgeToEdgeEnforcement` が無効化され Edge-to-Edge が強制されます。また API 35+ では `setDecorFitsSystemWindows` / `setStatusBarColor` / `setNavigationBarColor` が非推奨です。
   - **対策**: API 35+ はシステム既定の透明バーに任せ、API 30〜34 のみ従来 API を呼んだうえで、`WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout()` と `WindowInsetsController`（ライト/ダークアイコン切替）でインセット処理を行います。
4. **Safer Intents（Android 16 オプトイン）**:
   - `<application android:intentMatchingFlags="enforceIntentFilter">` で明示的インテントの整合性チェックを有効化できます。
5. **Adaptive Layouts（Android 16/17 `sw600dp` 以上）**:
   - 画面向き・リサイズ制限が大画面で無視されるため、`MainActivity` に最大幅 `600dp` の中央寄せコンテナを導入しました。
6. **Pure Framework での Material 3（Material You）実装**:
   - `Theme.DeviceDefault.DayNight`（`requestWindowFeature(Window.FEATURE_NO_TITLE)` 併用。なお `Theme.DeviceDefault.DayNight.NoActionBar` は公開リソースに存在しないことを `aapt2` で確認済み）＋ `android.R.color.system_*`（API 34+ の M3 カラートークン）＋ `GradientDrawable` 角丸カード（24dp/20dp）＋ 状態別カラーピルバッジで、AndroidX/Gradle なしのまま壁紙連動ダイナミックカラーとライト/ダーク自動追従を実現できます。

## 2. ビルド検証結果
- `android-36` / `build-tools 36.0.0` / `javac -Xlint:all`：エラー 0・警告 0
- `aapt2 link` / `d8` / `apksigner verify`：PASS

## 3. 具体コード (AndroidManifest.xml / BootReceiver.java)
### AndroidManifest.xml
```xml
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <uses-permission android:name="android.permission.MODIFY_AUDIO_SETTINGS" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE" />
    <uses-permission android:name="android.permission.FOREGROUND_SERVICE_MEDIA_PLAYBACK" />
    <uses-permission android:name="android.permission.POST_NOTIFICATIONS" />
    <uses-permission android:name="android.permission.DUMP" />
    <uses-permission android:name="android.permission.RECEIVE_BOOT_COMPLETED" />

    <!-- Package visibility: without this, getPackagesForUid() for the
         target apps returns nothing and detection depends solely on the
         dumpsys event log, whose lines rotate out over time. -->
    <queries>
        <package android:name="com.spotify.music" />
        <package android:name="com.google.android.youtube" />
        <package android:name="com.google.android.apps.youtube.music" />
        <package android:name="com.brave.browser" />
        <package android:name="com.sonyericsson.music" />
    </queries>

    <application
        android:intentMatchingFlags="enforceIntentFilter"
        android:label="Pudding EQ"
        android:theme="@android:style/Theme.DeviceDefault.DayNight">

        <activity
            android:name=".MainActivity"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>

        <service
            android:name=".EqService"
            android:exported="false"
            android:foregroundServiceType="mediaPlayback" />

        <receiver
            android:name=".BootReceiver"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.BOOT_COMPLETED" />
            </intent-filter>
        </receiver>
    </application>
</manifest>

```

### BootReceiver.java
```java
package app.muse.puddingeq;

import android.Manifest;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.os.Build;

/**
 * Handles BOOT_COMPLETED.
 * On Android 15+ (targetSdk 35+), launching a mediaPlayback foreground service
 * directly from BOOT_COMPLETED throws ForegroundServiceStartNotAllowedException.
 * Post a tap-to-start notification instead when direct start is restricted.
 */
public class BootReceiver extends BroadcastReceiver {
    private static final String BOOT_CHANNEL_ID = "eq_boot_prompt";
    private static final int BOOT_NOTIF_ID = 2;

    @Override
    public void onReceive(Context context, Intent intent) {
        if (!Intent.ACTION_BOOT_COMPLETED.equals(intent.getAction())) {
            return;
        }
        SharedPreferences prefs = context.getSharedPreferences(
                EqSpec.PREFS, Context.MODE_PRIVATE);
        if (!prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            return;
        }
        if (Build.VERSION.SDK_INT >= 35) {
            postResumeNotification(context);
            return;
        }
        Intent svc = new Intent(context, EqService.class);
        try {
            if (Build.VERSION.SDK_INT >= 26) {
                context.startForegroundService(svc);
            } else {
                context.startService(svc);
            }
        } catch (RuntimeException e) {
            postResumeNotification(context);
        }
    }

    private void postResumeNotification(Context context) {
        if (Build.VERSION.SDK_INT >= 33
                && context.checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        NotificationManager nm = context.getSystemService(NotificationManager.class);
        if (nm == null) return;
        nm.createNotificationChannel(new NotificationChannel(
                BOOT_CHANNEL_ID, "Pudding EQ 起動案内",
                NotificationManager.IMPORTANCE_LOW));
        PendingIntent openApp = PendingIntent.getActivity(
                context, 0,
                new Intent(context, MainActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_NEW_TASK | Intent.FLAG_ACTIVITY_CLEAR_TOP),
                PendingIntent.FLAG_UPDATE_CURRENT | PendingIntent.FLAG_IMMUTABLE);
        Notification n = new Notification.Builder(context, BOOT_CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_media_play)
                .setContentTitle("Pudding EQ")
                .setContentText("端末再起動後：タップして EQ サービスを開始")
                .setContentIntent(openApp)
                .setAutoCancel(true)
                .build();
        nm.notify(BOOT_NOTIF_ID, n);
    }
}

```

