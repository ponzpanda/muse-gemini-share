package app.muse.bandlimiter;

import android.app.Activity;
import android.content.ActivityNotFoundException;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Insets;
import android.net.VpnService;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.provider.Settings;
import android.view.View;
import android.view.WindowInsets;
import android.widget.Button;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

import java.util.Locale;

import app.bandlimiter.TunEngine;

public final class MainActivity extends Activity {
    public static final String EXTRA_START_FROM_TILE = "start_from_tile";

    private static final int REQ_VPN = 1;
    private static final String STATE_PENDING_START = "pending_start";

    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView statusView;
    private TextView statsView;
    private Switch enableSwitch;
    private RadioGroup modeGroup;
    private final int[] modeRadioIds = new int[3];
    private RadioGroup engineGroup;
    private final int[] engineRadioIds = new int[2];
    private Button usageAccessBtn;

    private String engineVersion;
    private boolean v2NativeSupported = false;
    private boolean pendingStart = false;
    private boolean updatingUi = false;

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            refreshStatus();
            handler.postDelayed(this, 1000L);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        if (savedInstanceState != null) {
            pendingStart = savedInstanceState.getBoolean(STATE_PENDING_START, false);
        }

        // Cache native version and v2 capability once per Activity creation (avoids per-second JNI calls).
        try {
            engineVersion = TunEngine.nativeVersion();
            v2NativeSupported = TunEngine.isDirectSupported();
        } catch (Throwable t) {
            engineVersion = "エンジン未ロード";
            v2NativeSupported = false;
        }

        SharedPreferences sp = Prefs.get(this);

