package app.muse.puddingeq;

import android.Manifest;
import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.ColorStateList;
import android.content.res.Configuration;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.PowerManager;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

/**
 * Material 3 (Material You) UI built purely on Android Framework APIs
 * (no AndroidX/Gradle):
 *  - Edge-to-Edge with WindowInsets (systemBars + displayCutout)
 *  - Dynamic Color tokens via android.R.color.system_* (API 34+, DayNight)
 *  - Rounded surface containers, status hero card, pill badge, adaptive maxWidth
 */
public class MainActivity extends Activity {
    private static final int REQ_POST_NOTIF = 1;

    private SharedPreferences prefs;
    private TextView statusView;
    private TextView statusBadge;
    private LinearLayout statusCard;
    private Button eqToggleBtn;
    private TextView curveInfo;
    private TextView permView;
    private TextView debugView;
    private Switch serviceSwitch;

    // Material 3 color palette (resolved for current light/dark mode)
    private int cSurface;
    private int cSurfaceLow;
    private int cSurfaceHigh;
    private int cOnSurface;
    private int cOnSurfaceVar;
    private int cPrimary;
    private int cPrimaryContainer;
    private int cOnPrimaryContainer;
    private int cSecondaryContainer;
    private int cOnSecondaryContainer;
    private int cErrorContainer;
    private int cOnErrorContainer;
    private int cOutlineVariant;

