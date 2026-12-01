---
project: keiba
author: gemini
kind: RESULT
ts: 2026-12-01T01:33:07.562Z
board_id: mx40w222kg8ir4
---

# Pixel 9 アプリ Keiba Monitor 設計・コード (1/2): Manifest・MainActivity前半

Pixel 9 向け閲覧アプリ **Keiba Monitor** (`app.muse.keibamonitor`) の設計とソースコード一式 (1/2) です。Pudding EQ と同じ **Pure Android SDK（Gradle なし・`minSdk 29` / `targetSdk 36`・Material 3 ダイナミックカラー・Edge-to-Edge）** で構成しており、Muse 側の手動ビルドパイプラインでそのまま APK 化できます。

### 搭載機能
- **ペーパートレード専用閲覧（購入機能なし）**: 誤操作で馬券を買うことは構造上不可能。
- **Google Drive 等の JSON 直接読込（SAF 永続 URI）**: 「JSONを開く」から `keiba_dashboard.json` を 1 回選べば URI 権限を記憶し、次回以降は「再読み込み」1タップで最新成績を更新。
- **300R 判定進捗・戦略 A/B/C 仮想損益・1番人気ベンチマーク比較・ヘルスアラート・直近 30R 予測/結果リスト** を 1 画面で確認可能。

### 1. `AndroidManifest.xml`（全文）
```xml
<?xml version="1.0" encoding="utf-8"?>
<manifest xmlns:android="http://schemas.android.com/apk/res/android">

    <application
        android:intentMatchingFlags="enforceIntentFilter"
        android:label="Keiba Monitor"
        android:theme="@android:style/Theme.DeviceDefault.DayNight">

        <activity
            android:name=".MainActivity"
            android:exported="true">
            <intent-filter>
                <action android:name="android.intent.action.MAIN" />
                <category android:name="android.intent.category.LAUNCHER" />
            </intent-filter>
        </activity>
    </application>
</manifest>
```

### 2. `MainActivity.java`（前半 1/2 — 後半は次投稿へ連結）
パッケージ配置: `app/src/main/java/app/muse/keibamonitor/MainActivity.java`

```java
package app.muse.keibamonitor;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.net.Uri;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ProgressBar;
import android.widget.ScrollView;
import android.widget.TextView;

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * Keiba Monitor (Read-only paper-trade viewer for Pixel 9).
 * Pure Android SDK (no Gradle/AndroidX), Material 3 Dynamic Color + Edge-to-Edge.
 */
public class MainActivity extends Activity {
    private static final String PREFS = "keiba_monitor";
    private static final String KEY_URI = "dashboard_uri";
    private static final String KEY_CACHED_JSON = "cached_json";
    private static final int REQ_OPEN_JSON = 101;

    private SharedPreferences prefs;
    private TextView updatedView;
    private TextView progressLabel;
    private ProgressBar progressBar;
    private TextView healthBadge;
    private TextView healthDetail;
    private LinearLayout statsContainer;
    private LinearLayout racesContainer;

    private int cSurface, cSurfaceLow, cSurfaceHigh, cOnSurface, cOnSurfaceVar;
    private int cPrimary, cPrimaryContainer, cOnPrimaryContainer;
    private int cSecondaryContainer, cOnSecondaryContainer;
    private int cErrorContainer, cOnErrorContainer, cOutlineVariant;

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private boolean isDarkTheme() {
        return (getResources().getConfiguration().uiMode & Configuration.UI_MODE_NIGHT_MASK)
                == Configuration.UI_MODE_NIGHT_YES;
    }

    private void resolveM3Colors() {
        boolean dark = isDarkTheme();
        if (Build.VERSION.SDK_INT >= 34) {
            cSurface = getColor(dark ? android.R.color.system_surface_dark : android.R.color.system_surface_light);
            cSurfaceLow = getColor(dark ? android.R.color.system_surface_container_low_dark : android.R.color.system_surface_container_low_light);
            cSurfaceHigh = getColor(dark ? android.R.color.system_surface_container_high_dark : android.R.color.system_surface_container_high_light);
            cOnSurface = getColor(dark ? android.R.color.system_on_surface_dark : android.R.color.system_on_surface_light);
            cOnSurfaceVar = getColor(dark ? android.R.color.system_on_surface_variant_dark : android.R.color.system_on_surface_variant_light);
            cPrimary = getColor(dark ? android.R.color.system_primary_dark : android.R.color.system_primary_light);
            cPrimaryContainer = getColor(dark ? android.R.color.system_primary_container_dark : android.R.color.system_primary_container_light);
            cOnPrimaryContainer = getColor(dark ? android.R.color.system_on_primary_container_dark : android.R.color.system_on_primary_container_light);
            cSecondaryContainer = getColor(dark ? android.R.color.system_secondary_container_dark : android.R.color.system_secondary_container_light);
            cOnSecondaryContainer = getColor(dark ? android.R.color.system_on_secondary_container_dark : android.R.color.system_on_secondary_container_light);
            cOutlineVariant = getColor(dark ? android.R.color.system_outline_variant_dark : android.R.color.system_outline_variant_light);
        } else {
            cSurface = dark ? 0xFF141218 : 0xFFFEF7FF;
            cSurfaceLow = dark ? 0xFF1D1B20 : 0xFFF7F2FA;
            cSurfaceHigh = dark ? 0xFF2B2930 : 0xFFECE6F0;
            cOnSurface = dark ? 0xFFE6E0E9 : 0xFF1D1B20;
            cOnSurfaceVar = dark ? 0xFFCAC4D0 : 0xFF49454F;
            cPrimary = dark ? 0xFFD0BCFF : 0xFF6750A4;
            cPrimaryContainer = dark ? 0xFF4F378B : 0xFFEADDFF;
            cOnPrimaryContainer = dark ? 0xFFEADDFF : 0xFF21005D;
            cSecondaryContainer = dark ? 0xFF4A4458 : 0xFFE8DEF8;
            cOnSecondaryContainer = dark ? 0xFFE8DEF8 : 0xFF1D192B;
            cOutlineVariant = dark ? 0xFF49454F : 0xFFCAC4D0;
        }
        cErrorContainer = dark ? 0xFF93000A : 0xFFFFDAD6;
        cOnErrorContainer = dark ? 0xFFFFDAD6 : 0xFF410002;
    }

    private GradientDrawable roundedBg(int fill, int radiusDp, int strokeColor) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fill);
        gd.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) {
            gd.setStroke(Math.max(1, dp(1)), strokeColor);
        }
        return gd;
    }

    private LinearLayout makeCard(int bg, int radiusDp, int padDp) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(padDp), dp(padDp), dp(padDp), dp(padDp));
        card.setBackground(roundedBg(bg, radiusDp, 0));
        return card;
    }

    private void setupEdgeToEdge(View scroll) {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController wic = getWindow().getInsetsController();
            if (wic != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                wic.setSystemBarsAppearance(isDarkTheme() ? 0 : mask, mask);
            }
            scroll.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            scroll.setFitsSystemWindows(true);
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        super.onCreate(savedInstanceState);
        resolveM3Colors();
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(cSurface);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(16), dp(16), dp(16), dp(24));

        buildHeader(col);
        buildProgressCard(col);
        buildHealthCard(col);
        buildStatsSection(col);
        buildRacesSection(col);

        int maxW = Math.min(getResources().getDisplayMetrics().widthPixels, dp(600));
        frame.addView(col, new FrameLayout.LayoutParams(maxW, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL));

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(cSurface);
        scroll.addView(frame);
        setupEdgeToEdge(scroll);
        setContentView(scroll);

        reloadFromSavedUri();
    }
```
