package app.muse.sakiyomi;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.graphics.Insets;
import android.graphics.Typeface;
import android.graphics.drawable.GradientDrawable;
import android.os.Build;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.text.InputType;
import android.view.Gravity;
import android.view.Window;
import android.view.WindowInsets;
import android.view.WindowInsetsController;
import android.widget.Button;
import android.widget.EditText;
import android.widget.LinearLayout;
import android.widget.ScrollView;
import android.widget.Switch;
import android.widget.TextView;
import android.widget.Toast;

/**
 * Minimal v6 settings screen.
 * Preserves legacy prefs keys: vib_on, quiet_hours_on, auto_pip_on.
 * Stores ntfy topic in SharedPreferences (never embedded in APK).
 */
public class SettingsActivity extends Activity {
    private SharedPreferences prefs;
    private EditText ntfyTopicInput;
    private EditText ntfyServerInput;
    private EditText ntfyTokenInput;
    private EditText lanUrlInput;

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
        prefs = StateStore.prefs(this);

        ScrollView scroll = new ScrollView(this);
        scroll.setBackgroundColor(0xFF090D16);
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
        root.setPadding(dp(16), dp(18), dp(16), dp(28));

        LinearLayout header = new LinearLayout(this);
        header.setOrientation(LinearLayout.HORIZONTAL);
        header.setGravity(Gravity.CENTER_VERTICAL);

        Button backBtn = new Button(this);
        backBtn.setText("← 戻る");
        backBtn.setTextSize(13);
        backBtn.setTextColor(0xFFE2E8F0);
        backBtn.setBackground(roundedBg(0xFF182134, 10, 0xFF334155));
        backBtn.setOnClickListener(v -> finish());
        header.addView(backBtn);

        TextView title = new TextView(this);
        title.setText("設定 (v5.0.8)");
        title.setTextSize(18);
        title.setTypeface(Typeface.create("sans-serif-medium", Typeface.BOLD));
        title.setTextColor(0xFFF8FAFC);
        title.setPadding(dp(14), 0, 0, 0);
        header.addView(title);
        root.addView(header);

        LinearLayout swCard = new LinearLayout(this);
        swCard.setOrientation(LinearLayout.VERTICAL);
        swCard.setPadding(dp(14), dp(10), dp(14), dp(10));
        swCard.setBackground(roundedBg(0xFF121826, 16, 0xFF253047));
        LinearLayout.LayoutParams scLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        scLp.topMargin = dp(16);

        swCard.addView(makeSwitch("バイブレーション", StateStore.KEY_VIB, true));
        swCard.addView(makeSwitch("深夜休止 (00:00〜07:00 JST 通知停止)", StateStore.KEY_QUIET_HOURS, true));
        swCard.addView(makeSwitch("自動PiP（小窓化）", StateStore.KEY_AUTO_PIP, true));
        root.addView(swCard, scLp);

        LinearLayout connCard = new LinearLayout(this);
        connCard.setOrientation(LinearLayout.VERTICAL);
        connCard.setPadding(dp(14), dp(14), dp(14), dp(14));
        connCard.setBackground(roundedBg(0xFF121826, 16, 0xFF253047));
        LinearLayout.LayoutParams ccLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        ccLp.topMargin = dp(14);

        connCard.addView(makeLabel("ntfyトピック（必須・APK非埋め込み）"));
        ntfyTopicInput = makeInput(
                prefs.getString(StateStore.KEY_NTFY_TOPIC, ""),
                "秘密のトピック名を入力",
                false);
        connCard.addView(ntfyTopicInput);

        connCard.addView(makeLabel("ntfyサーバーURL（既定: https://ntfy.sh）"));
        ntfyServerInput = makeInput(
                prefs.getString(StateStore.KEY_NTFY_SERVER_URL, StateStore.DEFAULT_NTFY_SERVER),
                StateStore.DEFAULT_NTFY_SERVER,
                false);
        connCard.addView(ntfyServerInput);

        connCard.addView(makeLabel("ntfy認証トークン（自前サーバーでは必須・移行で自動設定）"));
        ntfyTokenInput = makeInput(
                prefs.getString(StateStore.KEY_NTFY_TOKEN, ""),
                "未使用なら空欄",
                true);
        connCard.addView(ntfyTokenInput);

        connCard.addView(makeLabel("LAN/Tailscale /v6/state URL（任意・補助）"));
        lanUrlInput = makeInput(
                prefs.getString(StateStore.KEY_LAN_STATE_URL, ""),
                "未使用なら空欄（ntfyのみで動作）",
                false);
        connCard.addView(lanUrlInput);

