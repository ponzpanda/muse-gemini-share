package app.muse.sakiyomi;

import android.app.Activity;
import android.app.PictureInPictureParams;
import android.content.Intent;
import android.content.SharedPreferences;
import android.content.pm.PackageInfo;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;
import android.util.Rational;
import android.view.Gravity;
import android.view.View;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.Button;
import android.widget.FrameLayout;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.TextView;

import java.net.HttpURLConnection;
import java.net.URL;
import java.text.SimpleDateFormat;
import java.util.Date;
import java.util.List;
import java.util.ArrayList;
import java.util.Iterator;
import java.util.Calendar;
import java.util.Locale;
import java.util.TimeZone;

/**
 * Sakiyomi BTC Predictor v4.1
 * - Rolling 1-minute main prediction (t -> t+60s) + 5-minute boundary sub prediction
 * - Empirical Lag-Resilience Status (verified on 45,000 Binance + 9,000 Coinbase 1m bars):
 *   1) "即チャンス" (0-10s elapsed, >= threshold, not exhausted)
 *   2) "まだ間に合う" (MTF confluence: live 1m >= 55% AND 5m same dir >= 53%)
 *   3) "ピンチ・見送り" (live 1m dropped < 54% or reversed < 50% or exhausted)
 */
public class MainActivity extends Activity implements BinanceClient.Listener {
    private static final String WORKER_BASE = "https://sakiyomi-btc-alert.ponzpandapple.workers.dev";
    private static final int REQ_SETTINGS = 101;
    private static final String FALLBACK_VERSION_NAME = "4.18.2";

    private String appVersionName = FALLBACK_VERSION_NAME;
    private SharedPreferences prefs;
    private BinanceClient client;
    private final Handler uiHandler = new Handler(Looper.getMainLooper());

    // Normal UI
    private ScrollView normalScroll;
    private TextView roundHeaderView;
    private TextView statsView;
    private TextView statusConnView;
    private LinearLayout heroCard1m;
    private TextView tierBadge1m;
    private TextView lagStatusBadge;
    private TextView dirView1m;
    private TextView probView1m;
    private TextView priceView;
    private TextView latchInfoView;
    private Button unlockBtn;
    private TextView detailView1m;
    private LinearLayout subCard5m;
    private TextView subHeader5m;
    private TextView subDirProb5m;
    private TextView subDetail5m;
    private SlotEffectView slotEffectView;

    // PiP Compact UI
    private LinearLayout pipContainer;
    private TextView pipHeaderPrice;
    private LinearLayout pipBox1m;
    private TextView pipTitle1m;
    private TextView pipVal1m;
    private TextView pipLag1m;
    private LinearLayout pipBox5m;
    private TextView pipTitle5m;
    private TextView pipVal5m;

    private List<ModelEngine.Candle> latestCandles;
    private String latestSource = "接続準備中";
    private boolean isStreamingActive = false;

    // Rolling 1m Signal Latch State
    private boolean latchActive = false;
    private String latchDir = "UP";
    private double latchProbPct = 0.0;
    private double latchProb5mPct = 0.0;
    private long lastEvaluatedClosedOpenMs = 0L;
    private double latchAnchorPrice = 0.0;
    private long latchStartMs = 0L;
    private long latchTargetMs = 0L;
    private boolean pinchAlertedThisLatch = false;
    private boolean latchAnchorLocked = false;
    private int latchDelaySec = 7;
    private long lastLatchSettledMs = 0L;
    private int latchGrade = 0; // 4:金 3:銀 2:銅 1:緑 0:赤
    // v4.18: 通知Tier。GOLD_SUSTAINED=上位Tier (従来の持続確認GOLD)、BASELINE=主役Tier (旧メインルール)
    private String latchReason = "GOLD_SUSTAINED";
    private boolean latchIsBaseline = false;
    private static final class ShadowPending {
        String reason, dir;
        double prob1m, prob5m, anchorPrice;
        long lockMs, targetMs;
        boolean anchorLocked;
    }
    private final ArrayList<ShadowPending> shadowPendings = new ArrayList<>();
    private long lastShadowMs = 0L;

    private int computeGrade(double p1Pct, double p5Pct, boolean agree, boolean nonExh) {
        if (!agree || !nonExh) return 0;
        if (p1Pct >= 57.5 && p5Pct >= 54.0) return 4; // 金
        if (p1Pct >= 56.5 && p5Pct >= 53.5) return 3; // 銀
        if (p1Pct >= 56.0 && p5Pct >= 53.0) return 2; // 銅
        if (p1Pct >= 55.5 && p5Pct >= 53.0) return 1; // 緑
        return 0; // 赤
    }
    private String lastResultBanner = "";

    // Exhaustion tracking (count consecutive closed minutes with >=55% in same dir)
    private String lastMinuteKey = "";
    private String prevMinuteDir = "";
    private int consecStrongMinutes = 0;

    // 5m boundary round tracking
    private String tracked5mKey = "";
    private boolean alerted5mThisRound = false;
    private long lastHeartbeatMs = 0L;
    private boolean clientRunning = false;

    private boolean isQuietHoursJst() {
        if (!prefs.getBoolean(SettingsActivity.KEY_QUIET_HOURS, true)) return false;
        Calendar cal = Calendar.getInstance(TimeZone.getTimeZone("Asia/Tokyo"));
        int h = cal.get(Calendar.HOUR_OF_DAY);
        return h >= 0 && h < 7;
    }

