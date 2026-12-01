package app.muse.sakiyomi;

import android.Manifest;
import android.app.Activity;
import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.graphics.Color;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.media.AudioManager;
import android.media.ToneGenerator;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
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

import java.util.List;
import java.util.Locale;

/**
 * Main UI for Sakiyomi BTC 5-minute Predictor.
 * - Real-time Binance WebSocket stream (sub-second latency)
 * - Calibrated 7-feature L2 Logistic Regression + Volatility Regime Gate
 * - Slot-machine hit animations (Tier 1..4) & 20s-before-deadline cancel warning
 */
public class MainActivity extends Activity implements BinanceClient.Listener {
    private static final String PREFS = "sakiyomi_prefs";
    private static final String KEY_SOUND = "sound_on";
    private static final String KEY_VIB = "vib_on";
    private static final String CHANNEL_ID = "sakiyomi_alerts";

    private SharedPreferences prefs;
    private BinanceClient client;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());

    private TextView roundHeaderView;
    private TextView countdownView;
    private TextView statusConnView;
    private LinearLayout heroCard;
    private TextView tierBadgeView;
    private TextView dirView;
    private TextView probView;
    private TextView priceView;
    private TextView detailView;
    private TextView cancelBannerView;
    private SlotEffectView slotEffectView;

    private List<ModelEngine.Candle> latestCandles;
    private String latestSource = "接続準備中";
    private ModelEngine.Prediction latestPred;

    // Per-round tracking so old round predictions never leak across 5m boundaries
    private String trackedDeadline = "";
    private int bestTierThisRound = 0;
    private String alertedDirThisRound = "";
    private boolean cancelCheckedThisRound = false;

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            refreshRoundAndReeval();
            maybeSendHeartbeat();
            uiHandler.postDelayed(this, 1000);
        }
    };

    // While the app is open it notifies locally, so it heartbeats the Worker
    // every 45s to suppress duplicate ntfy pushes from the Worker cron.
    private long lastHeartbeatMs = 0;

    private void maybeSendHeartbeat() {
        long now = System.currentTimeMillis();
        if (now - lastHeartbeatMs < 45000) return;
        lastHeartbeatMs = now;
        new Thread(() -> {
            try {
                java.net.HttpURLConnection conn = (java.net.HttpURLConnection)
                        new java.net.URL("https://sakiyomi-btc-alert.ponzpandapple.workers.dev/heartbeat").openConnection();
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(5000);
                conn.setRequestProperty("User-Agent", "sakiyomi-app/2.3");
                conn.getResponseCode();
                conn.disconnect();
            } catch (Exception ignored) {}
        }, "heartbeat").start();
    }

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

        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, 1);
        }
        createNotificationChannel();

        FrameLayout rootOverlay = new FrameLayout(this);
        rootOverlay.setBackgroundColor(0xFF0B0F19);

        ScrollView scroll = new ScrollView(this);
        scroll.setClipToPadding(false);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(16), dp(14), dp(16), dp(24));

        buildTopRoundBar(column);
        buildHeroCard(column);
        buildControlsCard(column);

        FrameLayout frame = new FrameLayout(this);
        int maxW = Math.min(getResources().getDisplayMetrics().widthPixels, dp(600));
        frame.addView(column, new FrameLayout.LayoutParams(
                maxW, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL));
        scroll.addView(frame);

        rootOverlay.addView(scroll, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        // Slot animation overlay placed below top bar visually (covers hero area, tap to skip)
        slotEffectView = new SlotEffectView(this);
        FrameLayout.LayoutParams slotLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT);
        slotLp.topMargin = dp(86);
        rootOverlay.addView(slotEffectView, slotLp);

        setupEdgeToEdge(scroll);
        setContentView(rootOverlay);

        client = new BinanceClient(this);
    }

    private void setupEdgeToEdge(View view) {
        if (Build.VERSION.SDK_INT >= 30) {
            WindowInsetsController wic = getWindow().getInsetsController();
            if (wic != null) {
                int mask = WindowInsetsController.APPEARANCE_LIGHT_STATUS_BARS
                        | WindowInsetsController.APPEARANCE_LIGHT_NAVIGATION_BARS;
                wic.setSystemBarsAppearance(0, mask);
            }
            view.setOnApplyWindowInsetsListener((v, insets) -> {
                Insets bars = insets.getInsets(
                        WindowInsets.Type.systemBars() | WindowInsets.Type.displayCutout());
                v.setPadding(bars.left, bars.top, bars.right, bars.bottom);
                return WindowInsets.CONSUMED;
            });
        } else {
            view.setFitsSystemWindows(true);
        }
    }

    private void buildTopRoundBar(LinearLayout root) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(12), dp(16), dp(12));
        card.setBackground(roundedBg(0xFF151C2C, 18, 0xFF263248));

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);

        roundHeaderView = new TextView(this);
        roundHeaderView.setText("--:--締切 / --:--判定");
        roundHeaderView.setTextSize(17);
        roundHeaderView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        roundHeaderView.setTextColor(0xFFF1F5F9);
        row.addView(roundHeaderView, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        countdownView = new TextView(this);
        countdownView.setText("残 --s");
        countdownView.setTextSize(16);
        countdownView.setTypeface(Typeface.MONOSPACE);
        countdownView.setTextColor(0xFF38BDF8);
        row.addView(countdownView);
        card.addView(row);

        statusConnView = new TextView(this);
        statusConnView.setText("接続中...");
        statusConnView.setTextSize(12);
        statusConnView.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams sLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sLp.topMargin = dp(4);
        card.addView(statusConnView, sLp);

        root.addView(card);
    }

    private void buildHeroCard(LinearLayout root) {
        heroCard = new LinearLayout(this);
        heroCard.setOrientation(LinearLayout.VERTICAL);
        heroCard.setGravity(Gravity.CENTER_HORIZONTAL);
        heroCard.setPadding(dp(20), dp(22), dp(20), dp(22));
        heroCard.setBackground(roundedBg(0xFF111827, 24, 0xFF1E293B));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        tierBadgeView = new TextView(this);
        tierBadgeView.setText("待機中");
        tierBadgeView.setTextSize(13);
        tierBadgeView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        tierBadgeView.setTextColor(0xFFCBD5E1);
        tierBadgeView.setPadding(dp(14), dp(5), dp(14), dp(5));
        tierBadgeView.setBackground(roundedBg(0xFF1E293B, 16, 0xFF334155));
        heroCard.addView(tierBadgeView);

        dirView = new TextView(this);
        dirView.setText("―");
        dirView.setTextSize(46);
        dirView.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        dirView.setTextColor(0xFFF1F5F9);
        LinearLayout.LayoutParams dLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        dLp.topMargin = dp(12);
        heroCard.addView(dirView, dLp);

        probView = new TextView(this);
        probView.setText("--.-%");
        probView.setTextSize(54);
        probView.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        probView.setTextColor(0xFFF1F5F9);
        heroCard.addView(probView);

        priceView = new TextView(this);
        priceView.setText("$--,---.--");
        priceView.setTextSize(20);
        priceView.setTypeface(Typeface.MONOSPACE);
        priceView.setTextColor(0xFFCBD5E1);
        LinearLayout.LayoutParams pLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pLp.topMargin = dp(6);
        heroCard.addView(priceView, pLp);

        detailView = new TextView(this);
        detailView.setText("特徴量計算待機中");
        detailView.setTextSize(12);
        detailView.setGravity(Gravity.CENTER);
        detailView.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams dtLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        dtLp.topMargin = dp(10);
        heroCard.addView(detailView, dtLp);

        cancelBannerView = new TextView(this);
        cancelBannerView.setVisibility(View.GONE);
        cancelBannerView.setTextSize(14);
        cancelBannerView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        cancelBannerView.setTextColor(0xFFFECACA);
        cancelBannerView.setGravity(Gravity.CENTER);
        cancelBannerView.setPadding(dp(12), dp(10), dp(12), dp(10));
        cancelBannerView.setBackground(roundedBg(0xFF450A0A, 14, 0xFFEF4444));
        LinearLayout.LayoutParams cbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        cbLp.topMargin = dp(12);
        heroCard.addView(cancelBannerView, cbLp);

        root.addView(heroCard, lp);
    }

    private void buildControlsCard(LinearLayout root) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(16), dp(14), dp(16), dp(14));
        card.setBackground(roundedBg(0xFF151C2C, 20, 0xFF263248));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        Switch soundSw = new Switch(this);
        soundSw.setText("当たりサウンド効果音");
        soundSw.setTextColor(0xFFE2E8F0);
        soundSw.setTextSize(14);
        soundSw.setMinHeight(dp(44));
        soundSw.setChecked(prefs.getBoolean(KEY_SOUND, true));
        soundSw.setOnCheckedChangeListener((v, on) -> prefs.edit().putBoolean(KEY_SOUND, on).apply());
        card.addView(soundSw, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        Switch vibSw = new Switch(this);
        vibSw.setText("バイブレーション通知");
        vibSw.setTextColor(0xFFE2E8F0);
        vibSw.setTextSize(14);
        vibSw.setMinHeight(dp(44));
        vibSw.setChecked(prefs.getBoolean(KEY_VIB, true));
        vibSw.setOnCheckedChangeListener((v, on) -> prefs.edit().putBoolean(KEY_VIB, on).apply());
        card.addView(vibSw, new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT));

        LinearLayout btnRow = new LinearLayout(this);
        btnRow.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams brLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        brLp.topMargin = dp(10);

        Button testHit = new Button(this);
        testHit.setText("大当たり演出テスト");
        testHit.setTextSize(13);
        testHit.setTextColor(0xFF0F172A);
        testHit.setBackground(roundedBg(0xFFFBBF24, 14, 0));
        testHit.setOnClickListener(v -> {
            triggerHapticsAndSound(3);
            slotEffectView.playHit(3, "UP", 57.4);
        });
        btnRow.addView(testHit, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        View spacer = new View(this);
        btnRow.addView(spacer, new LinearLayout.LayoutParams(dp(8), 1));

        Button testCancel = new Button(this);
        testCancel.setText("かけないでテスト");
        testCancel.setTextSize(13);
        testCancel.setTextColor(0xFFFECACA);
        testCancel.setBackground(roundedBg(0xFF7F1D1D, 14, 0));
        testCancel.setOnClickListener(v -> {
            triggerCancelFeedback();
            slotEffectView.playCancelWarning("テスト: 方向逆転のため見送り");
        });
        btnRow.addView(testCancel, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        card.addView(btnRow, brLp);

        TextView note = new TextView(this);
        note.setText("※確率は過去30日ウォークフォワード検証でキャリブレーション済み\n"
                + "Tier1(55%+) 通常 / Tier2(56%+) 強め / Tier3(57%+) 大当 / Tier4(58%+) 確変");
        note.setTextSize(11);
        note.setTextColor(0xFF64748B);
        LinearLayout.LayoutParams nLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        nLp.topMargin = dp(10);
        card.addView(note, nLp);

        root.addView(card, lp);
    }

    @Override
    protected void onResume() {
        super.onResume();
        client.start();
        uiHandler.post(ticker);
    }

    @Override
    protected void onPause() {
        super.onPause();
        uiHandler.removeCallbacks(ticker);
        client.stop();
        sendHeartbeatOff();
    }

    // Tell the Worker immediately that the app went to background, so ntfy
    // notifications resume without waiting for the heartbeat to go stale.
    private void sendHeartbeatOff() {
        lastHeartbeatMs = 0;
        new Thread(() -> {
            try {
                java.net.HttpURLConnection conn = (java.net.HttpURLConnection)
                        new java.net.URL("https://sakiyomi-btc-alert.ponzpandapple.workers.dev/heartbeat?off=1").openConnection();
                conn.setConnectTimeout(5000);
                conn.setReadTimeout(5000);
                conn.setRequestProperty("User-Agent", "sakiyomi-app/2.3");
                conn.getResponseCode();
                conn.disconnect();
            } catch (Exception ignored) {}
        }, "heartbeat-off").start();
    }

    @Override
    public void onCandlesUpdated(List<ModelEngine.Candle> candles, String source) {
        this.latestCandles = candles;
        this.latestSource = source;
        uiHandler.post(this::refreshRoundAndReeval);
    }

    @Override
    public void onStatus(String status) {
        uiHandler.post(() -> statusConnView.setText(status));
    }

    @Override
    public void onError(String message) {
        uiHandler.post(() -> statusConnView.setText(message));
    }

    private void refreshRoundAndReeval() {
        long now = System.currentTimeMillis();
        ModelEngine.RoundInfo rd = ModelEngine.computeRound(now);
        if (!rd.deadlineStr.equals(trackedDeadline)) {
            trackedDeadline = rd.deadlineStr;
            bestTierThisRound = 0;
            alertedDirThisRound = "";
            cancelCheckedThisRound = false;
            cancelBannerView.setVisibility(View.GONE);
            slotEffectView.skip();
        }

        roundHeaderView.setText(rd.deadlineStr + "締切 / " + rd.judgeStr + "判定");
        countdownView.setText(String.format(Locale.US, "残 %02d:%02d",
                rd.secondsToDeadline / 60, rd.secondsToDeadline % 60));
        countdownView.setTextColor(rd.secondsToDeadline <= 25 ? 0xFFFBBF24 : 0xFF38BDF8);

        if (latestCandles == null || latestCandles.size() < 65) return;
        ModelEngine.Prediction pred = ModelEngine.analyze(latestCandles, latestSource, now);
        this.latestPred = pred;

        boolean isUp = "UP".equals(pred.direction);
        int mainColor = isUp ? 0xFF34D399 : 0xFFFB7185;
        dirView.setText(isUp ? "↑ UP 上がる" : "↓ DOWN 下がる");
        dirView.setTextColor(mainColor);
        probView.setText(String.format(Locale.US, "%.1f%%", pred.winProbPct));
        probView.setTextColor(mainColor);
        priceView.setText(String.format(Locale.US, "$%,.2f", pred.price));
        detailView.setText(pred.summary + "\nソース: " + pred.source);

        if (pred.tier >= 1) {
            int bg = isUp ? 0xFF052E22 : 0xFF33050F;
            int border = pred.tier >= 3 ? 0xFFFBBF24 : mainColor;
            heroCard.setBackground(roundedBg(bg, 24, border));
            String[] labels = {"", "Tier 1 通常当たり", "Tier 2 当たり強め", "Tier 3 大当たり★", "Tier 4 確変プレミアム★★"};
            tierBadgeView.setText(labels[pred.tier]);
            tierBadgeView.setTextColor(pred.tier >= 3 ? 0xFF0F172A : Color.WHITE);
            tierBadgeView.setBackground(roundedBg(pred.tier >= 3 ? 0xFFFBBF24 : mainColor, 16, 0));

            if (pred.tier > bestTierThisRound || !pred.direction.equals(alertedDirThisRound)) {
                bestTierThisRound = pred.tier;
                alertedDirThisRound = pred.direction;
                triggerHapticsAndSound(pred.tier);
                slotEffectView.playHit(pred.tier, pred.direction, pred.winProbPct);
                postLocalNotification(
                        rd.deadlineStr + "締切 / " + rd.judgeStr + "判定",
                        (isUp ? "↑ UP " : "↓ DOWN ") + String.format(Locale.US, "%.1f%% (%s)", pred.winProbPct, labels[pred.tier]));
            }
        } else {
            heroCard.setBackground(roundedBg(0xFF111827, 24, 0xFF1E293B));
            tierBadgeView.setText(pred.highVolRegime ? "高ボラ抑制中 (様子見)" : "様子見 (55%未満)");
            tierBadgeView.setTextColor(0xFFCBD5E1);
            tierBadgeView.setBackground(roundedBg(0xFF1E293B, 16, 0xFF334155));
        }

        // 20s-before-deadline re-evaluation ("かけないで" check)
        if (bestTierThisRound >= 1 && !cancelCheckedThisRound && rd.secondsToDeadline <= 20 && rd.secondsToDeadline >= 1) {
            cancelCheckedThisRound = true;
            boolean flippedStrong = !pred.direction.equals(alertedDirThisRound) && pred.winProbPct >= 54.0;
            boolean droppedLow = pred.winProbPct < 52.5;
            if (flippedStrong || droppedLow) {
                String msg = flippedStrong
                        ? String.format(Locale.US, "✕ かけないで: %s %.1f%% へ逆転", pred.direction, pred.winProbPct)
                        : String.format(Locale.US, "✕ かけないで: %.1f%% まで低下", pred.winProbPct);
                cancelBannerView.setText(msg);
                cancelBannerView.setVisibility(View.VISIBLE);
                triggerCancelFeedback();
                slotEffectView.playCancelWarning(msg);
                postLocalNotification(rd.deadlineStr + "締切 警告", msg);
            }
        }
    }

    private void triggerHapticsAndSound(int tier) {
        if (prefs.getBoolean(KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                long[] pat = tier >= 3 ? new long[]{0, 80, 60, 120, 60, 200} : new long[]{0, 100, 60, 100};
                vib.vibrate(VibrationEffect.createWaveform(pat, -1));
            }
        }
        if (prefs.getBoolean(KEY_SOUND, true)) {
            try {
                ToneGenerator tg = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, 85);
                tg.startTone(tier >= 3 ? ToneGenerator.TONE_PROP_BEEP2 : ToneGenerator.TONE_PROP_ACK, 260);
                uiHandler.postDelayed(tg::release, 600);
            } catch (Exception ignored) {}
        }
    }

    private void triggerCancelFeedback() {
        if (prefs.getBoolean(KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                vib.vibrate(VibrationEffect.createOneShot(320, VibrationEffect.DEFAULT_AMPLITUDE));
            }
        }
        if (prefs.getBoolean(KEY_SOUND, true)) {
            try {
                ToneGenerator tg = new ToneGenerator(AudioManager.STREAM_NOTIFICATION, 85);
                tg.startTone(ToneGenerator.TONE_PROP_NACK, 300);
                uiHandler.postDelayed(tg::release, 600);
            } catch (Exception ignored) {}
        }
    }

    private Vibrator getVibrator() {
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = (VibratorManager) getSystemService(VIBRATOR_MANAGER_SERVICE);
            return vm != null ? vm.getDefaultVibrator() : null;
        }
        return (Vibrator) getSystemService(VIBRATOR_SERVICE);
    }

    private void createNotificationChannel() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            NotificationChannel ch = new NotificationChannel(
                    CHANNEL_ID, "サキヨミ予測アラート", NotificationManager.IMPORTANCE_HIGH);
            nm.createNotificationChannel(ch);
        }
    }

    private void postLocalNotification(String title, String body) {
        if (Build.VERSION.SDK_INT >= 33
                && checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                != PackageManager.PERMISSION_GRANTED) {
            return;
        }
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm == null) return;
        Notification n = new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_dialog_info)
                .setContentTitle(title)
                .setContentText(body)
                .setAutoCancel(true)
                .build();
        nm.notify((int) (System.currentTimeMillis() & 0x7FFF), n);
    }
}