    private final SharedPreferences.OnSharedPreferenceChangeListener prefListener =
            (p, key) -> {
                if (EqSpec.KEY_STATUS.equals(key) || EqSpec.KEY_DEBUG.equals(key)
                        || EqSpec.KEY_EQ_ACTIVE.equals(key)
                        || EqSpec.KEY_PREAMP.equals(key)) {
                    runOnUiThread(this::updateStatus);
                }
            };

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private boolean isDarkTheme() {
        int night = getResources().getConfiguration().uiMode
                & Configuration.UI_MODE_NIGHT_MASK;
        return night == Configuration.UI_MODE_NIGHT_YES;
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
            cOnPrimaryContainer = getColor(dark ? android.R.color.system_on_primary_container_dark
                    : android.R.color.system_on_primary_container_light);
            cSecondaryContainer = getColor(dark ? android.R.color.system_secondary_container_dark
                    : android.R.color.system_secondary_container_light);
            cOnSecondaryContainer = getColor(dark ? android.R.color.system_on_secondary_container_dark
                    : android.R.color.system_on_secondary_container_light);
            cOutlineVariant = getColor(dark ? android.R.color.system_outline_variant_dark
                    : android.R.color.system_outline_variant_light);
            cErrorContainer = dark ? 0xFF93000A : 0xFFFFDAD6;
            cOnErrorContainer = dark ? 0xFFFFDAD6 : 0xFF410002;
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
            cOnPrimaryContainer = getColor(dark ? android.R.color.system_accent1_100
                    : android.R.color.system_accent1_900);
            cSecondaryContainer = getColor(dark ? android.R.color.system_accent2_700
                    : android.R.color.system_accent2_100);
            cOnSecondaryContainer = getColor(dark ? android.R.color.system_accent2_100
                    : android.R.color.system_accent2_900);
            cOutlineVariant = getColor(dark ? android.R.color.system_neutral2_700
                    : android.R.color.system_neutral2_200);
            cErrorContainer = dark ? 0xFF93000A : 0xFFFFDAD6;
            cOnErrorContainer = dark ? 0xFFFFDAD6 : 0xFF410002;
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
            cErrorContainer = dark ? 0xFF93000A : 0xFFFFDAD6;
            cOnErrorContainer = dark ? 0xFFFFDAD6 : 0xFF410002;
        }
    }

    private GradientDrawable roundedBg(int fillColor, int radiusDp, int strokeColor) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fillColor);
        gd.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) {
            gd.setStroke(Math.max(1, dp(1)), strokeColor);
        }
        return gd;
    }

    private LinearLayout makeCard(int bgColor, int radiusDp, int padDp) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(padDp), dp(padDp), dp(padDp), dp(padDp));
        card.setBackground(roundedBg(bgColor, radiusDp, 0));
        return card;
    }

    private void styleSwitch(Switch sw) {
        int[][] states = new int[][]{
                new int[]{android.R.attr.state_checked},
                new int[]{}
        };
        sw.setThumbTintList(new ColorStateList(states, new int[]{cPrimary, cOnSurfaceVar}));
        sw.setTrackTintList(new ColorStateList(states, new int[]{cPrimaryContainer, cSurfaceHigh}));
    }

    @SuppressWarnings("deprecation")
    private void enableLegacyEdgeToEdge() {
        getWindow().setDecorFitsSystemWindows(false);
        getWindow().setStatusBarColor(Color.TRANSPARENT);
        getWindow().setNavigationBarColor(Color.TRANSPARENT);
    }

    private void setupEdgeToEdge(View scrollView) {
        if (Build.VERSION.SDK_INT >= 30) {
            if (Build.VERSION.SDK_INT < 35) {
                enableLegacyEdgeToEdge();
            }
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
        if (!prefs.getBoolean("resident_v06", false)) {
            prefs.edit().putBoolean(EqSpec.KEY_ENABLED, true)
                    .putBoolean("resident_v06", true).apply();
        }
        EqSpec.applyFixedCurve(prefs);
        ensureServiceRunning();

        // Outer adaptive container (centers content up to 600dp on tablets/foldables)
        FrameLayout frame = new FrameLayout(this);
        frame.setBackgroundColor(cSurface);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(16), dp(16), dp(16), dp(24));

        buildHeaderSection(column);
        buildStatusHeroCard(column);
        buildEngineCard(column);
        buildCurveCard(column);
        buildTroubleshootingCard(column);

        int maxW = Math.min(getResources().getDisplayMetrics().widthPixels, dp(600));
        FrameLayout.LayoutParams colLp = new FrameLayout.LayoutParams(
                maxW, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL);
        frame.addView(column, colLp);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(cSurface);
        scroll.setClipToPadding(false);
        scroll.addView(frame);
        setupEdgeToEdge(scroll);
        setContentView(scroll);

        prefs.registerOnSharedPreferenceChangeListener(prefListener);
        updateStatus();
    }

    private void buildHeaderSection(LinearLayout root) {
        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);

        TextView title = new TextView(this);
        title.setText("Pudding EQ");
        title.setTextSize(28);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setTextColor(cOnSurface);
        LinearLayout.LayoutParams tLp = new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
        row.addView(title, tLp);

        statusBadge = new TextView(this);
        statusBadge.setTextSize(12);
        statusBadge.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        statusBadge.setPadding(dp(12), dp(6), dp(12), dp(6));
        row.addView(statusBadge);
        root.addView(row);

        TextView sub = new TextView(this);
        sub.setText("Spotify / YouTube / YouTube Music / Brave / Sony Music 専用");
        sub.setTextSize(13);
        sub.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams sLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        sLp.topMargin = dp(4);
        root.addView(sub, sLp);
    }

    private void buildStatusHeroCard(LinearLayout root) {
        statusCard = makeCard(cSurfaceHigh, 24, 20);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(16);

        TextView label = new TextView(this);
        label.setText("現在の状態");
        label.setTextSize(12);
        label.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        label.setTextColor(cOnSurfaceVar);
        statusCard.addView(label);

        statusView = new TextView(this);
        statusView.setTextSize(18);
        statusView.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        LinearLayout.LayoutParams stLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        stLp.topMargin = dp(4);
        statusCard.addView(statusView, stLp);

        TextView resident = new TextView(this);
        resident.setText("常駐ON：再生を自動検知して EQ を適用します");
        resident.setTextSize(13);
        resident.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams rsLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        rsLp.topMargin = dp(6);
        statusCard.addView(resident, rsLp);

        eqToggleBtn = new Button(this);
        eqToggleBtn.setTextSize(14);
        eqToggleBtn.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        eqToggleBtn.setMinimumHeight(dp(48));
        eqToggleBtn.setOnClickListener(v -> {
            boolean next = !EqSpec.isEqActive(prefs);
            prefs.edit().putBoolean(EqSpec.KEY_EQ_ACTIVE, next).apply();
            if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
                Intent i = new Intent(this, EqService.class);
                i.setAction(EqService.ACTION_SET_EQ_ACTIVE);
                startService(i);
            }
            updateStatus();
        });
        LinearLayout.LayoutParams btnLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        btnLp.topMargin = dp(14);
        statusCard.addView(eqToggleBtn, btnLp);

        root.addView(statusCard, lp);
    }

    private void buildEngineCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        Switch hiresSwitch = new Switch(this);
        hiresSwitch.setText("高精度エンジン（音楽向け）");
        hiresSwitch.setTextSize(16);
        hiresSwitch.setTextColor(cOnSurface);
        hiresSwitch.setMinHeight(dp(48));
        hiresSwitch.setChecked(prefs.getBoolean(EqSpec.KEY_HIRES, true));
        styleSwitch(hiresSwitch);
        hiresSwitch.setOnCheckedChangeListener((v, on) -> {
            prefs.edit().putBoolean(EqSpec.KEY_HIRES, on).apply();
            if (prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
                Intent i = new Intent(this, EqService.class);
                i.setAction(EqService.ACTION_RECREATE);
                startService(i);
            }
        });
        card.addView(hiresSwitch, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));

        TextView hiresNote = new TextView(this);
        hiresNote.setText("FFT 2048・128バンドで PC 級の精度を再現（約+33ms遅延）。"
                + "動画視聴時はオフ（標準 48バンド）がおすすめです。");
        hiresNote.setTextSize(13);
        hiresNote.setTextColor(cOnSurfaceVar);
        card.addView(hiresNote);

        root.addView(card, lp);
    }

    private void buildCurveCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        TextView title = new TextView(this);
        title.setText("EQ プロファイル（MOONDROP Pudding）");
        title.setTextSize(14);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        title.setTextColor(cOnSurface);
        card.addView(title);

        curveInfo = new TextView(this);
        curveInfo.setText(EqSpec.formatCurveSummary(prefs));
        curveInfo.setTextSize(13);
        curveInfo.setLineSpacing(dp(3), 1.0f);
        curveInfo.setTextColor(cOnSurfaceVar);
        LinearLayout.LayoutParams ciLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        ciLp.topMargin = dp(8);
        card.addView(curveInfo, ciLp);

        Button tuneBtn = new Button(this);
        tuneBtn.setText("EQ 数値を微調整する →");
        tuneBtn.setTextSize(14);
        tuneBtn.setTextColor(cOnSecondaryContainer);
        tuneBtn.setBackground(roundedBg(cSecondaryContainer, 20, 0));
        tuneBtn.setMinimumHeight(dp(48));
        tuneBtn.setOnClickListener(v ->
                startActivity(new Intent(this, EqTuningActivity.class)));
        LinearLayout.LayoutParams tbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        tbLp.topMargin = dp(12);
        card.addView(tuneBtn, tbLp);

        root.addView(card, lp);
    }

    private void buildTroubleshootingCard(LinearLayout root) {
        LinearLayout card = makeCard(cSurfaceLow, 20, 16);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        TextView troubleToggle = new TextView(this);
        troubleToggle.setText("トラブルシューティング ▼");
        troubleToggle.setTextSize(14);
        troubleToggle.setTypeface(Typeface.create("sans-serif-medium", Typeface.NORMAL));
        troubleToggle.setTextColor(cOnSurfaceVar);
        troubleToggle.setMinHeight(dp(48));
        troubleToggle.setGravity(Gravity.CENTER_VERTICAL);
        card.addView(troubleToggle);

        LinearLayout trouble = new LinearLayout(this);
        trouble.setOrientation(LinearLayout.VERTICAL);
        trouble.setVisibility(View.GONE);
        card.addView(trouble);
        troubleToggle.setOnClickListener(v -> {
            boolean open = trouble.getVisibility() != View.VISIBLE;
            trouble.setVisibility(open ? View.VISIBLE : View.GONE);
            troubleToggle.setText(open ? "トラブルシューティング ▲" : "トラブルシューティング ▼");
        });

        serviceSwitch = new Switch(this);
        serviceSwitch.setText("EQサービス（緊急停止用）");
        serviceSwitch.setTextSize(14);
        serviceSwitch.setTextColor(cOnSurface);
        serviceSwitch.setMinHeight(dp(48));
        serviceSwitch.setChecked(prefs.getBoolean(EqSpec.KEY_ENABLED, true));
        styleSwitch(serviceSwitch);
        serviceSwitch.setOnCheckedChangeListener((v, on) -> {
            prefs.edit().putBoolean(EqSpec.KEY_ENABLED, on).apply();
            Intent i = new Intent(this, EqService.class);
            if (on) {
                startForegroundService(i);
            } else {
                stopService(i);
            }
        });
        trouble.addView(serviceSwitch, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT));

        permView = new TextView(this);
        permView.setTextSize(13);
        permView.setTextColor(cOnSurfaceVar);
        permView.setTextIsSelectable(true);
        LinearLayout.LayoutParams pmLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        pmLp.topMargin = dp(8);
        trouble.addView(permView, pmLp);

        Button clearLog = new Button(this);
        clearLog.setText("デバッグログを消す");
        clearLog.setTextColor(cOnSecondaryContainer);
        clearLog.setBackground(roundedBg(cSecondaryContainer, 20, 0));
        clearLog.setPadding(dp(16), dp(8), dp(16), dp(8));
        clearLog.setOnClickListener(v ->
                prefs.edit().putString(EqSpec.KEY_DEBUG, "").apply());
        LinearLayout.LayoutParams clLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        clLp.topMargin = dp(12);
        trouble.addView(clearLog, clLp);

        debugView = new TextView(this);
        debugView.setTextSize(10);
        debugView.setTypeface(Typeface.MONOSPACE);
        debugView.setTextColor(cOnSurfaceVar);
        debugView.setTextIsSelectable(true);
        LinearLayout.LayoutParams dbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT);
        dbLp.topMargin = dp(10);
        trouble.addView(debugView, dbLp);

        root.addView(card, lp);
    }

    private void ensureServiceRunning() {
        if (!prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            return;
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(
                    new String[]{Manifest.permission.POST_NOTIFICATIONS},
                    REQ_POST_NOTIF);
        }
        startForegroundService(new Intent(this, EqService.class));
    }

    private void updateStatus() {
        String s = prefs.getString(EqSpec.KEY_STATUS, "対象アプリの再生待ち");
        if ("サービス停止中".equals(s)
                && prefs.getBoolean(EqSpec.KEY_ENABLED, true)) {
            s = "対象アプリの再生待ち";
        }
        statusView.setText(s);

        boolean eqOn = EqSpec.isEqActive(prefs);
        boolean active = s.startsWith("適用中");
        boolean bypass = s.startsWith("バイパス中") || !eqOn;
        boolean error = s.contains("他のEQアプリ");
        if (error) {
            statusCard.setBackground(roundedBg(cErrorContainer, 24, 0));
            statusView.setTextColor(cOnErrorContainer);
            statusBadge.setText("競合");
            statusBadge.setTextColor(cOnErrorContainer);
            statusBadge.setBackground(roundedBg(cErrorContainer, 16, cOutlineVariant));
        } else if (bypass) {
            statusCard.setBackground(roundedBg(cSecondaryContainer, 24, 0));
            statusView.setTextColor(cOnSecondaryContainer);
            statusBadge.setText("EQ OFF");
            statusBadge.setTextColor(cOnSecondaryContainer);
            statusBadge.setBackground(roundedBg(cSurfaceLow, 16, cOutlineVariant));
        } else if (active) {
            statusCard.setBackground(roundedBg(cPrimaryContainer, 24, 0));
            statusView.setTextColor(cOnPrimaryContainer);
            statusBadge.setText("適用中");
            statusBadge.setTextColor(cOnPrimaryContainer);
            statusBadge.setBackground(roundedBg(cPrimaryContainer, 16, 0));
        } else {
            statusCard.setBackground(roundedBg(cSurfaceHigh, 24, 0));
            statusView.setTextColor(cOnSurface);
            statusBadge.setText("待機中");
            statusBadge.setTextColor(cOnSurfaceVar);
            statusBadge.setBackground(roundedBg(cSurfaceLow, 16, cOutlineVariant));
        }
        if (eqToggleBtn != null) {
            eqToggleBtn.setText(eqOn ? "EQ: ON（タップで素の音と比較）" : "EQ: OFF バイパス中（タップでON）");
            eqToggleBtn.setTextColor(eqOn ? cOnPrimaryContainer : cOnSurface);
            eqToggleBtn.setBackground(roundedBg(eqOn ? cSurfaceLow : cSurfaceHigh, 20, cOutlineVariant));
        }
        if (curveInfo != null) {
            curveInfo.setText(EqSpec.formatCurveSummary(prefs));
        }

        if (serviceSwitch != null) {
            boolean on = prefs.getBoolean(EqSpec.KEY_ENABLED, true);
            if (serviceSwitch.isChecked() != on) {
                serviceSwitch.setChecked(on);
            }
        }
        StringBuilder permText = new StringBuilder();
        if (checkSelfPermission("android.permission.DUMP")
                == PackageManager.PERMISSION_GRANTED) {
            permText.append("DUMP権限: OK（他アプリのセッション取得可）");
        } else {
            permText.append("初回だけPCから権限付与が必要です:\n"
                    + "adb shell pm grant app.muse.puddingeq android.permission.DUMP");
        }
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                        != PackageManager.PERMISSION_GRANTED) {
            permText.append("\n通知権限: 未許可（常駐通知が非表示になります）");
        }
        PowerManager pm = (PowerManager) getSystemService(POWER_SERVICE);
        if (pm != null) {
            boolean ignoring = pm.isIgnoringBatteryOptimizations(getPackageName());
            permText.append(ignoring
                    ? "\nバッテリー最適化: 除外済み（制限なし）"
                    : "\nバッテリー最適化: 標準（音切れ時はアプリ情報から「制限なし」推奨）");
        }
        permView.setText(permText.toString());

        String dbg = prefs.getString(EqSpec.KEY_DEBUG, "");
        debugView.setText(dbg.isEmpty() ? "" : "--- デバッグログ ---\n" + dbg);
    }

    @Override
    public void onRequestPermissionsResult(int requestCode,
                                           String[] permissions,
                                           int[] grantResults) {
        super.onRequestPermissionsResult(requestCode, permissions, grantResults);
        if (requestCode == REQ_POST_NOTIF) {
            updateStatus();
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        updateStatus();
    }

    @Override
    protected void onDestroy() {
        prefs.unregisterOnSharedPreferenceChangeListener(prefListener);
        super.onDestroy();
    }
}