    private final SimpleDateFormat hmsFmt = new SimpleDateFormat("HH:mm:ss", Locale.JAPAN);

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            if (isStreamingActive) {
                boolean quiet = isQuietHoursJst();
                if (quiet) {
                    if (clientRunning) {
                        clientRunning = false;
                        client.stop();
                        sendHeartbeat(true);
                    }
                    if (statusConnView != null) statusConnView.setText("深夜休止中 (0:00〜7:00 JST)");
                    uiHandler.postDelayed(this, 5000);
                    return;
                } else if (!clientRunning) {
                    clientRunning = true;
                    client.start();
                    lastHeartbeatMs = System.currentTimeMillis();
                    sendHeartbeat(false);
                }
            }
            refreshRoundAndReeval();
            long now = System.currentTimeMillis();
            if (isStreamingActive && clientRunning && (now - lastHeartbeatMs) >= 120000L) {
                lastHeartbeatMs = now;
                sendHeartbeat(false);
            }
            uiHandler.postDelayed(this, 1000);
        }
    };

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
        appVersionName = resolveAppVersionName();
        hmsFmt.setTimeZone(TimeZone.getTimeZone("Asia/Tokyo"));
        prefs = getSharedPreferences(SettingsActivity.PREFS, MODE_PRIVATE);
        lastLatchSettledMs = prefs.getLong("last_latch_settled_ms", 0L);
        lastShadowMs = prefs.getLong("last_shadow_ms", 0L);

        FrameLayout rootOverlay = new FrameLayout(this);
        rootOverlay.setBackgroundColor(0xFF0B0F19);

        normalScroll = new ScrollView(this);
        normalScroll.setClipToPadding(false);

        LinearLayout column = new LinearLayout(this);
        column.setOrientation(LinearLayout.VERTICAL);
        column.setPadding(dp(16), dp(14), dp(16), dp(24));

        buildTopBar(column);
        buildHeroCard1m(column);
        buildSubCard5m(column);

        FrameLayout frame = new FrameLayout(this);
        int maxW = Math.min(getResources().getDisplayMetrics().widthPixels, dp(600));
        frame.addView(column, new FrameLayout.LayoutParams(
                maxW, FrameLayout.LayoutParams.WRAP_CONTENT, Gravity.CENTER_HORIZONTAL));
        normalScroll.addView(frame);

        rootOverlay.addView(normalScroll, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        slotEffectView = new SlotEffectView(this);
        FrameLayout.LayoutParams slotLp = new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT);
        slotLp.topMargin = dp(86);
        rootOverlay.addView(slotEffectView, slotLp);

        buildPipOverlay(rootOverlay);

        setupEdgeToEdge(normalScroll);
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

    private void buildTopBar(LinearLayout root) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setPadding(dp(14), dp(12), dp(14), dp(12));
        card.setBackground(roundedBg(0xFF151C2C, 18, 0xFF263248));

        LinearLayout navRow = new LinearLayout(this);
        navRow.setOrientation(LinearLayout.HORIZONTAL);
        navRow.setGravity(Gravity.CENTER_VERTICAL);

        Button settingsBtn = new Button(this);
        settingsBtn.setText("⚙ 設定");
        settingsBtn.setTextSize(12);
        settingsBtn.setTextColor(0xFFE2E8F0);
        settingsBtn.setBackground(roundedBg(0xFF1E293B, 10, 0xFF334155));
        settingsBtn.setPadding(dp(12), dp(6), dp(12), dp(6));
        settingsBtn.setOnClickListener(v -> {
            Intent i = new Intent(this, SettingsActivity.class);
            startActivityForResult(i, REQ_SETTINGS);
        });
        navRow.addView(settingsBtn);

        TextView titleTv = new TextView(this);
        titleTv.setText("サキヨミ BTC v" + appVersionName);
        titleTv.setTextSize(14);
        titleTv.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        titleTv.setTextColor(0xFFCBD5E1);
        titleTv.setGravity(Gravity.CENTER);
        navRow.addView(titleTv, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        Button pipBtn = new Button(this);
        pipBtn.setText("小窓(PiP)");
        pipBtn.setTextSize(12);
        pipBtn.setTextColor(0xFFFFFFFF);
        pipBtn.setBackground(roundedBg(0xFF059669, 10, 0xFFFACC15));
        pipBtn.setPadding(dp(12), dp(6), dp(12), dp(6));
        pipBtn.setOnClickListener(v -> enterPip());
        navRow.addView(pipBtn);

        card.addView(navRow);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        row.setGravity(Gravity.CENTER_VERTICAL);
        LinearLayout.LayoutParams rLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        rLp.topMargin = dp(10);

        roundHeaderView = new TextView(this);
        roundHeaderView.setText("ローリング1分枠（チャンス/ピンチ判定）");
        roundHeaderView.setTextSize(13);
        roundHeaderView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        roundHeaderView.setTextColor(0xFFF1F5F9);
        row.addView(roundHeaderView, new LinearLayout.LayoutParams(
                0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        statsView = new TextView(this);
        statsView.setText("0勝0敗");
        statsView.setTextSize(13);
        statsView.setTypeface(Typeface.MONOSPACE);
        statsView.setTextColor(0xFF38BDF8);
        row.addView(statsView);
        card.addView(row, rLp);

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

    private void buildHeroCard1m(LinearLayout root) {
        heroCard1m = new LinearLayout(this);
        heroCard1m.setOrientation(LinearLayout.VERTICAL);
        heroCard1m.setGravity(Gravity.CENTER_HORIZONTAL);
        heroCard1m.setPadding(dp(20), dp(18), dp(20), dp(18));
        heroCard1m.setBackground(roundedBg(0xFF1F1218, 22, 0xFFFB7185));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        TextView label = new TextView(this);
        label.setText("メイン：ローリング1分後予測（9特徴量）");
        label.setTextSize(12);
        label.setTextColor(0xFFCBD5E1);
        heroCard1m.addView(label);

        LinearLayout badgeRow = new LinearLayout(this);
        badgeRow.setOrientation(LinearLayout.HORIZONTAL);
        badgeRow.setGravity(Gravity.CENTER);
        LinearLayout.LayoutParams brLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        brLp.topMargin = dp(8);

        tierBadge1m = new TextView(this);
        tierBadge1m.setText("待機中");
        tierBadge1m.setTextSize(12);
        tierBadge1m.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        tierBadge1m.setTextColor(0xFFFECACA);
        tierBadge1m.setPadding(dp(12), dp(5), dp(12), dp(5));
        tierBadge1m.setBackground(roundedBg(0xFF4C0519, 16, 0xFFFB7185));
        badgeRow.addView(tierBadge1m);

        lagStatusBadge = new TextView(this);
        lagStatusBadge.setText("待機中");
        lagStatusBadge.setTextSize(12);
        lagStatusBadge.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        lagStatusBadge.setTextColor(0xFFE2E8F0);
        lagStatusBadge.setPadding(dp(12), dp(5), dp(12), dp(5));
        lagStatusBadge.setBackground(roundedBg(0xFF1E293B, 16, 0xFF475569));
        LinearLayout.LayoutParams lbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lbLp.leftMargin = dp(8);
        badgeRow.addView(lagStatusBadge, lbLp);

        heroCard1m.addView(badgeRow, brLp);

        dirView1m = new TextView(this);
        dirView1m.setText("―");
        dirView1m.setTextSize(42);
        dirView1m.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        dirView1m.setTextColor(0xFFF1F5F9);
        LinearLayout.LayoutParams dLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        dLp.topMargin = dp(10);
        heroCard1m.addView(dirView1m, dLp);

        probView1m = new TextView(this);
        probView1m.setText("--.-%");
        probView1m.setTextSize(50);
        probView1m.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        probView1m.setTextColor(0xFFF1F5F9);
        heroCard1m.addView(probView1m);

        priceView = new TextView(this);
        priceView.setText("$--,---.--");
        priceView.setTextSize(19);
        priceView.setTypeface(Typeface.MONOSPACE);
        priceView.setTextColor(0xFFCBD5E1);
        LinearLayout.LayoutParams pLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pLp.topMargin = dp(4);
        heroCard1m.addView(priceView, pLp);

        latchInfoView = new TextView(this);
        latchInfoView.setText("シグナル待機中");
        latchInfoView.setTextSize(12);
        latchInfoView.setGravity(Gravity.CENTER);
        latchInfoView.setTextColor(0xFFFDE68A);
        LinearLayout.LayoutParams liLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        liLp.topMargin = dp(8);
        heroCard1m.addView(latchInfoView, liLp);

        unlockBtn = new Button(this);
        unlockBtn.setText("固定を解除して次のシグナルへ");
        unlockBtn.setTextSize(11);
        unlockBtn.setTextColor(0xFFE2E8F0);
        unlockBtn.setBackground(roundedBg(0xFF1E293B, 10, 0xFF475569));
        unlockBtn.setVisibility(View.GONE);
        LinearLayout.LayoutParams uLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        uLp.topMargin = dp(8);
        unlockBtn.setOnClickListener(v -> {
            latchActive = false;
            pinchAlertedThisLatch = false;
            lastLatchSettledMs = System.currentTimeMillis();
            refreshRoundAndReeval();
        });
        heroCard1m.addView(unlockBtn, uLp);

        detailView1m = new TextView(this);
        detailView1m.setText("特徴量計算待機中");
        detailView1m.setTextSize(12);
        detailView1m.setGravity(Gravity.CENTER);
        detailView1m.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams dtLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        dtLp.topMargin = dp(8);
        heroCard1m.addView(detailView1m, dtLp);

        root.addView(heroCard1m, lp);
    }

    private void buildSubCard5m(LinearLayout root) {
        subCard5m = new LinearLayout(this);
        subCard5m.setOrientation(LinearLayout.VERTICAL);
        subCard5m.setPadding(dp(16), dp(14), dp(16), dp(14));
        subCard5m.setBackground(roundedBg(0xFF1F1218, 18, 0xFFFB7185));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        subHeader5m = new TextView(this);
        subHeader5m.setText("サブ：5分枠（--:--締切 / 残 --:--）");
        subHeader5m.setTextSize(12);
        subHeader5m.setTextColor(0xFFCBD5E1);
        subCard5m.addView(subHeader5m);

        subDirProb5m = new TextView(this);
        subDirProb5m.setText("―  --.-%");
        subDirProb5m.setTextSize(26);
        subDirProb5m.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        subDirProb5m.setTextColor(0xFFF1F5F9);
        LinearLayout.LayoutParams spLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        spLp.topMargin = dp(4);
        subCard5m.addView(subDirProb5m, spLp);

        subDetail5m = new TextView(this);
        subDetail5m.setText("7特徴量計算待機中");
        subDetail5m.setTextSize(11);
        subDetail5m.setTextColor(0xFF94A3B8);
        subCard5m.addView(subDetail5m);

        root.addView(subCard5m, lp);
    }

    private void buildPipOverlay(FrameLayout rootOverlay) {
        pipContainer = new LinearLayout(this);
        pipContainer.setOrientation(LinearLayout.VERTICAL);
        pipContainer.setBackgroundColor(0xFF0B0F19);
        pipContainer.setPadding(dp(8), dp(6), dp(8), dp(6));
        pipContainer.setVisibility(View.GONE);

        pipHeaderPrice = new TextView(this);
        pipHeaderPrice.setText("BTC $--,---");
        pipHeaderPrice.setTextSize(10);
        pipHeaderPrice.setTypeface(Typeface.MONOSPACE);
        pipHeaderPrice.setTextColor(0xFFFBBF24);
        pipHeaderPrice.setGravity(Gravity.CENTER);
        pipContainer.addView(pipHeaderPrice);

        LinearLayout row = new LinearLayout(this);
        row.setOrientation(LinearLayout.HORIZONTAL);
        LinearLayout.LayoutParams rLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, 0, 1f);
        rLp.topMargin = dp(4);

        pipBox1m = new LinearLayout(this);
        pipBox1m.setOrientation(LinearLayout.VERTICAL);
        pipBox1m.setGravity(Gravity.CENTER);
        pipBox1m.setPadding(dp(6), dp(3), dp(6), dp(3));
        pipBox1m.setBackground(roundedBg(0xFF33050F, 10, 0xFFFB7185));

        pipTitle1m = new TextView(this);
        pipTitle1m.setText("1分ローリング");
        pipTitle1m.setTextSize(10);
        pipTitle1m.setTextColor(0xFFE2E8F0);
        pipBox1m.addView(pipTitle1m);

        pipVal1m = new TextView(this);
        pipVal1m.setText("-- --%");
        pipVal1m.setTextSize(15);
        pipVal1m.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        pipVal1m.setTextColor(0xFFFDA4AF);
        pipBox1m.addView(pipVal1m);

        pipLag1m = new TextView(this);
        pipLag1m.setText("待機");
        pipLag1m.setTextSize(10);
        pipLag1m.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        pipLag1m.setTextColor(0xFFCBD5E1);
        pipBox1m.addView(pipLag1m);
        row.addView(pipBox1m, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f));

        View gap = new View(this);
        row.addView(gap, new LinearLayout.LayoutParams(dp(6), 1));

        pipBox5m = new LinearLayout(this);
        pipBox5m.setOrientation(LinearLayout.VERTICAL);
        pipBox5m.setGravity(Gravity.CENTER);
        pipBox5m.setPadding(dp(6), dp(3), dp(6), dp(3));
        pipBox5m.setBackground(roundedBg(0xFF33050F, 10, 0xFFFB7185));

        pipTitle5m = new TextView(this);
        pipTitle5m.setText("5分枠 残--:--");
        pipTitle5m.setTextSize(10);
        pipTitle5m.setTextColor(0xFFE2E8F0);
        pipBox5m.addView(pipTitle5m);

        pipVal5m = new TextView(this);
        pipVal5m.setText("-- --%");
        pipVal5m.setTextSize(15);
        pipVal5m.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        pipVal5m.setTextColor(0xFFFDA4AF);
        pipBox5m.addView(pipVal5m);
        row.addView(pipBox5m, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.MATCH_PARENT, 1f));

        pipContainer.addView(row, rLp);
        rootOverlay.addView(pipContainer, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
    }

    private void enterPip() {
        if (Build.VERSION.SDK_INT >= 26) {
            PictureInPictureParams params = new PictureInPictureParams.Builder()
                    .setAspectRatio(new Rational(16, 9))
                    .build();
            enterPictureInPictureMode(params);
        }
    }

    @Override
    protected void onUserLeaveHint() {
        super.onUserLeaveHint();
        if (prefs.getBoolean(SettingsActivity.KEY_AUTO_PIP, true) && !isInPictureInPictureMode()) {
            enterPip();
        }
    }

    @Override
    public void onPictureInPictureModeChanged(boolean isInPictureInPictureMode, Configuration newConfig) {
        super.onPictureInPictureModeChanged(isInPictureInPictureMode, newConfig);
        updatePipLayout(isInPictureInPictureMode);
    }

    private void updatePipLayout(boolean isPip) {
        if (isPip) {
            normalScroll.setVisibility(View.GONE);
            slotEffectView.setVisibility(View.GONE);
            pipContainer.setVisibility(View.VISIBLE);
        } else {
            pipContainer.setVisibility(View.GONE);
            normalScroll.setVisibility(View.VISIBLE);
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_SETTINGS && resultCode == RESULT_OK && data != null
                && data.getBooleanExtra(SettingsActivity.EXTRA_TEST_HIT, false)) {
            triggerHapticsAndSound(4);
            slotEffectView.playHit(4, "UP", 58.6);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        updatePipLayout(isInPictureInPictureMode());
        startStreamingAndHeartbeat();
    }

    @Override
    protected void onPause() {
        super.onPause();
        if (!isInPictureInPictureMode()) {
            stopStreamingAndHeartbeat();
        }
    }

    @Override
    protected void onStop() {
        super.onStop();
        if (!isInPictureInPictureMode()) {
            stopStreamingAndHeartbeat();
        }
    }

    @Override
    protected void onDestroy() {
        stopStreamingAndHeartbeat();
        if (slotEffectView != null) {
            slotEffectView.skip();
        }
        super.onDestroy();
    }

    private void startStreamingAndHeartbeat() {
        if (!isStreamingActive) {
            isStreamingActive = true;
            if (!isQuietHoursJst()) {
                clientRunning = true;
                client.start();
                lastHeartbeatMs = System.currentTimeMillis();
                sendHeartbeat(false);
            } else {
                clientRunning = false;
            }
            uiHandler.post(ticker);
        }
    }

    private void stopStreamingAndHeartbeat() {
        if (isStreamingActive) {
            isStreamingActive = false;
            uiHandler.removeCallbacks(ticker);
            if (clientRunning) {
                clientRunning = false;
                client.stop();
                sendHeartbeat(true);
            }
            releaseTone();
        }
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
        return FALLBACK_VERSION_NAME;
    }

    private static String escapeJsonStr(String s) {
        if (s == null) return "";
        return s.replace("\\", "\\\\").replace("\"", "\\\"").replace("\n", " ").replace("\r", " ");
    }

    private void postIngestLog(String kind, String reason, String dir, double prob1m, double prob5m,
                               double price, double exitPrice, boolean won) {
        final String ver = escapeJsonStr(appVersionName);
        final String safeKind = escapeJsonStr(kind);
        final String safeReason = escapeJsonStr(reason);
        final String safeDir = escapeJsonStr(dir);
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                URL u = new URL(WORKER_BASE + "/ingest");
                conn = (HttpURLConnection) u.openConnection();
                conn.setRequestMethod("POST");
                conn.setRequestProperty("Content-Type", "application/json");
                conn.setDoOutput(true);
                conn.setConnectTimeout(4000);
                conn.setReadTimeout(4000);
                String payload = String.format(Locale.US,
                        "{\"kind\":\"%s\",\"reason\":\"%s\",\"dir\":\"%s\",\"prob1m\":%.1f,\"prob5m\":%.1f,\"price\":%.2f,\"exitPrice\":%.2f,\"won\":%s,\"source\":\"android_v%s\"}",
                        safeKind, safeReason, safeDir, prob1m, prob5m, price, exitPrice, won ? "true" : "false", ver);
                try (java.io.OutputStream os = conn.getOutputStream()) {
                    os.write(payload.getBytes(java.nio.charset.StandardCharsets.UTF_8));
                }
                conn.getResponseCode();
            } catch (Exception ignored) {
            } finally {
                if (conn != null) { try { conn.disconnect(); } catch (Exception ignored) {} }
            }
        }, "sakiyomi-ingest").start();
    }

    private void sendHeartbeat(boolean off) {
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                URL u = new URL(WORKER_BASE + (off ? "/heartbeat?off=1" : "/heartbeat"));
                conn = (HttpURLConnection) u.openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(4000);
                conn.setReadTimeout(4000);
                conn.getResponseCode();
            } catch (Exception ignored) {
            } finally {
                if (conn != null) {
                    try { conn.disconnect(); } catch (Exception ignored) {}
                }
            }
        }, "sakiyomi-hb").start();
    }

    @Override
    public void onCandlesUpdated(List<ModelEngine.Candle> candles, String source) {
        uiHandler.post(() -> {
            this.latestCandles = candles;
            this.latestSource = source;
            refreshRoundAndReeval();
        });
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
        ModelEngine.RoundInfo rd5m = ModelEngine.computeRound5m(now);
        if (!rd5m.deadlineStr.equals(tracked5mKey)) {
            tracked5mKey = rd5m.deadlineStr;
            alerted5mThisRound = false;
        }

        int wins = prefs.getInt(SettingsActivity.KEY_WINS, 0);
        int losses = prefs.getInt(SettingsActivity.KEY_LOSSES, 0);
        int total = wins + losses;
        double wr = total > 0 ? (wins * 100.0 / total) : 0.0;
        statsView.setText(total > 0
                ? String.format(Locale.US, "%d勝%d敗 (%.0f%%)", wins, losses, wr)
                : "0勝0敗");

        if (latestCandles == null || latestCandles.size() < 66) return;
        ModelEngine.Candle newestCandle = latestCandles.get(latestCandles.size() - 1);
        if ((now - newestCandle.openTimeMs) > 180000L) {
            if (statusConnView != null) statusConnView.setText("最新データ再同期中...");
            return;
        }
        double livePrice = newestCandle.close;
        List<ModelEngine.Candle> closedCandles = latestCandles.subList(0, latestCandles.size() - 1);
        ModelEngine.Candle lastClosedCandle = closedCandles.get(closedCandles.size() - 1);
        boolean isFresh00sBoundary = (lastClosedCandle.openTimeMs != lastEvaluatedClosedOpenMs)
                && ((now - (lastClosedCandle.openTimeMs + 60000L)) <= 12000L);

        ModelEngine.Prediction p1 = ModelEngine.analyze1m(closedCandles, latestSource, now);
        ModelEngine.Prediction prevP1 = ModelEngine.analyze1m(closedCandles.subList(0, closedCandles.size() - 1), latestSource, now - 60000L);
        boolean sustained2m = prevP1.direction.equals(p1.direction) && prevP1.winProbPct >= 55.0;
        ModelEngine.Prediction p5 = ModelEngine.analyze5m(closedCandles, latestSource, now);

        // Track consecutive minutes for exhaustion check
        String minuteKey = String.valueOf(now / 60000L);
        if (!minuteKey.equals(lastMinuteKey)) {
            lastMinuteKey = minuteKey;
            if (p1.winProbPct >= 55.0) {
                if (p1.direction.equals(prevMinuteDir)) {
                    consecStrongMinutes++;
                } else {
                    prevMinuteDir = p1.direction;
                    consecStrongMinutes = 1;
                }
            } else {
                prevMinuteDir = "";
                consecStrongMinutes = 0;
            }
        }
        int dirSign1m = "UP".equals(p1.direction) ? 1 : -1;
        boolean isExhausted = (p1.clv * dirSign1m > 0.85) || (Math.abs(p1.ret1m) > 0.0022);

        double thresholdPct = prefs.getFloat(SettingsActivity.KEY_THRESHOLD, 57.5f);
        int targetMode = prefs.getInt(SettingsActivity.KEY_TARGET_MODE, 0);

        // Lock Sakiyomi entry anchor price after entry delay (default +7s)
        if (latchActive && !latchAnchorLocked) {
            if ((now - latchStartMs) >= latchDelaySec * 1000L) {
                latchAnchorPrice = livePrice;
                latchAnchorLocked = true;
            } else {
                latchAnchorPrice = livePrice;
            }
        }

        // Settle active rolling 1m latch if target time reached
        if (latchActive && now >= latchTargetMs) {
            boolean won = "UP".equals(latchDir) ? (livePrice > latchAnchorPrice) : (livePrice < latchAnchorPrice); // v4.17.1 (A-01 fix): tie = loss
            if (won) wins++; else losses++;
            SimpleDateFormat jstFmt = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US);
            jstFmt.setTimeZone(TimeZone.getTimeZone("Asia/Tokyo"));
            String csvRow = String.format(Locale.US, "%s,%s,%.2f,%.2f,%s,%s",
                    jstFmt.format(new Date(now)), latchDir, latchAnchorPrice, livePrice, won ? "WIN" : "LOSS",
                    latchIsBaseline ? "BASE" : "GOLD");
            String existingCsv = prefs.getString(SettingsActivity.KEY_HISTORY_CSV, "");
            String minKey = jstFmt.format(new Date(now)).substring(0, 16);
            String anchorStr = String.format(Locale.US, "%.2f", latchAnchorPrice);
            boolean dupReal = false;
            if (!existingCsv.isEmpty()) {
                String[] prevLines = existingCsv.split("\n");
                for (int i = Math.max(0, prevLines.length - 5); i < prevLines.length; i++) {
                    if (prevLines[i].startsWith(minKey) && prevLines[i].contains("," + latchDir + "," + anchorStr + ",")) {
                        dupReal = true;
                        break;
                    }
                }
            }
            if (!dupReal) {
                String updatedCsv = existingCsv.isEmpty() ? csvRow : (existingCsv + "\n" + csvRow);
            String[] linesArr = updatedCsv.split("\n");
            if (linesArr.length > 2000) {
                StringBuilder sb = new StringBuilder();
                for (int i = linesArr.length - 2000; i < linesArr.length; i++) {
                    if (sb.length() > 0) sb.append("\n");
                    sb.append(linesArr[i]);
                }
                updatedCsv = sb.toString();
            }
                prefs.edit()
                        .putInt(SettingsActivity.KEY_WINS, wins)
                        .putInt(SettingsActivity.KEY_LOSSES, losses)
                        .putString(SettingsActivity.KEY_HISTORY_CSV, updatedCsv)
                        .putLong("last_latch_settled_ms", now)
                        .apply();
                lastLatchSettledMs = now;
                postIngestLog("log", latchReason, latchDir, latchProbPct, latchProb5mPct, latchAnchorPrice, livePrice, won);
            }
            lastResultBanner = String.format(Locale.US, "前回結果: %s (%s $%,.2f → $%,.2f)",
                    won ? "○ 的中" : "× 不的中", latchDir, latchAnchorPrice, livePrice);
            latchActive = false;
            pinchAlertedThisLatch = false;
        }

        boolean mtfBoostOn = prefs.getBoolean(SettingsActivity.KEY_MTF_BOOST, true);
        boolean mtfAgreeLive = p5.direction.equals(p1.direction) && p5.winProbPct >= 54.0;
        int liveGrade = computeGrade(p1.winProbPct, p5.winProbPct, p5.direction.equals(p1.direction), !isExhausted);
        double effectiveThreshold = Math.max(57.5, thresholdPct);
        boolean boostedHit1m = mtfBoostOn && liveGrade >= 4 && p1.winProbPct >= effectiveThreshold && sustained2m; // v4.17.1: boost path also respects the user threshold setting
        boolean strictNonExhHit = (p1.winProbPct >= effectiveThreshold) && !isExhausted && mtfAgreeLive && sustained2m;
        boolean liveHit1m = strictNonExhHit || boostedHit1m;
        // v4.18: BASELINE (主役Tier) = 旧メインルール。1分>=56% + 5分>=53% + 同方向 + 非出尽くし (持続確認なし、Worker の baseline 記録と同一定義)
        boolean baselineHit = p1.winProbPct >= 56.0 && p5.winProbPct >= 53.0
                && p5.direction.equals(p1.direction) && !isExhausted;
        boolean cooldownPassed = (now - lastLatchSettledMs) >= 180000L;

        // Resolve pending shadow logs (+7s anchor -> +67s virtual settlement)
        if (!shadowPendings.isEmpty()) {
            Iterator<ShadowPending> it = shadowPendings.iterator();
            while (it.hasNext()) {
                ShadowPending sp = it.next();
                if (!sp.anchorLocked) {
                    sp.anchorPrice = livePrice;
                    if (now >= sp.lockMs) sp.anchorLocked = true;
                }
                if (now >= sp.targetMs) {
                    boolean sWon = "UP".equals(sp.dir) ? (livePrice > sp.anchorPrice) : (livePrice < sp.anchorPrice); // v4.17.1 (A-01 fix): tie = loss
                    SimpleDateFormat jstFmtS = new SimpleDateFormat("yyyy-MM-dd HH:mm:ss", Locale.US);
                    jstFmtS.setTimeZone(TimeZone.getTimeZone("Asia/Tokyo"));
                    String row = String.format(Locale.US, "%s,%s,%s,%.1f,%.1f,%.2f,%.2f,%s",
                            jstFmtS.format(new Date(now)), sp.reason, sp.dir, sp.prob1m, sp.prob5m,
                            sp.anchorPrice, livePrice, sWon ? "WIN" : "LOSS");
                    String ex = prefs.getString(SettingsActivity.KEY_SHADOW_CSV, "");
                    String sMinKey = jstFmtS.format(new Date(now)).substring(0, 16);
                    String sAnchorStr = String.format(Locale.US, "%.2f", sp.anchorPrice);
                    boolean dupSh = false;
                    if (!ex.isEmpty()) {
                        String[] pSh = ex.split("\n");
                        for (int k = Math.max(0, pSh.length - 5); k < pSh.length; k++) {
                            if (pSh[k].startsWith(sMinKey) && pSh[k].contains("," + sAnchorStr + ",")) {
                                dupSh = true;
                                break;
                            }
                        }
                    }
                    if (!dupSh) {
                        String upd = ex.isEmpty() ? row : (ex + "\n" + row);
                    String[] arr = upd.split("\n");
                    if (arr.length > 2000) {
                        StringBuilder sb = new StringBuilder();
                        for (int k = arr.length - 2000; k < arr.length; k++) {
                            if (sb.length() > 0) sb.append("\n");
                            sb.append(arr[k]);
                        }
                        upd = sb.toString();
                    }
                        prefs.edit().putString(SettingsActivity.KEY_SHADOW_CSV, upd).apply();
                        postIngestLog("shadow", sp.reason, sp.dir, sp.prob1m, sp.prob5m, sp.anchorPrice, livePrice, sWon);
                    }
                    it.remove();
                }
            }
        }

        // v4.17: Evaluate & trigger on 00s closed-bar boundary only (matching Worker baseline)
        if (isFresh00sBoundary) {
            lastEvaluatedClosedOpenMs = lastClosedCandle.openTimeMs;
            boolean willFireReal = !latchActive && (liveHit1m || baselineHit) && cooldownPassed && (targetMode == 0 || targetMode == 1);
            if (!willFireReal && p1.winProbPct >= 56.0 && (now - lastShadowMs) >= 60000L && shadowPendings.size() < 10) {
                String reason = null;
                if (latchActive || !cooldownPassed) reason = "cooldown";
                else if (!mtfAgreeLive) reason = "no_mtf_agree";
                else if (isExhausted) reason = "exhausted";
                else if (liveGrade < 4) reason = "below_gold";
                else if (!sustained2m) reason = "not_sustained";
                if (reason != null) {
                    lastShadowMs = now;
                    prefs.edit().putLong("last_shadow_ms", now).apply();
                    int dSec = prefs.getInt(SettingsActivity.KEY_ENTRY_DELAY_SEC, 7);
                    ShadowPending sp = new ShadowPending();
                    sp.reason = reason;
                    sp.dir = p1.direction;
                    sp.prob1m = p1.winProbPct;
                    sp.prob5m = p5.winProbPct;
                    sp.anchorPrice = livePrice;
                    sp.lockMs = now + dSec * 1000L;
                    sp.targetMs = sp.lockMs + 60000L;
                    sp.anchorLocked = (dSec <= 0);
                    shadowPendings.add(sp);
                }
            }

            if (!latchActive && (liveHit1m || baselineHit) && cooldownPassed && (targetMode == 0 || targetMode == 1)) {
                // v4.18: GOLD 条件を満たせば上位Tier、そうでなければ BASELINE (主役Tier)
                latchIsBaseline = !liveHit1m;
                latchReason = latchIsBaseline ? "BASELINE" : "GOLD_SUSTAINED";
                latchDelaySec = prefs.getInt(SettingsActivity.KEY_ENTRY_DELAY_SEC, 7);
                latchActive = true;
                latchDir = p1.direction;
                latchProbPct = p1.winProbPct;
                latchProb5mPct = p5.winProbPct;
                latchGrade = 1;
                latchAnchorPrice = livePrice;
                latchAnchorLocked = (latchDelaySec <= 0);
                latchStartMs = now;
                latchTargetMs = now + (latchDelaySec + 60L) * 1000L;
                pinchAlertedThisLatch = false;
                triggerHapticsAndSound(latchIsBaseline ? 2 : 4);
                if (!isInPictureInPictureMode()) {
                    slotEffectView.playHit(latchIsBaseline ? 2 : 4, p1.direction, p1.winProbPct);
                }
            }
        }

        // Empirical Lag-Resilience Status Classification
        // MTF agreement: 5m aligns with target direction at >= 53.0%
        String evalDir = latchActive ? latchDir : p1.direction;
        boolean mtfAgree = p5.direction.equals(evalDir) && p5.winProbPct >= 53.0;
        boolean liveSameDir = p1.direction.equals(evalDir);
        double liveSameProb = liveSameDir ? p1.winProbPct : (100.0 - p1.winProbPct);

        String lagLabel;
        int lagBg;
        int lagStroke;
        int lagTextColor;

        if (latchActive) {
            long elapsedSec = (now - latchStartMs) / 1000L;
            if (!liveSameDir || liveSameProb < 54.0) {
                lagLabel = "⚠ ピンチ・見送り";
                lagBg = 0xFF7F1D1D;
                lagStroke = 0xFFEF4444;
                lagTextColor = 0xFFFECACA;
                if (!pinchAlertedThisLatch) {
                    pinchAlertedThisLatch = true;
                    triggerPinchBeep();
                }
            } else if (mtfAgree && liveSameProb >= 55.0) {
                lagLabel = elapsedSec <= 10 ? "★ 即チャンス" : "◎ まだ間に合う(5m合意)";
                lagBg = elapsedSec <= 10 ? 0xFF2D2204 : 0xFF2B0B14;
                lagStroke = elapsedSec <= 10 ? 0xFFFACC15 : 0xFFFB7185;
                lagTextColor = 0xFFFFFFFF;
            } else if (elapsedSec <= 10 && !isExhausted) {
                lagLabel = "★ 一瞬チャンス(即打ち)";
                lagBg = 0xFF2D2204;
                lagStroke = 0xFFFACC15;
                lagTextColor = 0xFFFFFFFF;
            } else {
                lagLabel = "△ 遅れ注意(一瞬型)";
                lagBg = 0xFF78350F;
                lagStroke = 0xFFFBBF24;
                lagTextColor = 0xFFFEF3C7;
            }
        } else {
            if (liveHit1m && mtfAgree && !isExhausted) {
                lagLabel = "◎ 安定チャンス";
                lagBg = 0xFF2D2204;
                lagStroke = 0xFFFACC15;
                lagTextColor = 0xFFFFFFFF;
            } else if (liveHit1m) {
                lagLabel = "★ 一瞬チャンス";
                lagBg = 0xFF2D2204;
                lagStroke = 0xFFFACC15;
                lagTextColor = 0xFFFFFFFF;
            } else if (p1.winProbPct >= 55.0 && mtfAgree && !isExhausted) {
                lagLabel = "○ 5m合意(準チャンス)";
                lagBg = 0xFF2B0B14;
                lagStroke = 0xFFFB7185;
                lagTextColor = 0xFFE0F2FE;
            } else {
                lagLabel = "待機中";
                lagBg = 0xFF1E293B;
                lagStroke = 0xFF475569;
                lagTextColor = 0xFF94A3B8;
            }
        }

        int goldBg = 0xFF2D2204;
        int goldStroke = 0xFFFACC15;
        int goldText = 0xFFFDE047;
        int redBg = 0xFF2B0B14;
        int redStroke = 0xFFFB7185;
        int redText = 0xFFFB7185;

        int[] gBg     = {redBg, goldBg};
        int[] gStroke = {redStroke, goldStroke};
        int[] gText   = {redText, goldText};
        String[] gNames = {"赤：見送り・待機", "★ 金：賭け推奨"};

        String showDir = latchActive ? latchDir : p1.direction;
        double showProb = latchActive ? latchProbPct : p1.winProbPct;
        boolean isPinchNow = latchActive && (!liveSameDir || liveSameProb < 54.0);
        int activeGrade = isPinchNow ? 0 : (latchActive ? 1 : ((liveHit1m && cooldownPassed) ? 1 : 0));

        heroCard1m.setBackground(roundedBg(gBg[activeGrade], 22, gStroke[activeGrade]));
        dirView1m.setText("UP".equals(showDir) ? "↑ UP 上がる" : "↓ DOWN 下がる");
        dirView1m.setTextColor(gText[activeGrade]);
        probView1m.setText(String.format(Locale.US, "%.1f%%", showProb));
        probView1m.setTextColor(gText[activeGrade]);
        if (!isPinchNow && activeGrade >= 1) {
            lagLabel = gNames[activeGrade];
            lagBg = gBg[activeGrade];
            lagStroke = gStroke[activeGrade];
            lagTextColor = gText[activeGrade];
        }
        priceView.setText(String.format(Locale.US, "$%,.2f", livePrice));

        lagStatusBadge.setText(lagLabel);
        lagStatusBadge.setBackground(roundedBg(lagBg, 16, lagStroke));
        lagStatusBadge.setTextColor(lagTextColor);

        if (latchActive) {
            int remSec = (int) Math.max(0L, (latchTargetMs - now + 999L) / 1000L);
            double diff = livePrice - latchAnchorPrice;
            boolean winningNow = ("UP".equals(latchDir) && diff > 0) || ("DOWN".equals(latchDir) && diff < 0);

            if (!latchAnchorLocked) {
                int lockRem = (int) Math.max(1L, ((latchStartMs + latchDelaySec * 1000L) - now + 999L) / 1000L);
                tierBadge1m.setText(String.format(Locale.US, "⏳ ベット待機 %ds後ロック", lockRem));
                tierBadge1m.setTextColor(0xFFFEF3C7);
                tierBadge1m.setBackground(roundedBg(0xFFB45309, 16, 0));
                latchInfoView.setText(String.format(Locale.US,
                        "サキヨミ受付中 (あと%dsで基準確定) → 判定 %s\n現在ライブ: %s %.1f%% ($%,.2f)",
                        lockRem, hmsFmt.format(new Date(latchTargetMs)),
                        p1.direction, p1.winProbPct, livePrice));
            } else {
                if (latchIsBaseline) {
                    tierBadge1m.setText(String.format(Locale.US, "BASELINE 同期 残 %ds", remSec));
                    tierBadge1m.setTextColor(0xFF1E293B);
                    tierBadge1m.setBackground(roundedBg(0xFFCBD5E1, 16, 0));
                } else {
                    tierBadge1m.setText(String.format(Locale.US, "★ サキヨミ同期 残 %ds", remSec));
                    tierBadge1m.setTextColor(0xFF2D2204);
                    tierBadge1m.setBackground(roundedBg(0xFFFACC15, 16, 0));
                }
                latchInfoView.setText(String.format(Locale.US,
                        "確定基準 $%,.2f (+%ds) → 判定 %s\n現在ライブ: %s %.1f%% | 差 %+.2f (%s)",
                        latchAnchorPrice, latchDelaySec,
                        hmsFmt.format(new Date(latchTargetMs)),
                        p1.direction, p1.winProbPct, diff, winningNow ? "有利" : "不利"));
            }
            latchInfoView.setTextColor((!liveSameDir || liveSameProb < 54.0) ? 0xFFFCA5A5 : 0xFFFDE68A);
            unlockBtn.setVisibility(View.VISIBLE);
        } else {
            tierBadge1m.setText(activeGrade == 1 ? "★ 金 (賭け推奨)" : "赤 (見送り・待機)");
            tierBadge1m.setTextColor(gText[activeGrade]);
            tierBadge1m.setBackground(roundedBg(gBg[activeGrade], 16, gStroke[activeGrade]));
            String prefix = lastResultBanner.isEmpty() ? "" : (lastResultBanner + "\n");
            latchInfoView.setText(prefix + String.format(Locale.US, "GOLD: %.1f%%以上で固定 / BASELINE: 1分56%%+5分53%%合意でも通知", thresholdPct));
            latchInfoView.setTextColor(0xFFCBD5E1);
            unlockBtn.setVisibility(View.GONE);
        }
        detailView1m.setText(p1.summary + "\nソース: " + p1.source);

        // Render 5m Sub Card (Gold only when 5m>=58.0% & 1m same dir >=55.0% & non-exhausted, else Red)
        int dirSign5m = "UP".equals(p5.direction) ? 1 : -1;
        boolean exhausted5m = (p5.clv * dirSign5m > 0.85) || (Math.abs(p5.ret1m) > 0.0022);
        boolean hit5m = p5.winProbPct >= 58.0 && p1.direction.equals(p5.direction) && p1.winProbPct >= 55.0 && !exhausted5m;
        subHeader5m.setText(String.format(Locale.US, "サブ：5分枠（%s締切 / 残 %02d:%02d）",
                rd5m.deadlineStr, rd5m.secondsToDeadline / 60, rd5m.secondsToDeadline % 60));
        subCard5m.setBackground(roundedBg(hit5m ? goldBg : redBg, 18, hit5m ? goldStroke : redStroke));
        subDirProb5m.setText(String.format(Locale.US, "%s  %.1f%%",
                "UP".equals(p5.direction) ? "↑ UP" : "↓ DOWN", p5.winProbPct));
        subDirProb5m.setTextColor(hit5m ? goldText : redText);
        subDetail5m.setText(p5.summary);

        if ((targetMode == 0 || targetMode == 2) && hit5m && !alerted5mThisRound && rd5m.secondsToDeadline <= 15) {
            alerted5mThisRound = true;
            triggerHapticsAndSound(4);
        }

        // Render PiP Compact UI (00s Closed-Bar 1m & 5m, Gold/Red 2-color)
        pipHeaderPrice.setText(String.format(Locale.US, "BTC $%,.0f  |  %d勝%d敗", livePrice, wins, losses));
        pipLag1m.setText(lagLabel);
        pipLag1m.setTextColor(lagTextColor);
        if (latchActive) {
            int remSec = (int) Math.max(0L, (latchTargetMs - now + 999L) / 1000L);
            double diff = livePrice - latchAnchorPrice;
            pipTitle1m.setText(String.format(Locale.US, "1分LOCK 残%ds (%+.0f)", remSec, diff));
            pipVal1m.setText(String.format(Locale.US, "%s %.1f%%", "UP".equals(latchDir) ? "↑" : "↓", latchProbPct));
            pipVal1m.setTextColor(gText[activeGrade]);
            pipBox1m.setBackground(roundedBg(gBg[activeGrade], 10, gStroke[activeGrade]));
        } else {
            pipTitle1m.setText("1分足(00秒基点)");
            pipVal1m.setText(String.format(Locale.US, "%s %.1f%%", "UP".equals(p1.direction) ? "↑" : "↓", p1.winProbPct));
            pipVal1m.setTextColor(gText[activeGrade]);
            pipBox1m.setBackground(roundedBg(gBg[activeGrade], 10, gStroke[activeGrade]));
        }

        pipTitle5m.setText(String.format(Locale.US, "5分枠 残%02d:%02d", rd5m.secondsToDeadline / 60, rd5m.secondsToDeadline % 60));
        pipVal5m.setText(String.format(Locale.US, "%s %.1f%%", "UP".equals(p5.direction) ? "↑" : "↓", p5.winProbPct));
        pipVal5m.setTextColor(hit5m ? goldText : redText);
        pipBox5m.setBackground(roundedBg(hit5m ? goldBg : redBg, 10, hit5m ? goldStroke : redStroke));
    }

    private void triggerHapticsAndSound(int tier) {
        if (prefs.getBoolean(SettingsActivity.KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                // v4.18: 上位Tier (GOLD) は従来の強いパターン、主役Tier (BASELINE) は短い2連
                long[] pat = tier >= 4 ? new long[]{0, 80, 60, 120, 60, 200}
                                       : new long[]{0, 70, 50, 70};
                vib.vibrate(VibrationEffect.createWaveform(pat, -1));
            }
        }
    }

    private void triggerPinchBeep() {
        if (prefs.getBoolean(SettingsActivity.KEY_VIB, true)) {
            Vibrator vib = getVibrator();
            if (vib != null && vib.hasVibrator()) {
                vib.vibrate(VibrationEffect.createOneShot(280, VibrationEffect.DEFAULT_AMPLITUDE));
            }
        }
    }

    private void releaseTone() {
        // v4.17: バイブ専用のため音声再生なし
    }

    private Vibrator getVibrator() {
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = (VibratorManager) getSystemService(VIBRATOR_MANAGER_SERVICE);
            return vm != null ? vm.getDefaultVibrator() : null;
        }
        return (Vibrator) getSystemService(VIBRATOR_SERVICE);
    }
}