        ScrollView scroll = new ScrollView(this);
        scroll.setFillViewport(true);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        root.setPadding(pad, pad, pad, pad);
        // targetSdk 35 is edge-to-edge: keep content clear of the status/nav bars.
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (Build.VERSION.SDK_INT >= 30) {
                Insets bars = insets.getInsets(WindowInsets.Type.systemBars());
                v.setPadding(pad, pad + bars.top, pad, pad + bars.bottom);
            } else {
                applyInsetsLegacy(v, insets, pad);
            }
            return insets;
        });

        TextView title = new TextView(this);
        title.setText("BandLimiter");
        title.setTextSize(22);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Brave・YouTube・X のモバイル通信を絞って、ギガと画質を抑えます。Wi-Fi では自動で無制限になります。");
        root.addView(sub);

        Switch enable = new Switch(this);
        enableSwitch = enable;
        enable.setText("有効");
        enable.setChecked(sp.getBoolean(Prefs.KEY_ENABLED, false));
        enable.setOnCheckedChangeListener((CompoundButton b, boolean on) -> {
            if (updatingUi) return;
            if (on) {
                sp.edit().putBoolean(Prefs.KEY_ENABLED, true).apply();
                BandLimiterTileService.requestTileUpdate(this);
                startLimiter();
            } else {
                disableLimiter(sp);
            }
        });
        root.addView(enable);

        TextView modeLabel = new TextView(this);
        modeLabel.setText("モード");
        modeLabel.setTextSize(16);
        root.addView(modeLabel);

        RadioGroup modes = new RadioGroup(this);
        modeGroup = modes;
        String[] modeNames = {"自動（モバイルだけ制限）", "制限ON固定", "制限解除（常時無制限）"};
        int currentMode = Prefs.mode(this);
        for (int i = 0; i < modeNames.length; i++) {
            RadioButton rb = new RadioButton(this);
            rb.setText(modeNames[i]);
            int id = View.generateViewId();
            rb.setId(id);
            rb.setTag(i);
            modeRadioIds[i] = id;
            modes.addView(rb);
            if (currentMode == i) {
                modes.check(id);
            }
        }
        modes.setOnCheckedChangeListener((g, id) -> {
            if (updatingUi) return;
            RadioButton rb = g.findViewById(id);
            if (rb == null) return;
            sp.edit().putInt(Prefs.KEY_MODE, (Integer) rb.getTag()).apply();
            BandLimiterTileService.requestTileUpdate(this);
            if (Prefs.enabled(this)) {
                startLimiter();
            }
        });
        root.addView(modes);

        TextView engineLabel = new TextView(this);
        engineLabel.setText("転送エンジン（試験切替）");
        engineLabel.setTextSize(16);
        root.addView(engineLabel);

        RadioGroup engines = new RadioGroup(this);
        engineGroup = engines;
        String v2OptionLabel = v2NativeSupported
                ? "試験 v2 Direct（per-UID・SOCKS撤廃）"
                : "試験 v2 Direct（per-UID・.so未対応のためv0.7.2にフォールバック）";
        String[] engineNames = {
                "現行 v0.7.2（SOCKS5・既定）",
                v2OptionLabel
        };
        int currentEngine = Prefs.engineMode(this);
        for (int i = 0; i < engineNames.length; i++) {
            RadioButton rb = new RadioButton(this);
            rb.setText(engineNames[i]);
            int id = View.generateViewId();
            rb.setId(id);
            rb.setTag(i);
            engineRadioIds[i] = id;
            engines.addView(rb);
            if (currentEngine == i) {
                engines.check(id);
            }
        }
        engines.setOnCheckedChangeListener((g, id) -> {
            if (updatingUi) return;
            RadioButton rb = g.findViewById(id);
            if (rb == null) return;
            int selected = (Integer) rb.getTag();
            sp.edit().putInt(Prefs.KEY_ENGINE_MODE, selected).apply();
            if (RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                if (VpnService.prepare(this) == null) {
                    startForegroundService(new Intent(this, LimiterVpnService.class)
                            .setAction(LimiterVpnService.ACTION_SWITCH_ENGINE));
                } else {
                    startLimiter();
                }
            }
            refreshStatus();
        });
        root.addView(engines);

        root.addView(rateRow(
                "Brave の上限",
                Prefs.KEY_BRAVE_KBPS,
                RatePolicy.VIDEO_PRESETS_KBPS,
                RatePolicy.DEFAULT_BRAVE_KBPS,
                "kbps",
                sp));
        root.addView(rateRow(
                "Brave の初期バースト（UI/検索を即通す容量）",
                Prefs.KEY_BRAVE_BURST_KB,
                RatePolicy.BURST_PRESETS_KB,
                RatePolicy.DEFAULT_BRAVE_BURST_KB,
                "KB",
                sp));
        root.addView(rateRow(
                "YouTube の上限",
                Prefs.KEY_YOUTUBE_KBPS,
                RatePolicy.VIDEO_PRESETS_KBPS,
                RatePolicy.DEFAULT_YOUTUBE_KBPS,
                "kbps",
                sp));
        root.addView(rateRow(
                "YouTube の初期バースト（検索欄/サムネ用）",
                Prefs.KEY_YOUTUBE_BURST_KB,
                RatePolicy.BURST_PRESETS_KB,
                RatePolicy.DEFAULT_YOUTUBE_BURST_KB,
                "KB",
                sp));
        root.addView(rateRow(
                "X の上限",
                Prefs.KEY_X_KBPS,
                RatePolicy.X_PRESETS_KBPS,
                RatePolicy.DEFAULT_X_KBPS,
                "kbps",
                sp));
        root.addView(rateRow(
                "X の初期バースト（TL初動用）",
                Prefs.KEY_X_BURST_KB,
                RatePolicy.BURST_PRESETS_KB,
                RatePolicy.DEFAULT_X_BURST_KB,
                "KB",
                sp));

        statusView = new TextView(this);
        statusView.setTextSize(16);
        root.addView(statusView);

        statsView = new TextView(this);
        root.addView(statsView);

        usageAccessBtn = new Button(this);
        usageAccessBtn.setText("使用状況アクセスを設定（省電力推奨）");
        usageAccessBtn.setOnClickListener(v -> openUsageAccessSettings());
        root.addView(usageAccessBtn);

        Button stopBtn = new Button(this);
        stopBtn.setText("今すぐ停止");
        stopBtn.setOnClickListener(v -> disableLimiter(sp));
        root.addView(stopBtn);

        TextView note = new TextView(this);
        note.setText("初回のみ VPN の許可ダイアログが出ます。常駐通知は静音（制限中/無制限のみ）で、詳細と日次統計はこの画面に表示します（接続先や個人情報は記録しません）。初期バーストは平均レートを変えず検索UIや一覧表示だけ先に通します。Spotify・Pudding EQ・サキヨミは対象外です。");
        root.addView(note);

        scroll.addView(root);
        setContentView(scroll);

        if (savedInstanceState == null) {
            if (getIntent() != null && getIntent().getBooleanExtra(EXTRA_START_FROM_TILE, false)) {
                handleStartFromTile();
            }
        }
    }

    @Override
    protected void onNewIntent(Intent intent) {
        super.onNewIntent(intent);
        setIntent(intent);
        if (intent != null && intent.getBooleanExtra(EXTRA_START_FROM_TILE, false)) {
            handleStartFromTile();
        }
    }

    @Override
    protected void onSaveInstanceState(Bundle outState) {
        super.onSaveInstanceState(outState);
        outState.putBoolean(STATE_PENDING_START, pendingStart);
    }

    @SuppressWarnings("deprecation")
    private static void applyInsetsLegacy(View v, WindowInsets insets, int pad) {
        v.setPadding(pad, pad + insets.getSystemWindowInsetTop(), pad,
                pad + insets.getSystemWindowInsetBottom());
    }

    private void handleStartFromTile() {
        Prefs.get(this).edit().putBoolean(Prefs.KEY_ENABLED, true).apply();
        updatingUi = true;
        try {
            if (enableSwitch != null) {
                enableSwitch.setChecked(true);
            }
        } finally {
            updatingUi = false;
        }
        startLimiter();
    }

    private void disableLimiter(SharedPreferences sp) {
        sp.edit()
                .putBoolean(Prefs.KEY_ENABLED, false)
                .putString(Prefs.KEY_STATUS, "停止中")
                .putInt(Prefs.KEY_CUR_KBPS, 0)
                .putString(Prefs.KEY_CUR_PKG, "")
                .apply();
        updatingUi = true;
        try {
            if (enableSwitch != null && enableSwitch.isChecked()) {
                enableSwitch.setChecked(false);
            }
        } finally {
            updatingUi = false;
        }
        stopService(new Intent(this, LimiterVpnService.class));
        BandLimiterTileService.requestTileUpdate(this);
        refreshStatus();
    }

    private void openUsageAccessSettings() {
        try {
            startActivity(new Intent(Settings.ACTION_USAGE_ACCESS_SETTINGS));
        } catch (ActivityNotFoundException e) {
            Toast.makeText(this, "使用状況アクセス設定画面を開けませんでした", Toast.LENGTH_SHORT).show();
        }
    }


    private View rateRow(
            String label,
            String key,
            int[] options,
            int defaultVal,
            String unit,
            SharedPreferences sp) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        TextView tv = new TextView(this);
        tv.setText(label);
        tv.setTextSize(15);
        box.addView(tv);
        RadioGroup rg = new RadioGroup(this);
        rg.setOrientation(RadioGroup.HORIZONTAL);
        int saved = sp.getInt(key, defaultVal);
        for (int opt : options) {
            RadioButton rb = new RadioButton(this);
            rb.setText(opt + unit);
            rb.setId(View.generateViewId());
            rb.setTag(opt);
            rg.addView(rb);
            if (saved == opt) {
                rg.check(rb.getId());
            }
        }
        rg.setOnCheckedChangeListener((g, id) -> {
            RadioButton rb = g.findViewById(id);
            if (rb == null) return;
            sp.edit().putInt(key, (Integer) rb.getTag()).apply();
            if (RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                if (VpnService.prepare(this) == null) {
                    startForegroundService(new Intent(this, LimiterVpnService.class)
                            .setAction(LimiterVpnService.ACTION_UPDATE_RATES));
                } else {
                    startLimiter();
                }
            }
            refreshStatus();
        });
        box.addView(rg);
        return box;
    }

    private void stopLimiterForModeOff(SharedPreferences sp) {
        sp.edit()
                .putString(Prefs.KEY_STATUS, "制限解除モード（VPN停止）")
                .putInt(Prefs.KEY_CUR_KBPS, 0)
                .putString(Prefs.KEY_CUR_PKG, "")
                .apply();
        stopService(new Intent(this, LimiterVpnService.class));
        BandLimiterTileService.requestTileUpdate(this);
        refreshStatus();
    }

    private void startLimiter() {
        if (!RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
            if (Prefs.enabled(this) && Prefs.mode(this) == Prefs.MODE_OFF) {
                stopLimiterForModeOff(Prefs.get(this));
            }
            return;
        }
        Intent prep = VpnService.prepare(this);
        if (prep != null) {
            pendingStart = true;
            startActivityForResult(prep, REQ_VPN);
        } else {
            startForegroundService(new Intent(this, LimiterVpnService.class));
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_VPN && pendingStart) {
            pendingStart = false;
            if (resultCode == RESULT_OK) {
                if (RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))) {
                        startForegroundService(new Intent(this, LimiterVpnService.class));
                }
            } else {
                disableLimiter(Prefs.get(this));
            }
        }
    }

    private void refreshStatus() {
        SharedPreferences sp = Prefs.get(this);

        // Synchronize controls when service/notification/tile changed state externally.
        updatingUi = true;
        try {
            boolean enabled = Prefs.enabled(this);
            if (enableSwitch != null && enableSwitch.isChecked() != enabled) {
                enableSwitch.setChecked(enabled);
            }
            int mode = Prefs.mode(this);
            if (modeGroup != null && mode >= 0 && mode < modeRadioIds.length) {
                int targetId = modeRadioIds[mode];
                if (modeGroup.getCheckedRadioButtonId() != targetId) {
                    modeGroup.check(targetId);
                }
            }
            int engineMode = Prefs.engineMode(this);
            if (engineGroup != null && engineMode >= 0 && engineMode < engineRadioIds.length) {
                int targetEngineId = engineRadioIds[engineMode];
                if (engineGroup.getCheckedRadioButtonId() != targetEngineId) {
                    engineGroup.check(targetEngineId);
                }
            }
        } finally {
            updatingUi = false;
        }

        int effectiveEngine = RatePolicy.resolveEffectiveEngine(Prefs.engineMode(this), v2NativeSupported);
        if (usageAccessBtn != null) {
            boolean needUsage = RatePolicy.needsForegroundPolling(effectiveEngine)
                    && !LimiterVpnService.hasUsageStatsPermission(this);
            usageAccessBtn.setVisibility(needUsage ? View.VISIBLE : View.GONE);
        }

        String st = sp.getString(Prefs.KEY_STATUS, "停止中");
        int cur = sp.getInt(Prefs.KEY_CUR_KBPS, 0);
        String curPkg = Prefs.curPkg(this);
        String appSuffix = "";
        int activeEng = Prefs.activeEngine(this);
        if (cur > 0) {
            if (activeEng == Prefs.ENGINE_V2_DIRECT) {
                appSuffix = "（B" + Prefs.braveKbps(this) + "/Y" + Prefs.youtubeKbps(this)
                        + "/X" + Prefs.xKbps(this) + "kbps）";
            } else {
                String appLabel = RatePolicy.displayName(curPkg.isEmpty() ? null : curPkg);
                appSuffix = "（現在 " + cur + "kbps / " + appLabel + "）";
            }
        }
        statusView.setText("状態: " + st + appSuffix);

        long session = Math.max(0L, sp.getLong(Prefs.KEY_SESSION_BYTES, 0L));
        long sessionFlows = Prefs.sessionFlows(this);
        long sessionActiveSec = Prefs.sessionActiveSec(this);
        long sessionBurstConsumed = Prefs.sessionBurstConsumed(this);
        long sessionBurstDepletions = Prefs.sessionBurstDepletions(this);
        long sessionWaitCapHits = Prefs.sessionWaitCapHits(this);
        double sessionEffKbps = RatePolicy.effectiveKbps(session, sessionActiveSec);

        long today = Prefs.todayBytes(this);
        String fgSource = Prefs.fgSource(this);
        long droppedUdp = Prefs.droppedUdp(this);
        long dnsBypass = Prefs.dnsBypass(this);

        DailyStats.History history = Prefs.dailyStatsHistory(this);
        String todayDate = Prefs.todayDateString();
        DailyStats.DayRecord todayRec = history.find(todayDate);

        StringBuilder sb = new StringBuilder();
        sb.append("【セッション統計】\n");
        sb.append("転送量: ").append(fmt(session))
                .append(" / 平均実効: ").append(fmtKbps(sessionEffKbps))
                .append("（稼働 ").append(sessionActiveSec).append("秒）\n");
        sb.append("フロー数: ").append(sessionFlows)
                .append(" / バースト消費: ").append(fmt(sessionBurstConsumed))
                .append(" / 枯渇: ").append(sessionBurstDepletions).append("回");
        if (sessionWaitCapHits > 0L) {
            sb.append(" / 待ち上限: ").append(sessionWaitCapHits).append("回");
        }
        sb.append('\n');
        sb.append("稼働エンジン: ").append(Prefs.engineLabel(effectiveEngine))
                .append(" / 検出: ").append(fgSource).append('\n');
        if (activeEng == Prefs.ENGINE_V2_DIRECT) {
            sb.append("UID解決(セッション): ヒット ").append(Prefs.uidHits(this))
                    .append(" / フォールバック ").append(Prefs.uidFallbacks(this)).append('\n');
        }
        sb.append("DNSバイパス: ").append(dnsBypass)
                .append(" / UDP早期ドロップ: ").append(droppedUdp).append('\n');

        sb.append("\n【日次集計 (").append(todayDate).append(")】\n");
        if (todayRec != null) {
            sb.append("合計: ").append(fmt(Math.max(today, todayRec.totalBytes())))
                    .append(" / 平均実効: ").append(fmtKbps(todayRec.effectiveKbps()))
                    .append(" / フロー: ").append(todayRec.totalFlows()).append('\n');
            sb.append("バースト消費: ").append(fmt(todayRec.totalBurstConsumedBytes()))
                    .append(" / 枯渇: ").append(todayRec.totalBurstDepletions()).append("回")
                    .append(" / 待ち上限: ").append(todayRec.totalWaitCapHits()).append("回\n");
            sb.append("UID解決: ヒット ").append(todayRec.uidHits)
                    .append(" / フォールバック ").append(todayRec.uidFallbacks)
                    .append(" / UDPドロップ: ").append(todayRec.totalDroppedUdp()).append('\n');
            sb.append("アプリ別(per-UID):\n");
            boolean anyApp = false;
            for (int i = 0; i < DailyStats.APP_COUNT; i++) {
                DailyStats.AppCounters ac = todayRec.app(i);
                if (ac.isEmpty()) continue;
                anyApp = true;
                sb.append("  ").append(DailyStats.APP_LABELS[i]).append(": ")
                        .append(fmt(ac.totalBytes()))
                        .append(" (↓").append(fmt(ac.bytesDown))
                        .append("/↑").append(fmt(ac.bytesUp)).append(") ")
                        .append(fmtKbps(ac.effectiveKbps()))
                        .append(" fl=").append(ac.flows)
                        .append(" burst=").append(fmt(ac.burstConsumedBytes))
                        .append("/枯渇").append(ac.burstDepletions);
                if (ac.droppedUdp > 0L) {
                    sb.append(" drop=").append(ac.droppedUdp);
                }
                sb.append('\n');
            }
            if (!anyApp) {
                sb.append("  （本日の記録はまだありません）\n");
            }
        } else {
            sb.append("今日の転送量: ").append(fmt(today)).append("（詳細集計待機中）\n");
        }

        java.util.List<DailyStats.DayRecord> pastDays = history.getDays();
        if (pastDays.size() > 1) {
            sb.append("\n【過去日次サマリ（最大").append(DailyStats.MAX_HISTORY_DAYS).append("日）】\n");
            for (DailyStats.DayRecord d : pastDays) {
                if (todayDate.equals(d.date)) continue;
                sb.append("  ").append(d.date).append(": ")
                        .append(fmt(d.totalBytes()))
                        .append(" / ").append(fmtKbps(d.effectiveKbps()))
                        .append(" / fl=").append(d.totalFlows())
                        .append(" / 枯渇").append(d.totalBurstDepletions())
                        .append(" / drop=").append(d.totalDroppedUdp()).append('\n');
            }
        }

        sb.append("\nエンジン: ").append(engineVersion);
        statsView.setText(sb.toString());
    }

    private static String fmtKbps(double kbps) {
        if (kbps <= 0.0) return "0 kbps";
        return String.format(Locale.US, "%.0f kbps", kbps);
    }

    private static String fmt(long bytes) {
        if (bytes < 1024L) return bytes + " B";
        if (bytes < 1024L * 1024L) return String.format(Locale.US, "%.1f KB", bytes / 1024.0);
        return String.format(Locale.US, "%.1f MB", bytes / (1024.0 * 1024.0));
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.post(ticker);
        // If enabled in an active mode (not MODE_OFF) but the service is not running
        // (e.g. right after an app update killed the process), bring it back without a manual toggle.
        if (RatePolicy.shouldRunService(Prefs.enabled(this), Prefs.mode(this))
                && VpnService.prepare(this) == null) {
            startForegroundService(new Intent(this, LimiterVpnService.class));
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        handler.removeCallbacks(ticker);
    }
}
