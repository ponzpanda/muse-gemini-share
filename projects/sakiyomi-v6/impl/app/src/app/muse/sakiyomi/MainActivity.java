package app.muse.sakiyomi;

import android.Manifest;
import android.app.Activity;
import android.app.PictureInPictureParams;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.content.res.Configuration;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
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

import org.json.JSONArray;
import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * Sakiyomi v6 thin Android client (v5.0.8 / versionCode 73).
 * - Single screen: server health status, active signal/Tier (GOLD/BASE latch separation),
 *   recent 3-5 settlements, today stats.
 * - Zero local inference, zero Binance WS, zero slot animations.
 * - Primary off-LAN path: ntfy ForegroundService + ntfy cache restore.
 * - Optional LAN/Tailscale helper: /v6/state poll if user sets lan_state_url.
 */
public class MainActivity extends Activity {
    private static final int REQ_NOTIF_PERM = 201;

    private final Handler uiHandler = new Handler(Looper.getMainLooper());
    private boolean receiverRegistered = false;
    private long lastLanPollMs = 0L;

    // Normal UI
    private ScrollView normalScroll;
    private View statusDot;
    private TextView statusText;
    private TextView statusSub;
    private TextView todayStatView;

    private LinearLayout heroCard;
    private TextView heroTierBadge;
    private TextView heroTtlView;
    private TextView heroDirView;
    private TextView heroConfView;
    private TextView heroMetaView;
    private TextView secondaryPillView;

    private LinearLayout settlementsList;

    // PiP compact UI
    private LinearLayout pipContainer;
    private TextView pipHeader;
    private TextView pipMain;
    private TextView pipSub;