        Button saveBtn = new Button(this);
        saveBtn.setText("接続設定を保存して再接続");
        saveBtn.setTextSize(14);
        saveBtn.setTextColor(0xFFFFFFFF);
        saveBtn.setBackground(roundedBg(0xFF059669, 12, 0xFF34D399));
        LinearLayout.LayoutParams sbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        sbLp.topMargin = dp(16);
        saveBtn.setOnClickListener(v -> saveAndRestart());
        connCard.addView(saveBtn, sbLp);

        Button provisionBtn = new Button(this);
        provisionBtn.setText("自前サーバーへ移行を再試行（自宅LAN内）");
        provisionBtn.setTextSize(14);
        provisionBtn.setTextColor(0xFFFFFFFF);
        provisionBtn.setBackground(roundedBg(0xFF2563EB, 12, 0xFF60A5FA));
        LinearLayout.LayoutParams pbLp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        pbLp.topMargin = dp(10);
        provisionBtn.setOnClickListener(v -> provisionRetry());
        connCard.addView(provisionBtn, pbLp);

        root.addView(connCard, ccLp);


        scroll.addView(root);
        setContentView(scroll);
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

    private TextView makeLabel(String text) {
        TextView tv = new TextView(this);
        tv.setText(text);
        tv.setTextSize(12);
        tv.setTextColor(0xFF94A3B8);
        LinearLayout.LayoutParams lp = new LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT, LinearLayout.LayoutParams.WRAP_CONTENT);
        lp.topMargin = dp(10);
        lp.bottomMargin = dp(4);
        tv.setLayoutParams(lp);
        return tv;
    }

    private EditText makeInput(String value, String hint, boolean secret) {
        EditText et = new EditText(this);
        et.setText(value);
        et.setHint(hint);
        et.setHintTextColor(0xFF64748B);
        et.setTextColor(0xFFF1F5F9);
        et.setTextSize(13);
        et.setSingleLine(true);
        et.setPadding(dp(10), dp(10), dp(10), dp(10));
        et.setBackground(roundedBg(0xFF0F172A, 10, 0xFF334155));
        if (secret) {
            et.setInputType(InputType.TYPE_CLASS_TEXT | InputType.TYPE_TEXT_VARIATION_PASSWORD);
        }
        return et;
    }

    private void saveFields() {
        String topic = ntfyTopicInput.getText().toString().trim();
        String server = ntfyServerInput.getText().toString().trim();
        if (server.isEmpty()) server = StateStore.DEFAULT_NTFY_SERVER;
        String token = ntfyTokenInput.getText().toString().trim();
        String lanUrl = lanUrlInput.getText().toString().trim();

        prefs.edit()
                .putString(StateStore.KEY_NTFY_TOPIC, topic)
                .putString(StateStore.KEY_NTFY_SERVER_URL, server)
                .putString(StateStore.KEY_NTFY_TOKEN, token)
                .putString(StateStore.KEY_LAN_STATE_URL, lanUrl)
                .apply();
    }

    private void startNtfyService(String action) {
        Intent svc = new Intent(this, NtfyService.class);
        svc.setAction(action);
        if (Build.VERSION.SDK_INT >= 26) {
            startForegroundService(svc);
        } else {
            startService(svc);
        }
    }

    private void saveAndRestart() {
        saveFields();
        startNtfyService(NtfyService.ACTION_RESTART);
        Toast.makeText(this, "保存しました", Toast.LENGTH_SHORT).show();
        finish();
    }

    /** Manual LAN provisioning retry (delegated to NtfyService, single-flight there). */
    private void provisionRetry() {
        saveFields();
        if (prefs.getString(StateStore.KEY_NTFY_TOPIC, "").trim().isEmpty()) {
            Toast.makeText(this, "先にntfyトピックを入力してください", Toast.LENGTH_SHORT).show();
            return;
        }
        startNtfyService(NtfyService.ACTION_PROVISION);
        Toast.makeText(this, "移行を試行中…（自宅LAN内のみ成功します）", Toast.LENGTH_SHORT).show();
        new Handler(Looper.getMainLooper()).postDelayed(() -> {
            if (isFinishing() || isDestroyed()) return;
            String server = prefs.getString(
                    StateStore.KEY_NTFY_SERVER_URL, StateStore.DEFAULT_NTFY_SERVER);
            String token = prefs.getString(StateStore.KEY_NTFY_TOKEN, "");
            ntfyServerInput.setText(server);
            ntfyTokenInput.setText(token);
            boolean migrated = server.contains(".ts.net") && !token.trim().isEmpty();
            Toast.makeText(this, migrated
                            ? "移行済み：自前サーバーの接続設定を保存しました"
                            : "移行できませんでした（LAN外かサーバー未応答）。従来設定で継続します",
                    Toast.LENGTH_LONG).show();
        }, 4500L);
    }
}
