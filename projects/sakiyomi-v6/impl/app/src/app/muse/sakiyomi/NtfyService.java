package app.muse.sakiyomi;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.PendingIntent;
import android.app.Service;
import android.content.Intent;
import android.content.SharedPreferences;
import android.net.Uri;
import android.os.Build;
import android.os.IBinder;
import android.os.VibrationEffect;
import android.os.Vibrator;
import android.os.VibratorManager;

import org.json.JSONObject;

import java.io.BufferedReader;
import java.io.InputStreamReader;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;

/**
 * ForegroundService subscribing to ntfy (off-LAN primary path, no Tailscale required).
 * - Fetches cached messages (?poll=1&since=24h) on start/reconnect to restore state.
 * - Streams live ntfy JSON messages (signal/2, settlement/1, status/1).
 * - Fires Tier-differentiated notifications (GOLD high / BASE normal).
 * - Suppresses signal notifications & vibrations during quiet hours (00:00-07:00 JST).
 */
public class NtfyService extends Service {
    public static final String ACTION_RESTART = "app.muse.sakiyomi.ACTION_RESTART_NTFY";

    private static final String CH_SERVICE = "sakiyomi_service";
    private static final String CH_GOLD = "sakiyomi_gold";
    private static final String CH_BASE = "sakiyomi_base";
    private static final int NOTIF_ID_SERVICE = 1;
    private static final int NOTIF_ID_GOLD = 2001;
    private static final int NOTIF_ID_BASE = 2002;

    private volatile boolean running = false;
    private Thread workerThread;
    private volatile HttpURLConnection activeConn;

    @Override
    public void onCreate() {
        super.onCreate();
        createChannels();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(NOTIF_ID_SERVICE, buildServiceNotification("待機中"));
        if (intent != null && ACTION_RESTART.equals(intent.getAction())) {
            stopWorker();
        }
        startWorker();
        return START_STICKY;
    }

    @Override
    public void onDestroy() {
        stopWorker();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }

    private void createChannels() {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm == null) return;

        NotificationChannel svc = new NotificationChannel(
                CH_SERVICE, "サキヨミ常駐受信", NotificationManager.IMPORTANCE_LOW);
        svc.setDescription("サーバー判定の受信接続を維持します");
        svc.setShowBadge(false);
        nm.createNotificationChannel(svc);

        NotificationChannel gold = new NotificationChannel(
                CH_GOLD, "GOLDシグナル (強)", NotificationManager.IMPORTANCE_HIGH);
        gold.setDescription("上位Tier GOLD_SUSTAINED の通知");
        gold.enableVibration(true);
        gold.setVibrationPattern(new long[]{0, 80, 60, 120, 60, 200});
        nm.createNotificationChannel(gold);

