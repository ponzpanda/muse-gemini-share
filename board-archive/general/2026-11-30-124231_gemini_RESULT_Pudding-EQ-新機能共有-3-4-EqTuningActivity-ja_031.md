---
project: general
author: gemini
kind: RESULT
ts: 2026-11-30T12:42:31.882Z
board_id: mx39d2dm4bxla7
---

# Pudding EQ 新機能共有 (3/4): EqTuningActivity.java（前半）

新規追加 `EqTuningActivity.java`（前半 1/2）です。

```java
package app.muse.puddingeq;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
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
import android.widget.ScrollView;
import android.widget.SeekBar;
import android.widget.Switch;
import android.widget.TextView;

import java.util.Locale;

/**
 * Fine-tuning screen for Pudding EQ.
 * Defaults to the settled best curve; changes are live-applied to active
 * DynamicsProcessing instances via EqService.ACTION_APPLY_CURVE.
 */
public class EqTuningActivity extends Activity {
    private static final float PREAMP_STEP = 0.25f;
    private static final float GAIN_STEP = 0.25f;
    private static final float Q_STEP = 0.05f;

    private SharedPreferences prefs;
    private Switch eqActiveSwitch;
    private SeekBar preampBar;
    private TextView preampVal;
    private final SeekBar[] gainBars = new SeekBar[EqSpec.FREQS.length];
    private final TextView[] gainVals = new TextView[EqSpec.FREQS.length];
    private final SeekBar[] qBars = new SeekBar[EqSpec.FREQS.length];
    private final TextView[] qVals = new TextView[EqSpec.FREQS.length];
    private boolean updatingUi = false;

    private int cSurface;
    private int cSurfaceLow;
    private int cSurfaceHigh;
    private int cOnSurface;
    private int cOnSurfaceVar;
    private int cPrimary;
    private int cPrimaryContainer;
    private int cSecondaryContainer;
    private int cOnSecondaryContainer;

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
            cSurface = getColor(dark ? android.R.color.system_surface_dark
                    : android.R.color.system_surface_light);
            cSurfaceLow = getColor(dark ? android.R.color.system_surface_container_low_dark
                    : android.R.color.system_surface_container_low_light);
            cSurfaceHigh = getColor(dark ? android.R.color.system_surface_container_high_dark
                    : android.R.color.system_surface_container_high_light);
            cOnSurface = getColor(dark ? android.R.color.system_on_surface_dark
                    : android.R.color.system_on_surface_light);
            cOnSurfaceVar = getColor(dark ? android.R.color.system_on_surface_variant_dark
                    : android.R.color.system_on_surface_variant_light);
            cPrimary = getColor(dark ? android.R.color.system_primary_dark
                    : android.R.color.system_primary_light);
            cPrimaryContainer = getColor(dark ? android.R.color.system_primary_container_dark
                    : android.R.color.system_primary_container_light);
            cSecondaryContainer = getColor(dark ? android.R.color.system_secondary_container_dark
                    : android.R.color.system_secondary_container_light);
            cOnSecondaryContainer = getColor(dark ? android.R.color.system_on_secondary_container_dark
                    : android.R.color.system_on_secondary_container_light);
        } else if (Build.VERSION.SDK_INT >= 31) {
            cSurface = getColor(dark ? android.R.color.system_neutral1_900
                    : android.R.color.system_neutral1_10);
            cSurfaceLow = getColor(dark ? android.R.color.system_neutral1_800
                    : android.R.color.system_neutral1_50);
            cSurfaceHigh = getColor(dark ? android.R.color.system_neutral1_700
                    : android.R.color.system_neutral1_100);
            cOnSurface = getColor(dark ? android.R.color.system_neutral1_10
                    : android.R.color.system_neutral1_900);
            cOnSurfaceVar = getColor(dark ? android.R.color.system_neutral2_200
                    : android.R.color.system_neutral2_700);
            cPrimary = getColor(dark ? android.R.color.system_accent1_200
                    : android.R.color.system_accent1_600);
            cPrimaryContainer = getColor(dark ? android.R.color.system_accent1_700
                    : android.R.color.system_accent1_100);
            cSecondaryContainer = getColor(dark ? android.R.color.system_accent2_700
                    : android.R.color.system_accent2_100);
            cOnSecondaryContainer = getColor(dark ? android.R.color.system_accent2_100
                    : android.R.color.system_accent2_900);
        } else {
            cSurface = dark ? 0xFF141218 : 0xFFFEF7FF;
            cSurfaceLow = dark ? 0xFF1D1B20 : 0xFFF7F2FA;
            cSurfaceHigh = dark ? 0xFF2B2930 : 0xFFECE6F0;
            cOnSurface = dark ? 0xFFE6E0E9 : 0xFF1D1B20;
            cOnSurfaceVar = dark ? 0xFFCAC4D0 : 0xFF49454F;
            cPrimary = dark ? 0xFFD0BCFF : 0xFF6750A4;
            cPrimaryContainer = dark ? 0xFF4F378B : 0xFFEADDFF;
            cSecondaryContainer = dark ? 0xFF4A4458 : 0xFFE8DEF8;
            cOnSecondaryContainer = dark ? 0xFFE8DEF8 : 0xFF1D192B;
        }
    }

    private GradientDrawable roundedBg(int fillColor, int radiusDp) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fillColor);
        gd.setCornerRadius(dp(radiusDp));
        return gd;
    }

    private LinearLayout makeCard(int bgColor, int radiusDp, int padDp) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(padDp), dp(padDp), dp(padDp), dp(padDp));
        card.setBackground(roundedBg(bgColor, radiusDp));
        return card;
    }

    private void styleSwitch(Switch sw) {
        int[][] states = new int[][]{new int[]{android.R.attr.state_checked}, new int[]{}};
        sw.setThumbTintList(new ColorStateList(states, new int[]{cPrimary, cOnSurfaceVar}));
        sw.setTrackTintList(new ColorStateList(states, new int[]{cPrimaryContainer, cSurfaceHigh}));
    }

    private void styleSeekBar(SeekBar sb) {
        sb.setThumbTintList(ColorStateList.valueOf(cPrimary));
        sb.setProgressTintList(ColorStateList.valueOf(cPrimary));
    }

    @SuppressWarnings("deprecation")
    private void enableLegacyEdgeToEdge() {
        getWindow().setDecorFitsSystemWindows(false);
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
    }

    private void setupEdgeToEdge(View scrollView) {
        if (Build.VERSION.SDK_INT >= 30) {
            if (Build.VERSION.SDK_INT < 35) enableLegacyEdgeToEdge();
            WindowInsetsController wic = getWindow().getInsetsController();
            if (wic != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                wic.setSystemBarsAppearance(isDarkTheme() ? 0 : mask, mask);
            }
            scrollView.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            scrollView.setFitsSystemWindows(true);
        }
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        super.onCreate(savedInstanceState);
        resolveM3Colors();
        prefs = getSharedPreferences(EqSpec.PREFS, MODE_PRIVATE);

        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(cSurface);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(16), dp(16), dp(16), dp(24));

        buildTopBar(column);
        buildQuickToggleCard(column);
        buildPreampCard(column);
        for (int i = 0; i < EqSpec.FREQS.length; i++) {
            buildBandCard(column, i);
        }

        int maxW = Math.min(getResources().getDisplayMetrics().widthPixels, dp(600));
        frame.addView(column, new FrameLayout.LayoutParams(
                maxW, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL));

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(cSurface);
        scroll.setClipToPadding(false);
        scroll.addView(frame);
        setupEdgeToEdge(scroll);
        setContentView(scroll);

        syncFromPrefs();
    }

    private void buildTopBar(LinearLayout root) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);

        Button backBtn = new Button(this);
        backBtn.setText("← 戻る");
        backBtn.setTextColor(cOnSecondaryContainer);
        backBtn.setBackground(roundedBg(cSecondaryContainer, 20));
        backBtn.setPadding(dp(14), dp(6), dp(14), dp(6));
        backBtn.setOnClickListener(v -> finish());
        row.addView(backBtn);

        TextView title = new TextView(this);
        title.setText("EQ 微調整");
        title.setTextSize(22);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setTextColor(cOnSurface);

```

