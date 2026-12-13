package app.muse.bandlimiter;

import android.app.Activity;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.VpnService;
import android.os.Bundle;
import android.os.Handler;
import android.os.Looper;
import android.view.View;
import android.widget.Button;
import android.widget.CompoundButton;
import android.widget.LinearLayout;
import android.widget.RadioButton;
import android.widget.RadioGroup;
import android.widget.Switch;
import android.widget.TextView;

import app.bandlimiter.TunEngine;

public final class MainActivity extends Activity {
    private static final int REQ_VPN = 1;
    private final Handler handler = new Handler(Looper.getMainLooper());
    private TextView statusView;
    private TextView statsView;
    private Switch enableSwitch;
    private boolean pendingStart = false;

    private final Runnable ticker = new Runnable() {
        @Override
        public void run() {
            refreshStatus();
            handler.postDelayed(this, 1000);
        }
    };

    @Override
    protected void onCreate(Bundle savedInstanceState) {
        super.onCreate(savedInstanceState);
        SharedPreferences sp = Prefs.get(this);

        LinearLayout root = new LinearLayout(this);
        root.setOrientation(LinearLayout.VERTICAL);
        int pad = (int) (16 * getResources().getDisplayMetrics().density);
        root.setPadding(pad, pad, pad, pad);
        // targetSdk 35 is edge-to-edge: keep content clear of the status/nav bars.
        root.setOnApplyWindowInsetsListener((v, insets) -> {
            if (android.os.Build.VERSION.SDK_INT >= 30) {
                android.graphics.Insets bars =
                        insets.getInsets(android.view.WindowInsets.Type.systemBars());
                v.setPadding(pad, pad + bars.top, pad, pad + bars.bottom);
            } else {
                v.setPadding(pad, pad + insets.getSystemWindowInsetTop(), pad,
                        pad + insets.getSystemWindowInsetBottom());
            }
            return insets;
        });

        TextView title = new TextView(this);
        title.setText("BandLimiter");
        title.setTextSize(22);
        root.addView(title);

        TextView sub = new TextView(this);
        sub.setText("Brave と X のモバイル通信を絞って、ギガと画質を抑えます。Wi-Fi では自動で無制限になります。");
        root.addView(sub);

        Switch enable = new Switch(this);
        enableSwitch = enable;
        enable.setText("有効");
        enable.setChecked(sp.getBoolean(Prefs.KEY_ENABLED, false));
        enable.setOnCheckedChangeListener((CompoundButton b, boolean on) -> {
            sp.edit().putBoolean(Prefs.KEY_ENABLED, on).apply();
            if (on) {
                startLimiter();
            } else {
                stopService(new Intent(this, LimiterVpnService.class));
                refreshStatus();
            }
        });
        root.addView(enable);

        TextView modeLabel = new TextView(this);
        modeLabel.setText("モード");
        modeLabel.setTextSize(16);
        root.addView(modeLabel);

        RadioGroup modes = new RadioGroup(this);
        String[] modeNames = {"自動（モバイルだけ制限）", "制限ON固定", "制限解除（常時無制限）"};
        for (int i = 0; i < modeNames.length; i++) {
            RadioButton rb = new RadioButton(this);
            rb.setText(modeNames[i]);
            rb.setId(View.generateViewId());
            rb.setTag(i);
            modes.addView(rb);
            if (sp.getInt(Prefs.KEY_MODE, Prefs.MODE_AUTO) == i) modes.check(rb.getId());
        }
        modes.setOnCheckedChangeListener((g, id) -> {
            RadioButton rb = g.findViewById(id);
            if (rb == null) return;
            sp.edit().putInt(Prefs.KEY_MODE, (Integer) rb.getTag()).apply();
            if (sp.getBoolean(Prefs.KEY_ENABLED, false)) startLimiter();
        });
        root.addView(modes);

        root.addView(rateRow("Brave（YouTube）の上限", Prefs.KEY_BRAVE_KBPS, new int[]{300, 500, 800}, sp));
        root.addView(rateRow("X の上限", Prefs.KEY_X_KBPS, new int[]{600, 1000, 1500}, sp));

        statusView = new TextView(this);
        statusView.setTextSize(16);
        root.addView(statusView);

        statsView = new TextView(this);
        root.addView(statsView);

        Button stopBtn = new Button(this);
        stopBtn.setText("今すぐ停止");
        stopBtn.setOnClickListener(v -> {
            sp.edit().putBoolean(Prefs.KEY_ENABLED, false).apply();
            enable.setChecked(false);
            stopService(new Intent(this, LimiterVpnService.class));
        });
        root.addView(stopBtn);

        TextView note = new TextView(this);
        note.setText("初回のみ VPN の許可ダイアログが出ます。前面アプリ連動のレート切替には、PCから DUMP 権限の付与が必要です（未付与時は Brave の上限で固定）。");
        root.addView(note);

        setContentView(root);
    }