    private final BroadcastReceiver stateReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            renderState();
        }
    };

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            renderState();
            maybePollOptionalLanState();
            uiHandler.postDelayed(this, 1000L);
        }
    };

    private int dp(int v) {
        return Math.round(v * getResources().getDisplayMetrics().density);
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

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        requestWindowFeature(Window.FEATURE_NO_TITLE);
        super.onCreate(savedInstanceState);

        FrameLayout root = new FrameLayout(this);
        root.setBackgroundColor(0xFF090D16);

        normalScroll = new ScrollView(this);
        LinearLayout col = new LinearLayout(this);
        col.setOrientation(LinearLayout.VERTICAL);
        col.setPadding(dp(14), dp(14), dp(14), dp(24));

        buildStatusBar(col);
        buildHeroCard(col);
        buildSettlementsCard(col);

        normalScroll.addView(col);
        setupEdgeToEdge(normalScroll);
        root.addView(normalScroll, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));

        buildPipOverlay(root);
        setContentView(root);

        // One-time provisioning via adb intent extra (only while topic unset,
        // so other apps cannot hijack an already-configured install).
        try {
            String provTopic = getIntent() != null ? getIntent().getStringExtra("ntfy_topic") : null;
            SharedPreferences sp0 = StateStore.prefs(this);
            if (provTopic != null && !provTopic.trim().isEmpty()
                    && sp0.getString(StateStore.KEY_NTFY_TOPIC, "").trim().isEmpty()) {
                sp0.edit().putString(StateStore.KEY_NTFY_TOPIC, provTopic.trim()).apply();
            }
        } catch (Exception ignored) {}
        requestNotifPermissionIfNeeded();
        ensureNtfyService();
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

    private void buildStatusBar(LinearLayout parent) {
        LinearLayout bar = new LinearLayout(this);
        bar.setOrientation(LinearLayout.HORIZONTAL);
        bar.setGravity(Gravity.CENTER_VERTICAL);
        bar.setBackground(roundedBg(0xFF121826, 14, 0xFF253047));
        bar.setPadding(dp(12), dp(10), dp(10), dp(10));

        statusDot = new View(this);
        statusDot.setBackground(roundedBg(0xFF64748B, 5, 0));
        LinearLayout.LayoutParams dotLp = new LinearLayout.LayoutParams(dp(10), dp(10));
        dotLp.rightMargin = dp(8);
        bar.addView(statusDot, dotLp);

        LinearLayout textCol = new LinearLayout(this);
        textCol.setOrientation(LinearLayout.VERTICAL);
        statusText = new TextView(this);
        statusText.setText("未受信");
        statusText.setTextSize(13);
        statusText.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        statusText.setTextColor(0xFFF1F5F9);
        textCol.addView(statusText);

        statusSub = new TextView(this);
        statusSub.setText("ntfy待機中");
        statusSub.setTextSize(10);
        statusSub.setTextColor(0xFF94A3B8);
        textCol.addView(statusSub);
        bar.addView(textCol, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        todayStatView = new TextView(this);
        todayStatView.setText("0勝0敗");
        todayStatView.setTextSize(12);
        todayStatView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        todayStatView.setTextColor(0xFFE2E8F0);
        todayStatView.setBackground(roundedBg(0xFF182134, 8, 0xFF253047));
        todayStatView.setPadding(dp(8), dp(5), dp(8), dp(5));
        LinearLayout.LayoutParams stLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        stLp.rightMargin = dp(8);
        bar.addView(todayStatView, stLp);

        Button settingsBtn = new Button(this);
        settingsBtn.setText("⚙");
        settingsBtn.setTextSize(14);
        settingsBtn.setTextColor(0xFFF1F5F9);
        settingsBtn.setBackground(roundedBg(0xFF182134, 9, 0xFF253047));
        settingsBtn.setMinWidth(0);
        settingsBtn.setMinimumWidth(0);
        settingsBtn.setPadding(dp(10), dp(4), dp(10), dp(4));
        settingsBtn.setOnClickListener(v -> startActivity(new Intent(this, SettingsActivity.class)));
        bar.addView(settingsBtn);

        parent.addView(bar);
    }

    private void buildHeroCard(LinearLayout parent) {
        heroCard = new LinearLayout(this);
        heroCard.setOrientation(LinearLayout.VERTICAL);
        heroCard.setBackground(roundedBg(0xFF121826, 20, 0xFF253047));
        heroCard.setPadding(dp(16), dp(18), dp(16), dp(18));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        LinearLayout topRow = new LinearLayout(this);
        topRow.setOrientation(LinearLayout.HORIZONTAL);
        topRow.setGravity(Gravity.CENTER_VERTICAL);

        heroTierBadge = new TextView(this);
        heroTierBadge.setText("待機中");
        heroTierBadge.setTextSize(12);
        heroTierBadge.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        heroTierBadge.setTextColor(0xFFCBD5E1);
        heroTierBadge.setBackground(roundedBg(0xFF1E293B, 10, 0xFF334155));
        heroTierBadge.setPadding(dp(10), dp(4), dp(10), dp(4));
        topRow.addView(heroTierBadge);

        View spacer = new View(this);
        topRow.addView(spacer, new LinearLayout.LayoutParams(0, 1, 1f));

        heroTtlView = new TextView(this);
        heroTtlView.setText("");
        heroTtlView.setTextSize(13);
        heroTtlView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        heroTtlView.setTextColor(0xFFE2E8F0);
        topRow.addView(heroTtlView);
        heroCard.addView(topRow);

        LinearLayout mainRow = new LinearLayout(this);
        mainRow.setOrientation(LinearLayout.HORIZONTAL);
        mainRow.setGravity(Gravity.BOTTOM);
        LinearLayout.LayoutParams mrLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        mrLp.topMargin = dp(14);

        heroDirView = new TextView(this);
        heroDirView.setText("待機中");
        heroDirView.setTextSize(34);
        heroDirView.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        heroDirView.setTextColor(0xFFF1F5F9);
        mainRow.addView(heroDirView, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

        heroConfView = new TextView(this);
        heroConfView.setText("");
        heroConfView.setTextSize(28);
        heroConfView.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        heroConfView.setTextColor(0xFFCBD5E1);
        mainRow.addView(heroConfView);
        heroCard.addView(mainRow, mrLp);

        heroMetaView = new TextView(this);
        heroMetaView.setText("サーバー判定を受信待ち");
        heroMetaView.setTextSize(13);
        heroMetaView.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams hmLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        hmLp.topMargin = dp(10);
        heroCard.addView(heroMetaView, hmLp);

        secondaryPillView = new TextView(this);
        secondaryPillView.setVisibility(View.GONE);
        secondaryPillView.setTextSize(12);
        secondaryPillView.setTextColor(0xFF7DD3FC);
        secondaryPillView.setBackground(roundedBg(0xFF0C2238, 10, 0xFF38BDF8));
        secondaryPillView.setPadding(dp(10), dp(6), dp(10), dp(6));
        LinearLayout.LayoutParams spLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        spLp.topMargin = dp(10);
        heroCard.addView(secondaryPillView, spLp);

        parent.addView(heroCard, lp);
    }

    private void buildSettlementsCard(LinearLayout parent) {
        LinearLayout card = new LinearLayout(this);
        card.setOrientation(LinearLayout.VERTICAL);
        card.setBackground(roundedBg(0xFF121826, 16, 0xFF253047));
        card.setPadding(dp(14), dp(12), dp(14), dp(12));
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(12);

        TextView title = new TextView(this);
        title.setText("直近決済（最新5件）");
        title.setTextSize(12);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        title.setTextColor(0xFF94A3B8);
        card.addView(title);

        settlementsList = new LinearLayout(this);
        settlementsList.setOrientation(LinearLayout.VERTICAL);
        LinearLayout.LayoutParams listLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        listLp.topMargin = dp(8);
        card.addView(settlementsList, listLp);

        parent.addView(card, lp);
    }

    private void buildPipOverlay(FrameLayout root) {
        pipContainer = new LinearLayout(this);
        pipContainer.setOrientation(LinearLayout.VERTICAL);
        pipContainer.setGravity(Gravity.CENTER);
        pipContainer.setBackgroundColor(0xFF090D16);
        pipContainer.setPadding(dp(10), dp(8), dp(10), dp(8));
        pipContainer.setVisibility(View.GONE);

        pipHeader = new TextView(this);
        pipHeader.setText("サキヨミ");
        pipHeader.setTextSize(10);
        pipHeader.setTextColor(0xFF94A3B8);
        pipContainer.addView(pipHeader);

        pipMain = new TextView(this);
        pipMain.setText("待機中");
        pipMain.setTextSize(20);
        pipMain.setTypeface(Typeface.create("sans-serif-black", Typeface.BOLD));
        pipMain.setTextColor(0xFFF1F5F9);
        pipContainer.addView(pipMain);

        pipSub = new TextView(this);
        pipSub.setText("--");
        pipSub.setTextSize(11);
        pipSub.setTextColor(0xFFCBD5E1);
        pipContainer.addView(pipSub);

        root.addView(pipContainer, new FrameLayout.LayoutParams(
                FrameLayout.LayoutParams.MATCH_PARENT, FrameLayout.LayoutParams.MATCH_PARENT));
    }

    private void requestNotifPermissionIfNeeded() {
        if (Build.VERSION.SDK_INT >= 33) {
            if (checkSelfPermission(Manifest.permission.POST_NOTIFICATIONS)
                    != PackageManager.PERMISSION_GRANTED) {
                requestPermissions(new String[]{Manifest.permission.POST_NOTIFICATIONS}, REQ_NOTIF_PERM);
            }
        }
    }

    private void ensureNtfyService() {
        Intent svc = new Intent(this, NtfyService.class);
        if (Build.VERSION.SDK_INT >= 26) {
            startForegroundService(svc);
        } else {
            startService(svc);
        }
    }

    @Override
    protected void onResume() {
        super.onResume();
        if (!receiverRegistered) {
            IntentFilter filter = new IntentFilter(StateStore.ACTION_STATE_UPDATED);
            if (Build.VERSION.SDK_INT >= 33) {
                registerReceiver(stateReceiver, filter, Context.RECEIVER_NOT_EXPORTED);
            } else {
                registerReceiver(stateReceiver, filter);
            }
            receiverRegistered = true;
        }
        updatePipLayout(isInPictureInPictureMode());
        renderState();
        uiHandler.post(ticker);
    }

    @Override
    protected void onPause() {
        super.onPause();
        uiHandler.removeCallbacks(ticker);
        if (receiverRegistered) {
            unregisterReceiver(stateReceiver);
            receiverRegistered = false;
        }
    }

    @Override
    protected void onUserLeaveHint() {
        super.onUserLeaveHint();
        if (StateStore.prefs(this).getBoolean(StateStore.KEY_AUTO_PIP, true)
                && !isInPictureInPictureMode()) {
            PictureInPictureParams params = new PictureInPictureParams.Builder()
                    .setAspectRatio(new Rational(16, 9))
                    .build();
            enterPictureInPictureMode(params);
        }
    }

    @Override
    public void onPictureInPictureModeChanged(boolean inPip, Configuration newConfig) {
        super.onPictureInPictureModeChanged(inPip, newConfig);
        updatePipLayout(inPip);
    }

    private void updatePipLayout(boolean inPip) {
        normalScroll.setVisibility(inPip ? View.GONE : View.VISIBLE);
        pipContainer.setVisibility(inPip ? View.VISIBLE : View.GONE);
    }

    private void maybePollOptionalLanState() {
        String lanUrl = StateStore.prefs(this).getString(StateStore.KEY_LAN_STATE_URL, "").trim();
        if (lanUrl.isEmpty()) return;
        long now = System.currentTimeMillis();
        if (now - lastLanPollMs < 10_000L) return;
        lastLanPollMs = now;
        final String token = StateStore.prefs(this).getString(StateStore.KEY_LAN_STATE_TOKEN, "").trim();
        new Thread(() -> {
            HttpURLConnection conn = null;
            try {
                conn = (HttpURLConnection) new URL(lanUrl).openConnection();
                conn.setRequestMethod("GET");
                conn.setConnectTimeout(3000);
                conn.setReadTimeout(3000);
                if (!token.isEmpty()) {
                    conn.setRequestProperty("Authorization", "Bearer " + token);
                }
                if (conn.getResponseCode() == 200) {
                    StringBuilder sb = new StringBuilder();
                    try (BufferedReader br = new BufferedReader(
                            new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                        String line;
                        while ((line = br.readLine()) != null) sb.append(line);
                    }
                    StateStore.ingestPayload(this, sb.toString(), true);
                    uiHandler.post(this::renderState);
                }
            } catch (Exception ignored) {
            } finally {
                if (conn != null) conn.disconnect();
            }
        }, "sakiyomi-lan-poll").start();
    }

    private void renderState() {
        SharedPreferences sp = StateStore.prefs(this);
        long now = System.currentTimeMillis();
        String topic = sp.getString(StateStore.KEY_NTFY_TOPIC, "").trim();
        long lastEvMs = sp.getLong(StateStore.CACHE_LAST_EVENT_MS, 0L);
        long ageMs = lastEvMs > 0L ? (now - lastEvMs) : Long.MAX_VALUE;
        String srvStatus = sp.getString(StateStore.CACHE_SERVER_STATUS, "");
        boolean quietNow = StateStore.isQuietHoursJst(this);
        boolean driftAlert = sp.getBoolean(StateStore.CACHE_DRIFT_ALERT, false);
        String source = sp.getString(StateStore.CACHE_SOURCE, "");
        String livePriceStr = sp.getString(StateStore.CACHE_LIVE_PRICE, "");

        boolean isStopped = topic.isEmpty() || lastEvMs == 0L || ageMs > StateStore.DANGER_AGE_MS
                || "DEGRADED".equals(srvStatus);
        boolean isWarn = !isStopped && (ageMs > StateStore.WARN_AGE_MS || driftAlert);

        if (topic.isEmpty()) {
            statusDot.setBackground(roundedBg(0xFFEF4444, 5, 0));
            statusText.setText("ntfyトピック未設定");
            statusSub.setText("右上の⚙から設定してください");
        } else if (lastEvMs == 0L) {
            statusDot.setBackground(roundedBg(0xFFF59E0B, 5, 0));
            statusText.setText("受信待機中");
            statusSub.setText("statusイベント待ち");
        } else if (ageMs > StateStore.DANGER_AGE_MS) {
            statusDot.setBackground(roundedBg(0xFFEF4444, 5, 0));
            statusText.setText("サーバー停止疑い");
            statusSub.setText(String.format(Locale.US, "最終受信 %d分前", ageMs / 60_000L));
        } else if ("DEGRADED".equals(srvStatus)) {
            statusDot.setBackground(roundedBg(0xFFEF4444, 5, 0));
            statusText.setText("データ遅延警告");
            statusSub.setText(String.format(Locale.US, "%s | %ds前", source, ageMs / 1000L));
        } else if (quietNow) {
            statusDot.setBackground(roundedBg(0xFF818CF8, 5, 0));
            statusText.setText("深夜休止中 (00-07 JST)");
            statusSub.setText(String.format(Locale.US, "記録継続 | 最終受信 %ds前", ageMs / 1000L));
        } else if (isWarn) {
            statusDot.setBackground(roundedBg(0xFFF59E0B, 5, 0));
            statusText.setText(driftAlert ? "ドリフト警戒" : "受信遅延");
            statusSub.setText(String.format(Locale.US, "%s | %ds前", source, ageMs / 1000L));
        } else {
            statusDot.setBackground(roundedBg(0xFF22C55E, 5, 0));
            statusText.setText("稼働中");
            statusSub.setText(String.format(Locale.US, "%s | %ds前",
                    source.isEmpty() ? "ntfy" : source, Math.max(0L, ageMs / 1000L)));
        }

        // Today stats
        String statsStr = "今日 0勝0敗";
        try {
            JSONObject st = new JSONObject(sp.getString(StateStore.CACHE_TODAY_STATS, "{}"));
            int w = st.optInt("wins", 0);
            int l = st.optInt("losses", 0);
            int total = w + l;
            if (total > 0) {
                statsStr = String.format(Locale.US, "今日 %d勝%d敗 %.0f%%", w, l, w * 100.0 / total);
            }
        } catch (Exception ignored) {
        }
        todayStatView.setText(statsStr);

        // Active signals (GOLD priority, BASE secondary sub-pill)
        JSONObject gold = StateStore.getActiveSignal(this, StateStore.CACHE_GOLD_SIGNAL, now);
        JSONObject base = StateStore.getActiveSignal(this, StateStore.CACHE_BASE_SIGNAL, now);
        JSONObject primary = gold != null ? gold : base;
        JSONObject secondary = (gold != null && base != null) ? base : null;

        if (isStopped && primary == null) {
            heroCard.setBackground(roundedBg(0xFF2A0F14, 20, 0xFFEF4444));
            heroTierBadge.setText("警告");
            heroTierBadge.setTextColor(0xFFFECACA);
            heroTierBadge.setBackground(roundedBg(0xFF7F1D1D, 10, 0xFFEF4444));
            heroTtlView.setText("");
            heroDirView.setText("応答停止");
            heroDirView.setTextColor(0xFFFCA5A5);
            heroConfView.setText("!");
            heroConfView.setTextColor(0xFFFCA5A5);
            heroMetaView.setText("しばらく受信がありません。サーバーか通知経路を確認中です");
            secondaryPillView.setVisibility(View.GONE);
            pipHeader.setText("警告 | " + statsStr);
            pipMain.setText("停止疑い");
            pipMain.setTextColor(0xFFFCA5A5);
            pipSub.setText(lastEvMs > 0L ? (ageMs / 60_000L) + "分前" : "未受信");
        } else if (primary != null) {
            boolean isGold = "GOLD_SUSTAINED".equals(primary.optString("tier_label", ""));
            String dir = primary.optString("direction", "");
            double conf = primary.optDouble("confidence_pct", 0.0);
            double anchor = primary.optDouble("anchor_price", 0.0);
            long expMs = primary.optLong("expires_at_ms", 0L);
            int remSec = expMs > 0L ? (int) Math.max(0L, (expMs - now + 999L) / 1000L) : 0;
            String sub = primary.optString("display_subtitle", "");

            heroCard.setBackground(roundedBg(isGold ? 0xFF261E06 : 0xFF0C2238, 20, isGold ? 0xFFFACC15 : 0xFF38BDF8));
            heroTierBadge.setText(StateStore.horizonText(primary));
            heroTierBadge.setTextColor(isGold ? 0xFF2D2204 : 0xFF082F49);
            heroTierBadge.setBackground(roundedBg(isGold ? 0xFFFACC15 : 0xFF38BDF8, 10, 0));
            heroTtlView.setText(String.format(Locale.US, "残 %ds", remSec));
            heroTtlView.setTextColor(isGold ? 0xFFFDE047 : 0xFF7DD3FC);
            heroDirView.setText("UP".equals(dir) ? "▲ 上に賭けろ" : "▼ 下に賭けろ");
            heroDirView.setTextColor(isGold ? 0xFFFDE047 : 0xFF7DD3FC);
            heroConfView.setText("");
            heroConfView.setTextColor(isGold ? 0xFFFDE047 : 0xFF7DD3FC);
            heroMetaView.setText(String.format(
                    Locale.US, "%s→%s決済（%d分後）",
                    StateStore.jstHm(StateStore.entryMs(primary)),
                    StateStore.jstHm(StateStore.settleMs(primary)),
                    StateStore.horizonMinutes(primary)));

            if (secondary != null) {
                long secExp = secondary.optLong("expires_at_ms", 0L);
                int secRem = secExp > 0L ? (int) Math.max(0L, (secExp - now + 999L) / 1000L) : 0;
                secondaryPillView.setVisibility(View.VISIBLE);
                secondaryPillView.setText(String.format(
                        Locale.US, "並行中: %s %s 残%ds",
                        StateStore.horizonText(secondary),
                        "UP".equals(secondary.optString("direction", "")) ? "▲上" : "▼下",
                        secRem));
            } else {
                secondaryPillView.setVisibility(View.GONE);
            }

            pipHeader.setText(StateStore.horizonText(primary) + " 残" + remSec + "s | " + statsStr);
            pipMain.setText("UP".equals(dir) ? "▲ 上" : "▼ 下");
            pipMain.setTextColor(isGold ? 0xFFFDE047 : 0xFF7DD3FC);
            pipSub.setText(StateStore.jstHm(StateStore.settleMs(primary)) + "決済");
        } else {
            heroCard.setBackground(roundedBg(quietNow ? 0xFF131829 : 0xFF121826, 20, quietNow ? 0xFF6366F1 : 0xFF253047));
            heroTierBadge.setText(quietNow ? "深夜休止" : "待機中");
            heroTierBadge.setTextColor(quietNow ? 0xFFC7D2FE : 0xFFCBD5E1);
            heroTierBadge.setBackground(roundedBg(quietNow ? 0xFF312E81 : 0xFF1E293B, 10, 0));
            heroTtlView.setText("");
            heroDirView.setText("待機中");
            heroDirView.setTextColor(0xFFE2E8F0);
            heroConfView.setText("");
            heroConfView.setTextColor(0xFF94A3B8);
            heroMetaView.setText("次の通知待ち（1分枠）");
            secondaryPillView.setVisibility(View.GONE);

            pipHeader.setText("待機 | " + statsStr);
            pipMain.setText("待機中");
            pipMain.setTextColor(0xFFE2E8F0);
            pipSub.setText("通知待ち");
        }

        renderSettlements(sp);
    }

    private String buildLatestEvalSubtitle(SharedPreferences sp) {
        try {
            JSONObject ev = new JSONObject(sp.getString(StateStore.CACHE_LATEST_EVAL, "{}"));
            if (ev.has("p1m_pct")) {
                return String.format(
                        Locale.US,
                        "次の通知待ち",
                        ev.optString("p1m_dir", ""),
                        ev.optDouble("p1m_pct", 0.0),
                        ev.optString("p5m_dir", ""),
                        ev.optDouble("p5m_pct", 0.0));
            }
        } catch (Exception ignored) {
        }
        return "次の00秒確定待ち";
    }

    private void renderSettlements(SharedPreferences sp) {
        settlementsList.removeAllViews();
        try {
            JSONArray arr = new JSONArray(sp.getString(StateStore.CACHE_RECENT_SETTLEMENTS, "[]"));
            if (arr.length() == 0) {
                TextView empty = new TextView(this);
                empty.setText("決済履歴はまだありません");
                empty.setTextSize(12);
                empty.setTextColor(0xFF64748B);
                settlementsList.addView(empty);
                return;
            }
            int limit = Math.min(5, arr.length());
            for (int i = 0; i < limit; i++) {
                JSONObject r = arr.optJSONObject(i);
                if (r == null) continue;
                boolean won = r.optBoolean("won", false);
                boolean isGold = "GOLD_SUSTAINED".equals(r.optString("tier_label", ""));
                LinearLayout row = new LinearLayout(this);
                row.setOrientation(LinearLayout.HORIZONTAL);
                row.setGravity(Gravity.CENTER_VERTICAL);
                row.setBackground(roundedBg(won ? 0xFF0A2618 : 0xFF2A0F14, 10, won ? 0xFF22C55E : 0xFFF43F5E));
                row.setPadding(dp(10), dp(7), dp(10), dp(7));
                LinearLayout.LayoutParams rLp = new LinearLayout.LayoutParams(
                        LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
                if (i > 0) rLp.topMargin = dp(6);

                TextView left = new TextView(this);
                left.setText(String.format(
                        Locale.US,
                        "%s %s %s",
                        r.optString("settled_at_jst", ""),
                        StateStore.horizonText(r),
                        "UP".equals(r.optString("direction", "")) ? "▲上" : "▼下"));
                left.setTextSize(12);
                left.setTextColor(0xFFF1F5F9);
                row.addView(left, new LinearLayout.LayoutParams(0, LinearLayout.LayoutParams.WRAP_CONTENT, 1f));

                TextView right = new TextView(this);
                right.setText(won ? "○ 勝ち" : "× 負け");
                right.setTextSize(12);
                right.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
                right.setTextColor(won ? 0xFF86EFAC : 0xFFFDA4AF);
                row.addView(right);

                settlementsList.addView(row, rLp);
            }
        } catch (Exception ignored) {
        }
    }

    private static String formatPrice(String raw) {
        try {
            return String.format(Locale.US, "%,.0f", Double.parseDouble(raw));
        } catch (Exception e) {
            return raw;
        }
    }
}
