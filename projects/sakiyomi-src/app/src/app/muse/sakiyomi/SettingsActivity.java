package app.muse.sakiyomi;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.view.Gravity;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.Button;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;

public class SettingsActivity extends Activity {
    public static final String PREFS = "sakiyomi_prefs";
    public static final String KEY_SOUND = "sound_on";
    public static final String KEY_VIB = "vib_on";
    public static final String KEY_AUTO_PIP = "auto_pip_on";
    public static final String KEY_MTF_BOOST = "mtf_boost_on"; // true: >=58% OR (1m>=55.5% & 5m>=53.0% & non-exhausted)
    public static final String KEY_THRESHOLD = "notify_threshold_pct";
    public static final String KEY_TARGET_MODE = "target_mode"; // 0: both, 1: 1m rolling only, 2: 5m only
    public static final String KEY_QUIET_HOURS = "quiet_hours_on";
    public static final String KEY_ENTRY_DELAY_SEC = "entry_delay_sec";
    public static final String KEY_HISTORY_CSV = "history_csv_log";
    public static final String KEY_SHADOW_CSV = "shadow_csv_log";
    public static final String KEY_WINS = "rolling_wins";
    public static final String KEY_LOSSES = "rolling_losses";
    public static final String EXTRA_TEST_HIT = "test_hit";