    private View rateRow(String label, String key, int[] options, SharedPreferences sp) {
        LinearLayout box = new LinearLayout(this);
        box.setOrientation(LinearLayout.VERTICAL);
        TextView tv = new TextView(this);
        tv.setText(label);
        tv.setTextSize(16);
        box.addView(tv);
        RadioGroup rg = new RadioGroup(this);
        rg.setOrientation(RadioGroup.HORIZONTAL);
        for (int opt : options) {
            RadioButton rb = new RadioButton(this);
            rb.setText(opt + "kbps");
            rb.setId(View.generateViewId());
            rb.setTag(opt);
            rg.addView(rb);
            if (sp.getInt(key, options[1]) == opt) rg.check(rb.getId());
        }
        rg.setOnCheckedChangeListener((g, id) -> {
            RadioButton rb = g.findViewById(id);
            if (rb == null) return;
            sp.edit().putInt(key, (Integer) rb.getTag()).apply();
            if (sp.getBoolean(Prefs.KEY_ENABLED, false)) startLimiter();
        });
        box.addView(rg);
        return box;
    }

    private void startLimiter() {
        Intent prep = VpnService.prepare(this);
        if (prep != null) {
            pendingStart = true;
            startActivityForResult(prep, REQ_VPN);
        } else {
            startService(new Intent(this, LimiterVpnService.class));
        }
    }

    @Override
    protected void onActivityResult(int requestCode, int resultCode, Intent data) {
        super.onActivityResult(requestCode, resultCode, data);
        if (requestCode == REQ_VPN && pendingStart) {
            pendingStart = false;
            if (resultCode == RESULT_OK) {
                startService(new Intent(this, LimiterVpnService.class));
            } else {
                // Denied: flip the switch back off (its listener persists the
                // flag and stops the service) instead of rebuilding the screen.
                if (enableSwitch != null) {
                    enableSwitch.setChecked(false);
                } else {
                    Prefs.get(this).edit().putBoolean(Prefs.KEY_ENABLED, false).apply();
                }
                refreshStatus();
            }
        }
    }

    private void refreshStatus() {
        SharedPreferences sp = Prefs.get(this);
        String st = sp.getString(Prefs.KEY_STATUS, "停止中");
        int cur = sp.getInt(Prefs.KEY_CUR_KBPS, 0);
        statusView.setText("状態: " + st + (cur > 0 ? "（現在 " + cur + "kbps）" : ""));
        long session = sp.getLong(Prefs.KEY_SESSION_BYTES, 0);
        long today = sp.getLong(Prefs.KEY_TODAY_BYTES, 0);
        String ver;
        try {
            ver = TunEngine.nativeVersion();
        } catch (Throwable t) {
            ver = "エンジン未ロード";
        }
        statsView.setText("このセッションの転送量: " + fmt(session) + "\n今日の転送量: " + fmt(today) + "\nエンジン: " + ver);
    }

    private static String fmt(long bytes) {
        if (bytes < 1024) return bytes + " B";
        if (bytes < 1024 * 1024) return String.format("%.1f KB", bytes / 1024.0);
        return String.format("%.1f MB", bytes / (1024.0 * 1024.0));
    }

    @Override
    protected void onResume() {
        super.onResume();
        handler.post(ticker);
        // If enabled but the service is not running (e.g. right after an app
        // update killed the process), bring it back without a manual toggle.
        SharedPreferences sp = Prefs.get(this);
        if (sp.getBoolean(Prefs.KEY_ENABLED, false) && VpnService.prepare(this) == null) {
            startService(new Intent(this, LimiterVpnService.class));
        }
    }

    @Override
    protected void onPause() {
        super.onPause();
        handler.removeCallbacks(ticker);
    }
}