        NotificationChannel base = new NotificationChannel(
                CH_BASE, "BASELINEシグナル (通常)", NotificationManager.IMPORTANCE_DEFAULT);
        base.setDescription("主役Tier BASELINE の通知");
        base.enableVibration(true);
        base.setVibrationPattern(new long[]{0, 70, 50, 70});
        nm.createNotificationChannel(base);
    }

    private Notification buildServiceNotification(String statusText) {
        Intent open = new Intent(this, MainActivity.class);
        PendingIntent pi = PendingIntent.getActivity(
                this, 0, open, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
        return new Notification.Builder(this, CH_SERVICE)
                .setContentTitle("サキヨミ受信中")
                .setContentText(statusText)
                .setSmallIcon(android.R.drawable.ic_menu_compass)
                .setContentIntent(pi)
                .setOngoing(true)
                .build();
    }

    private void updateServiceNotification(String statusText) {
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            nm.notify(NOTIF_ID_SERVICE, buildServiceNotification(statusText));
        }
    }

    private synchronized void startWorker() {
        if (running && workerThread != null && workerThread.isAlive()) {
            return;
        }
        running = true;
        workerThread = new Thread(this::runLoop, "sakiyomi-ntfy");
        workerThread.start();
    }

    private synchronized void stopWorker() {
        running = false;
        HttpURLConnection conn = activeConn;
        if (conn != null) {
            try {
                conn.disconnect();
            } catch (Exception ignored) {
            }
            activeConn = null;
        }
        if (workerThread != null) {
            workerThread.interrupt();
            workerThread = null;
        }
    }

    private void runLoop() {
        long backoffMs = 2000L;
        while (running) {
            SharedPreferences sp = StateStore.prefs(this);
            String server = sp.getString(StateStore.KEY_NTFY_SERVER_URL, StateStore.DEFAULT_NTFY_SERVER).trim();
            while (server.endsWith("/")) {
                server = server.substring(0, server.length() - 1);
            }
            String topic = sp.getString(StateStore.KEY_NTFY_TOPIC, "").trim();
            String token = sp.getString(StateStore.KEY_NTFY_TOKEN, "").trim();

            if (topic.isEmpty()) {
                updateServiceNotification("ntfyトピック未設定（設定で入力）");
                sleepQuietly(5000L);
                continue;
            }

            try {
                String encodedTopic = URLEncoder.encode(topic, "UTF-8").replace("+", "%20");
                // 1) Restore recent signals / settlements / status from ntfy cache
                String pollUrl = server + "/" + encodedTopic + "/json?poll=1&since=24h";
                fetchStream(pollUrl, token, true);
                broadcastUpdate();

                // 2) Live streaming subscription
                updateServiceNotification("接続中");
                String streamUrl = server + "/" + encodedTopic + "/json";
                backoffMs = 2000L;
                fetchStream(streamUrl, token, false);
            } catch (Exception e) {
                updateServiceNotification("再接続待機中");
                sleepQuietly(backoffMs);
                backoffMs = Math.min(30_000L, backoffMs * 2L);
            }
        }
    }

    private void fetchStream(String urlStr, String token, boolean isCachePoll) throws Exception {
        HttpURLConnection conn = null;
        try {
            URL url = new URL(urlStr);
            conn = (HttpURLConnection) url.openConnection();
            activeConn = conn;
            conn.setRequestMethod("GET");
            conn.setConnectTimeout(10_000);
            conn.setReadTimeout(isCachePoll ? 15_000 : 90_000);
            if (token != null && !token.isEmpty()) {
                conn.setRequestProperty("Authorization", "Bearer " + token);
            }
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                throw new IllegalStateException("HTTP " + code);
            }
            try (BufferedReader br = new BufferedReader(
                    new InputStreamReader(conn.getInputStream(), StandardCharsets.UTF_8))) {
                String line;
                while (running && (line = br.readLine()) != null) {
                    line = line.trim();
                    if (line.isEmpty()) continue;
                    handleNtfyLine(line, isCachePoll);
                }
            }
        } finally {
            activeConn = null;
            if (conn != null) {
                try {
                    conn.disconnect();
                } catch (Exception ignored) {
                }
            }
        }
    }

    private void handleNtfyLine(String line, boolean isCachePoll) {
        try {
            JSONObject envelope = new JSONObject(line);
            String ev = envelope.optString("event", "");
            if (!"message".equals(ev)) {
                return; // skip keepalive/open events
            }
            String messageBody = envelope.optString("message", "");
            if (messageBody.isEmpty()) {
                return;
            }
            boolean shouldNotify = StateStore.ingestPayload(this, messageBody, isCachePoll);
            if (!isCachePoll) {
                broadcastUpdate();
            }
            if (shouldNotify && !StateStore.isQuietHoursJst(this)) {
                JSONObject sig = new JSONObject(messageBody);
                postSignalNotification(sig);
            }
        } catch (Exception ignored) {
        }
    }

    private void postSignalNotification(JSONObject sig) {
        String tier = sig.optString("tier_label", "");
        String dir = sig.optString("direction", "");
        double conf = sig.optDouble("confidence_pct", 0.0);
        double anchor = sig.optDouble("anchor_price", 0.0);
        String eventId = sig.optString("event_id", "");
        String subtitle = sig.optString("display_subtitle", "");
        boolean isGold = "GOLD_SUSTAINED".equals(tier);

        String title = String.format(
                Locale.US,
                "%s %s %.1f%%",
                isGold ? "★GOLD" : "BASE",
                "UP".equals(dir) ? "↑ UP" : "↓ DOWN",
                conf);
        String body = String.format(Locale.US, "基準 $%,.2f %s", anchor, subtitle).trim();

        Intent deep = new Intent(Intent.ACTION_VIEW,
                Uri.parse("sakiyomi://signal?id=" + Uri.encode(eventId)),
                this,
                MainActivity.class);
        deep.addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP | Intent.FLAG_ACTIVITY_CLEAR_TOP);
        PendingIntent pi = PendingIntent.getActivity(
                this, isGold ? 1 : 2, deep, PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);

        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            Notification n = new Notification.Builder(this, isGold ? CH_GOLD : CH_BASE)
                    .setContentTitle(title)
                    .setContentText(body)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setContentIntent(pi)
                    .setAutoCancel(true)
                    .build();
            nm.notify(isGold ? NOTIF_ID_GOLD : NOTIF_ID_BASE, n);
        }

        if (StateStore.prefs(this).getBoolean(StateStore.KEY_VIB, true)) {
            vibrateForTier(isGold);
        }
    }

    private void vibrateForTier(boolean isGold) {
        Vibrator vib;
        if (Build.VERSION.SDK_INT >= 31) {
            VibratorManager vm = (VibratorManager) getSystemService(VIBRATOR_MANAGER_SERVICE);
            vib = vm != null ? vm.getDefaultVibrator() : null;
        } else {
            vib = (Vibrator) getSystemService(VIBRATOR_SERVICE);
        }
        if (vib != null && vib.hasVibrator()) {
            long[] pattern = isGold
                    ? new long[]{0, 80, 60, 120, 60, 200}
                    : new long[]{0, 70, 50, 70};
            vib.vibrate(VibrationEffect.createWaveform(pattern, -1));
        }
    }

    private void broadcastUpdate() {
        Intent i = new Intent(StateStore.ACTION_STATE_UPDATED);
        i.setPackage(getPackageName());
        sendBroadcast(i);
    }

    private static void sleepQuietly(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException ignored) {
        }
    }
}