    private SharedPreferences prefs;
    private Button[] threshBtns;
    private Button[] modeBtns;
    private final Button[] delayBtns = new Button[4];

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
    }

    private GradientDrawable roundedBg(int fill, int radiusDp, int strokeColor) {
        GradientDrawable gd = new GradientDrawable();
        gd.setColor(fill);
        gd.setCornerRadius(dp(radiusDp));
        if (strokeColor != 0) gd.setStroke(Math.max(1, dp(1)), strokeColor);
        return gd;
    }

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        super.onCreate(savedInstanceState);
        prefs = getSharedPreferences(PREFS, MODE_PRIVATE);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF0B0F19);
        // Edge-to-edge (targetSdk 35/36): keep content clear of status/nav bars,
        // same handling as MainActivity.setupEdgeToEdge.
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController wic = getWindow().getInsetsController();
            if (wic != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                wic.setSystemBarsAppearance(0, mask);
            }
            scroll.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            scroll.setFitsSystemWindows(true);
        }

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        root.setPadding(dp(18), dp(20), dp(18), dp(28));

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);

        Button backBtn = new Button(this);
        backBtn.setText("← 戻る");
        backBtn.setTextSize(13);
        backBtn.setTextColor(0xFFE2E8F0);
        backBtn.setBackground(roundedBg(0xFF1E293B, 12, 0xFF334155));
        backBtn.setOnClickListener(v -> finish());
        header.addView(backBtn);

        TextView title = new TextView(this);
        title.setText("設定 (v" + resolveAppVersionName() + ")");
        title.setTextSize(18);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        title.setTextColor(0xFFF8FAFC);
        title.setPadding(dp(14), 0, 0, 0);
        header.addView(title);
        root.addView(header);

        LinearLayout swCard = new LinearLayout(this);
        swCard.setOrientation(LinearLayout.VERTICAL);
        swCard.setPadding(dp(16), dp(12), dp(16), dp(12));
        swCard.setBackground(roundedBg(0xFF151C2C, 18, 0xFF263248));
        LinearLayout.LayoutParams scLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        scLp.topMargin = dp(16);

        swCard.addView(makeSwitch("当たり効果音 (v4.17以降はバイブ専用)", KEY_SOUND, true));
        swCard.addView(makeSwitch("バイブレーション", KEY_VIB, true));
        swCard.addView(makeSwitch("画面切替時に自動でPiP小窓化", KEY_AUTO_PIP, true));
        swCard.addView(makeSwitch("チャンス拡張 (現行: GOLD 57.5%+5m 54% / BASE 56%+5m 53%)", KEY_MTF_BOOST, true));
        swCard.addView(makeSwitch("深夜休止モード (0:00〜7:00は自動停止)", KEY_QUIET_HOURS, true));
        root.addView(swCard, scLp);

        root.addView(buildSectionLabel("GOLD発動しきい値（現行v4.18は下限57.5%固定）"));
        LinearLayout tRow = new LinearLayout(this);
        tRow.setOrientation(LinearLayout.HORIZONTAL);
        float[] tVals = {57.5f, 56.0f, 55.0f};
        String[] tLabels = {"57.5% (推奨)", "56.0% (中間)", "55.0% (頻度)"};
        threshBtns = new Button[3];
        for (int i = 0; i < 3; i++) {
            final float tv = tVals[i];
            Button b = new Button(this);
            b.setText(tLabels[i]);
            b.setTextSize(12);
            b.setOnClickListener(v -> {
                prefs.edit().putFloat(KEY_THRESHOLD, tv).apply();
                refreshChips();
            });
            threshBtns[i] = b;
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (i > 0) lp.leftMargin = dp(6);
            tRow.addView(b, lp);
        }
        root.addView(tRow);

        root.addView(buildSectionLabel("アラート対象枠（PiP時は両方表示）"));
        LinearLayout mRow = new LinearLayout(this);
        mRow.setOrientation(LinearLayout.HORIZONTAL);
        String[] mLabels = {"両方 (1分+5分)", "1分枠のみ", "5分枠のみ"};
        modeBtns = new Button[3];
        for (int i = 0; i < 3; i++) {
            final int mv = i;
            Button b = new Button(this);
            b.setText(mLabels[i]);
            b.setTextSize(12);
            b.setOnClickListener(v -> {
                prefs.edit().putInt(KEY_TARGET_MODE, mv).apply();
                refreshChips();
            });
            modeBtns[i] = b;
            LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (i > 0) lp.leftMargin = dp(6);
            mRow.addView(b, lp);
        }
        root.addView(mRow);

        root.addView(buildSectionLabel("サキヨミ実エントリー遅延補正 (PiP確認→受付完了)"));
        LinearLayout delayRow = new LinearLayout(this);
        delayRow.setOrientation(LinearLayout.HORIZONTAL);
        String[] dLabels = {"0秒", "6秒", "7秒(推奨)", "8秒"};
        int[] dVals = {0, 6, 7, 8};
        for (int i = 0; i < 4; i++) {
            final int dv = dVals[i];
            Button b = new Button(this);
            b.setText(dLabels[i]);
            b.setTextSize(12);
            LinearLayout.LayoutParams blp = new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f);
            if (i > 0) blp.leftMargin = dp(6);
            b.setLayoutParams(blp);
            b.setOnClickListener(v -> {
                prefs.edit().putInt(KEY_ENTRY_DELAY_SEC, dv).apply();
                refreshChips();
            });
            delayBtns[i] = b;
            delayRow.addView(b);
        }
        root.addView(delayRow);

        Button testBtn = new Button(this);
        testBtn.setText("★ 大当たり演出テスト（メイン画面で再生）");
        testBtn.setTextSize(14);
        testBtn.setTextColor(0xFF0F172A);
        testBtn.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        testBtn.setBackground(roundedBg(0xFFFBBF24, 14, 0));
        LinearLayout.LayoutParams tbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        tbLp.topMargin = dp(22);
        testBtn.setOnClickListener(v -> {
            Intent res = new Intent();
            res.putExtra(EXTRA_TEST_HIT, true);
            setResult(RESULT_OK, res);
            finish();
        });
        root.addView(testBtn, tbLp);

        String rawCsv = prefs.getString(KEY_HISTORY_CSV, "");
        int logCount = rawCsv.isEmpty() ? 0 : rawCsv.split("\n").length;
        Button exportBtn = new Button(this);
        exportBtn.setText("実戦ログをCSVで共有 (" + logCount + "件)");
        exportBtn.setTextSize(13);
        exportBtn.setTextColor(0xFF93C5FD);
        exportBtn.setBackground(roundedBg(0xFF1E293B, 12, 0xFF3B82F6));
        LinearLayout.LayoutParams ebLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        ebLp.topMargin = dp(12);
        exportBtn.setOnClickListener(v -> {
            String body = prefs.getString(KEY_HISTORY_CSV, "");
            if (body.isEmpty()) {
                exportBtn.setText("記録されたログがまだありません");
                return;
            }
            String csv = "jst_time,direction,anchor_price,exit_price,result,tier\n" + body + "\n";
            Intent send = new Intent(Intent.ACTION_SEND);
            send.setType("text/plain");
            send.putExtra(Intent.EXTRA_SUBJECT, "Sakiyomi BTC 実戦ログ CSV");
            send.putExtra(Intent.EXTRA_TEXT, csv);
            startActivity(Intent.createChooser(send, "実戦ログCSVを共有"));
        });
        root.addView(exportBtn, ebLp);

        String rawShadow = prefs.getString(KEY_SHADOW_CSV, "");
        int shadowCount = rawShadow.isEmpty() ? 0 : rawShadow.split("\n").length;
        Button shadowBtn = new Button(this);
        shadowBtn.setText("見送り仮想ログをCSVで共有 (" + shadowCount + "件)");
        shadowBtn.setTextSize(13);
        shadowBtn.setTextColor(0xFFC4B5FD);
        shadowBtn.setBackground(roundedBg(0xFF1E1B4B, 12, 0xFF6366F1));
        LinearLayout.LayoutParams sbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sbLp.topMargin = dp(10);
        shadowBtn.setOnClickListener(v -> {
            String body = prefs.getString(KEY_SHADOW_CSV, "");
            if (body.isEmpty()) {
                shadowBtn.setText("見送りログがまだありません");
                return;
            }
            String csv = "jst_time,reason,direction,prob1m,prob5m,anchor_price,exit_price,result\n" + body + "\n";
            Intent send = new Intent(Intent.ACTION_SEND);
            send.setType("text/plain");
            send.putExtra(Intent.EXTRA_SUBJECT, "Sakiyomi BTC 見送り仮想ログ CSV");
            send.putExtra(Intent.EXTRA_TEXT, csv);
            startActivity(Intent.createChooser(send, "見送り仮想ログCSVを共有"));
        });
        root.addView(shadowBtn, sbLp);

        Button resetBtn = new Button(this);
        resetBtn.setText("ローリング1分戦績をリセット");
        resetBtn.setTextSize(13);
        resetBtn.setTextColor(0xFFFCA5A5);
        resetBtn.setBackground(roundedBg(0xFF3F1D24, 12, 0xFF7F1D1D));
        LinearLayout.LayoutParams rbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rbLp.topMargin = dp(12);
        resetBtn.setOnClickListener(v -> {
            prefs.edit().putInt(KEY_WINS, 0).putInt(KEY_LOSSES, 0).apply();
            resetBtn.setText("リセットしました");
        });
        root.addView(resetBtn, rbLp);

        refreshChips();
        scroll.addView(root);
        setContentView(scroll);
    }

    private String resolveAppVersionName() {
        try {
            PackageInfo pi;
            if (Build.VERSION.SDK_INT >= 33) {
                pi = getPackageManager().getPackageInfo(
                        getPackageName(), PackageManager.PackageInfoFlags.of(0));
            } else {
                pi = getPackageManager().getPackageInfo(getPackageName(), 0);
            }
            if (pi != null && pi.versionName != null && !pi.versionName.isEmpty()) {
                return pi.versionName;
            }
        } catch (Exception ignored) {
        }
        return "4.18.1";
    }

    private Switch makeSwitch(String label, String key, boolean defVal) {
        Switch sw = new Switch(this);
        sw.setText(label);
        sw.setTextColor(0xFFE2E8F0);
        sw.setTextSize(14);
        sw.setMinHeight(dp(46));
        sw.setChecked(prefs.getBoolean(key, defVal));
        sw.setOnCheckedChangeListener((v, on) -> prefs.edit().putBoolean(key, on).apply());
        return sw;
    }

    private TextView buildSectionLabel(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextSize(12);
        tv.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(18);
        lp.bottomMargin = dp(8);
        tv.setLayoutParams(lp);
        return tv;
    }

    private void refreshChips() {
        float curThresh = prefs.getFloat(KEY_THRESHOLD, 57.5f);
        float[] tVals = {57.5f, 56.0f, 55.0f};
        for (int i = 0; i < 3; i++) {
            styleChip(threshBtns[i], Math.abs(curThresh - tVals[i]) < 0.1f);
        }
        int curMode = prefs.getInt(KEY_TARGET_MODE, 0);
        for (int i = 0; i < 3; i++) {
            styleChip(modeBtns[i], curMode == i);
        }
        int curDelay = prefs.getInt(KEY_ENTRY_DELAY_SEC, 7);
        int[] dVals = {0, 6, 7, 8};
        for (int i = 0; i < 4; i++) {
            styleChip(delayBtns[i], curDelay == dVals[i]);
        }
    }

    private void styleChip(Button b, boolean selected) {
        if (selected) {
            b.setBackground(roundedBg(0xFF059669, 12, 0xFF34D399));
            b.setTextColor(0xFFFFFFFF);
        } else {
            b.setBackground(roundedBg(0xFF1E293B, 12, 0xFF334155));
            b.setTextColor(0xFFCBD5E1);
        }
    }
}
