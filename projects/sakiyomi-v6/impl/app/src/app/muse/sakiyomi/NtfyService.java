package app.muse.sakiyomi;

import android.app.AlarmManager;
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
import java.io.ByteArrayOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.io.OutputStream;
import java.net.HttpURLConnection;
import java.net.URL;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import java.util.Locale;
import java.util.concurrent.atomic.AtomicBoolean;

/**
 * ForegroundService subscribing to ntfy (off-LAN primary path, no Tailscale required).
 * - On start, if still on the default ntfy.sh server or no token is set,
 *   tries LAN provisioning against the home server (see tryProvision) to
 *   migrate to the self-hosted ntfy; failure keeps the previous settings
 *   and is retried on the next service start / manual retry.
 * - Fetches cached messages (?poll=1&since=2h) on start/reconnect to restore state.
 * - Streams live ntfy JSON messages (signal/2, settlement/1, status/1).
 * - Fires Tier-differentiated notifications (GOLD high / BASE normal).
 * - Suppresses signal notifications & vibrations during quiet hours (00:00-07:00 JST).
 * Secrets (topic/token) live only in SharedPreferences: never in code or logs.
 */
public class NtfyService extends Service {
    public static final String ACTION_RESTART = "app.muse.sakiyomi.ACTION_RESTART_NTFY";
    public static final String ACTION_PROVISION = "app.muse.sakiyomi.ACTION_PROVISION_NTFY";

    // LAN provisioning endpoint on the home server (cleartext permitted for
    // this host only, see res/xml/network_security_config.xml).
    private static final String PROVISION_URL = "http://192.168.1.161:2587/provision";
    // The provisioned server_url must be exactly this host over HTTPS
    // (Tailscale Funnel). Anything else is rejected so a spoofed LAN
    // responder cannot redirect the subscription (and topic) elsewhere.
    private static final String ALLOWED_SERVER_HOST = "d588v.tail2f3e7f.ts.net";

    private static final String CH_SERVICE = "sakiyomi_service";
    private static final String CH_GOLD = "sakiyomi_gold";
    private static final String CH_BASE = "sakiyomi_base_v2";
    private static final int NOTIF_ID_SERVICE = 1;
    private static final int NOTIF_ID_GOLD = 2001;
    private static final int NOTIF_ID_BASE = 2002;

    private volatile boolean running = false;
    private Thread workerThread;
    private volatile HttpURLConnection activeConn;
    private volatile int workerGeneration = 0;
    private volatile boolean forceProvisionNext = false;
    private final AtomicBoolean provisionInFlight = new AtomicBoolean(false);

    @Override
    public void onCreate() {
        super.onCreate();
        createChannels();
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        startForeground(NOTIF_ID_SERVICE, buildServiceNotification("待機中"));
        if (intent != null && ACTION_PROVISION.equals(intent.getAction())) {
            forceProvisionNext = true;
            stopWorker();
        } else if (intent != null && ACTION_RESTART.equals(intent.getAction())) {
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
    public void onTaskRemoved(Intent rootIntent) {
        // Swipe-kill from recents: schedule a near-immediate restart so the
        // ntfy subscription (and thus notifications) resumes without reopening the app.
        try {
            Intent restart = new Intent(this, BootReceiver.class);
            restart.setAction("app.muse.sakiyomi.ACTION_RESTART_SERVICE");
            PendingIntent pi = PendingIntent.getBroadcast(this, 99, restart,
                    PendingIntent.FLAG_IMMUTABLE | PendingIntent.FLAG_UPDATE_CURRENT);
            AlarmManager am = getSystemService(AlarmManager.class);
            if (am != null) {
                long at = System.currentTimeMillis() + 3000L;
                try { am.setExactAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi); }
                catch (Exception e) { am.setAndAllowWhileIdle(AlarmManager.RTC_WAKEUP, at, pi); }
            }
        } catch (Exception ignored) {}
        super.onTaskRemoved(rootIntent);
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
                CH_BASE, "1分枠シグナル", NotificationManager.IMPORTANCE_HIGH);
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
        final int gen = ++workerGeneration;
        workerThread = new Thread(() -> runLoop(gen), "sakiyomi-ntfy");
        workerThread.start();
    }

