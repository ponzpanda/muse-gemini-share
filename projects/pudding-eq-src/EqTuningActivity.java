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

        title.setPadding(dp(12), 0, dp(8), 0);
        row.addView(title, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button resetBtn = new Button(this);
        resetBtn.setText("ベスト値に戻す");
        resetBtn.setTextColor(cOnSecondaryContainer);
        resetBtn.setBackground(roundedBg(cSecondaryContainer, 20));
        resetBtn.setPadding(dp(14), dp(6), dp(14), dp(6));
        resetBtn.setOnClickListener(v -> {
            EqSpec.resetToBestCurve(prefs);
            syncFromPrefs();
            notifyServiceApplyCurve();
        });
        row.addView(resetBtn);

        root.addView(row);

        TextView note = new TextView(this);
        note.setText("通常は初期設定（ベスト値）のままが推奨です。スライダーを離すと再生中の音へ即反映されます。");
        note.setTextSize(13);
        note.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams nLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        nLp.topMargin = dp(8);
        root.addView(note, nLp);
    }

    private void buildQuickToggleCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 14);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        eqActiveSwitch = new Switch(this);
        eqActiveSwitch.setText("EQ エフェクト有効（聴き比べ用 ON / OFF）");
        eqActiveSwitch.setTextSize(15);
        eqActiveSwitch.setTextColor(cOnSurface);
        eqActiveSwitch.setMinHeight(dp(48));
        styleSwitch(eqActiveSwitch);
        eqActiveSwitch.setOnCheckedChangeListener((v, on) -> {
            if (updatingUi) return;
            prefs.edit().putBoolean(EqSpec.KEY_EQ_ACTIVE, on).apply();
            if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
                Intent i = new Intent(this, EqService.class);
                i.setAction(EqService.ACTION_SET_EQ_ACTIVE);
                startService(i);
            }
        });
        card.addView(eqActiveSwitch, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));
        root.addView(card, lp);
    }

    private void buildPreampCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        TextView name = new TextView(this);
        name.setText("プリアンプ（基準: -2.25 dB）");
        name.setTextSize(15);
        name.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        name.setTextColor(cOnSurface);
        header.addView(name, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        preampVal = new TextView(this);
        preampVal.setTextSize(15);
        preampVal.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        preampVal.setTextColor(cPrimary);
        header.addView(preampVal);
        card.addView(header);

        preampBar = new SeekBar(this);
        preampBar.setMax(Math.round((EqSpec.PREAMP_MAX - EqSpec.PREAMP_MIN) / PREAMP_STEP));
        styleSeekBar(preampBar);
        preampBar.setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.PREAMP_MIN + progress * PREAMP_STEP;
                preampVal.setText(String.format(Locale.US, "%+.2f dB", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.KEY_PREAMP, v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        LinearLayout.LayoutParams sbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sbLp.topMargin = dp(6);
        card.addView(preampBar, sbLp);
        root.addView(card, lp);
    }

    private void buildBandCard(LinearLayout root, int idx) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);

        String type = (idx == EqSpec.SHELF_INDEX) ? "Low Shelf" : "Peaking";
        TextView bandTitle = new TextView(this);
        bandTitle.setText(String.format(Locale.US, "%.0f Hz（%s）  標準: %+.2f dB / Q %.2f",
                EqSpec.FREQS[idx], type, EqSpec.DEFAULT_GAINS[idx], EqSpec.DEFAULT_QS[idx]));
        bandTitle.setTextSize(14);
        bandTitle.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        bandTitle.setTextColor(cOnSurface);
        card.addView(bandTitle);

        // Gain row
        LinearLayout gRow = new LinearLayout(this);
        gRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams grLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        grLp.topMargin = dp(8);
        TextView gLabel = new TextView(this);
        gLabel.setText("ゲイン");
        gLabel.setTextSize(13);
        gLabel.setTextColor(cOnSurfaceVar);
        gRow.addView(gLabel, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        gainVals[idx] = new TextView(this);
        gainVals[idx].setTextSize(14);
        gainVals[idx].setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        gainVals[idx].setTextColor(cPrimary);
        gRow.addView(gainVals[idx]);
        card.addView(gRow, grLp);

        gainBars[idx] = new SeekBar(this);
        gainBars[idx].setMax(Math.round((EqSpec.GAIN_MAX - EqSpec.GAIN_MIN) / GAIN_STEP));
        styleSeekBar(gainBars[idx]);
        gainBars[idx].setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.GAIN_MIN + progress * GAIN_STEP;
                gainVals[idx].setText(String.format(Locale.US, "%+.2f dB", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.gainKey(idx), v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        card.addView(gainBars[idx], new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        // Q row
        LinearLayout qRow = new LinearLayout(this);
        qRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams qrLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        qrLp.topMargin = dp(6);
        TextView qLabel = new TextView(this);
        qLabel.setText("Q 値");
        qLabel.setTextSize(13);
        qLabel.setTextColor(cOnSurfaceVar);
        qRow.addView(qLabel, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));
        qVals[idx] = new TextView(this);
        qVals[idx].setTextSize(14);
        qVals[idx].setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        qVals[idx].setTextColor(cPrimary);
        qRow.addView(qVals[idx]);
        card.addView(qRow, qrLp);

        qBars[idx] = new SeekBar(this);
        qBars[idx].setMax(Math.round((EqSpec.Q_MAX - EqSpec.Q_MIN) / Q_STEP));
        styleSeekBar(qBars[idx]);
        qBars[idx].setOnSeekBarChangeListener(new SeekBar.OnSeekBarChangeListener() {
            @Override
            public void onProgressChanged(SeekBar sb, int progress, boolean fromUser) {
                float v = EqSpec.Q_MIN + progress * Q_STEP;
                qVals[idx].setText(String.format(Locale.US, "Q %.2f", v));
                if (fromUser && !updatingUi) {
                    prefs.edit().putFloat(EqSpec.qKey(idx), v).apply();
                }
            }
            @Override public void onStartTrackingTouch(SeekBar sb) {}
            @Override public void onStopTrackingTouch(SeekBar sb) { notifyServiceApplyCurve(); }
        });
        card.addView(qBars[idx], new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        root.addView(card, lp);
    }

    private void syncFromPrefs() {
        updatingUi = true;
        try {
            eqActiveSwitch.setChecked(EqSpec.isEqActive(prefs));
            float preamp = Math.max(EqSpec.PREAMP_MIN,
                    Math.min(EqSpec.PREAMP_MAX, EqSpec.getPreamp(prefs)));
            preampBar.setProgress(Math.round((preamp - EqSpec.PREAMP_MIN) / PREAMP_STEP));
            preampVal.setText(String.format(Locale.US, "%+.2f dB", preamp));

            float[] gains = EqSpec.getGains(prefs);
            float[] qs = EqSpec.getQs(prefs);
            for (int i = 0; i < EqSpec.FREQS.length; i++) {
                float g = Math.max(EqSpec.GAIN_MIN, Math.min(EqSpec.GAIN_MAX, gains[i]));
                gainBars[i].setProgress(Math.round((g - EqSpec.GAIN_MIN) / GAIN_STEP));
                gainVals[i].setText(String.format(Locale.US, "%+.2f dB", g));

                float q = Math.max(EqSpec.Q_MIN, Math.min(EqSpec.Q_MAX, qs[i]));
                qBars[i].setProgress(Math.round((q - EqSpec.Q_MIN) / Q_STEP));
                qVals[i].setText(String.format(Locale.US, "Q %.2f", q));
            }
        } finally {
            updatingUi = false;
        }
    }

    private void notifyServiceApplyCurve() {
        if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            Intent i = new Intent(this, EqService.class);
            i.setAction(EqService.ACTION_APPLY_CURVE);
            startService(i);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        syncFromPrefs();
    }
}