    private synchronized void stopWorker() {
        running = false;
        // Invalidate any previous worker thread so a slow-to-die thread
        // (e.g. inside provisioning) cannot reconnect with stale settings.
        workerGeneration++;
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

    private void runLoop(int gen) {
        long backoffMs = 2000L;
        boolean provisionAttempted = false;
        boolean authReprovisionAttempted = false;
        while (running && gen == workerGeneration) {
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

            // LAN provisioning runs synchronously on this worker thread,
            // once per service start (or once per manual retry), before
            // connecting. On failure the previous settings are used as-is.
            if (!provisionAttempted && (forceProvisionNext || needsProvision(server, token))) {
                provisionAttempted = true;
                forceProvisionNext = false;
                updateServiceNotification("自前サーバーへ移行確認中");
                if (tryProvision(topic)) {
                    continue; // re-read prefs and connect to the new server
                }
            }

            try {
                String encodedTopic = URLEncoder.encode(topic, "UTF-8").replace("+", "%20");
                // 1) Restore recent signals / settlements / status from ntfy cache.
                //    STATUS is every 60s on the self-hosted server, so 2h of
                //    cache (~120 STATUS) is plenty and far lighter than 24h.
                String pollUrl = server + "/" + encodedTopic + "/json?poll=1&since=2h";
                fetchStream(pollUrl, token, true);
                broadcastUpdate();

                // 2) Live streaming subscription
                updateServiceNotification("接続中");
                String streamUrl = server + "/" + encodedTopic + "/json";
                backoffMs = 2000L;
                fetchStream(streamUrl, token, false);
            } catch (HttpStatusException e) {
                // Token expired/rotated: one re-provision attempt per start.
                if ((e.code == 401 || e.code == 403)
                        && !authReprovisionAttempted && !token.isEmpty()) {
                    authReprovisionAttempted = true;
                    if (tryProvision(topic)) {
                        backoffMs = 2000L;
                        continue;
                    }
                }
                updateServiceNotification("再接続待機中");
                sleepQuietly(backoffMs);
                backoffMs = Math.min(30_000L, backoffMs * 2L);
            } catch (Exception e) {
                updateServiceNotification("再接続待機中");
                sleepQuietly(backoffMs);
                backoffMs = Math.min(30_000L, backoffMs * 2L);
            }
        }
    }

    private static boolean needsProvision(String server, String token) {
        return StateStore.DEFAULT_NTFY_SERVER.equalsIgnoreCase(server)
                || "http://ntfy.sh".equalsIgnoreCase(server)
                || token.isEmpty();
    }

    /**
     * POST {"topic": ...} to the home server's LAN provisioning endpoint;
     * on success stores {"server_url", "token"} into SharedPreferences.
     * The returned server_url is accepted only if it is exactly the
     * allowlisted Funnel host over HTTPS. Never logs topic/token/body.
     */
    private boolean tryProvision(String topic) {
        if (!provisionInFlight.compareAndSet(false, true)) {
            return false;
        }
        HttpURLConnection conn = null;
        try {
            conn = (HttpURLConnection) new URL(PROVISION_URL).openConnection();
            activeConn = conn;
            conn.setRequestMethod("POST");
            conn.setConnectTimeout(3000);
            conn.setReadTimeout(3000);
            conn.setDoOutput(true);
            conn.setRequestProperty("Content-Type", "application/json; charset=utf-8");
            conn.setRequestProperty("Accept", "application/json");
            JSONObject req = new JSONObject();
            req.put("topic", topic);
            byte[] body = req.toString().getBytes(StandardCharsets.UTF_8);
            conn.setFixedLengthStreamingMode(body.length);
            try (OutputStream os = conn.getOutputStream()) {
                os.write(body);
            }
            int code = conn.getResponseCode();
            if (code < 200 || code >= 300) {
                return false;
            }
            JSONObject resp = new JSONObject(readBounded(conn.getInputStream(), 8192));
            String serverUrl = resp.optString("server_url", "").trim();
            while (serverUrl.endsWith("/")) {
                serverUrl = serverUrl.substring(0, serverUrl.length() - 1);
            }
            String token = resp.optString("token", "").trim();
            if (token.isEmpty() || token.length() > 512 || !isAllowedServerUrl(serverUrl)) {
                return false;
            }
            boolean saved = StateStore.prefs(this).edit()
                    .putString(StateStore.KEY_NTFY_SERVER_URL, serverUrl)
                    .putString(StateStore.KEY_NTFY_TOKEN, token)
                    .commit();
            if (saved) {
                updateServiceNotification("自前サーバーへ移行済み");
            }
            return saved;
        } catch (Exception e) {
            return false;
        } finally {
            provisionInFlight.set(false);
            if (activeConn == conn) {
                activeConn = null;
            }
            if (conn != null) {
                try {
                    conn.disconnect();
                } catch (Exception ignored) {
                }
            }
        }
    }

    private static boolean isAllowedServerUrl(String serverUrl) {
        try {
            URL u = new URL(serverUrl);
            String path = u.getPath();
            return "https".equalsIgnoreCase(u.getProtocol())
                    && ALLOWED_SERVER_HOST.equalsIgnoreCase(u.getHost())
                    && u.getUserInfo() == null
                    && (u.getPort() == -1 || u.getPort() == 443)
                    && (path == null || path.isEmpty() || "/".equals(path))
                    && u.getQuery() == null
                    && u.getRef() == null;
        } catch (Exception e) {
            return false;
        }
    }

    private static String readBounded(InputStream in, int maxBytes) throws Exception {
        ByteArrayOutputStream out = new ByteArrayOutputStream();
        byte[] buf = new byte[1024];
        int n;
        while ((n = in.read(buf)) != -1) {
            if (out.size() + n > maxBytes) {
                throw new IllegalStateException("response too large");
            }
            out.write(buf, 0, n);
        }
        return out.toString("UTF-8");
    }

    private static final class HttpStatusException extends Exception {
        final int code;

        HttpStatusException(int code) {
            super("HTTP " + code);
            this.code = code;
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
                throw new HttpStatusException(code);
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
            if (!isCachePoll && messageBody.contains("\"test/1\"")) {
                postTestNotification(messageBody);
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

    private void postTestNotification(String body) {
        String text = "テスト通知です（本番シグナルではありません）";
        try {
            JSONObject o = new JSONObject(body);
            String t = o.optString("text", "");
            if (!t.isEmpty()) text = t;
        } catch (Exception ignored) {}
        NotificationManager nm = getSystemService(NotificationManager.class);
        if (nm != null) {
            Notification n = new Notification.Builder(this, CH_BASE)
                    .setContentTitle("【テスト・1分枠】サキヨミ")
                    .setContentText(text)
                    .setSmallIcon(android.R.drawable.ic_dialog_info)
                    .setAutoCancel(true)
                    .build();
            nm.notify(3001, n);
        }
        if (StateStore.prefs(this).getBoolean(StateStore.KEY_VIB, true)) vibrateForTier(false);
    }

    private void postSignalNotification(JSONObject sig) {
        String tier = sig.optString("tier_label", "");
        String dir = sig.optString("direction", "");
        double conf = sig.optDouble("confidence_pct", 0.0);
        double anchor = sig.optDouble("anchor_price", 0.0);
        String eventId = sig.optString("event_id", "");
        boolean isGold = "GOLD_SUSTAINED".equals(tier);
        String horizon = StateStore.horizonText(sig);
        int horizonMin = StateStore.horizonMinutes(sig);

        String title = String.format(
                Locale.US, "%s %s・%sに賭けろ",
                "UP".equals(dir) ? "▲" : "▼",
                "UP".equals(dir) ? "上" : "下",
                horizon);
        String body = String.format(
                Locale.US, "%s→%s決済（%d分後）",
                StateStore.jstHm(StateStore.entryMs(sig)),
                StateStore.jstHm(StateStore.settleMs(sig)),
                horizonMin);
        String bigBody = body;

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
                    .setStyle(new Notification.BigTextStyle().bigText(bigBody))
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
