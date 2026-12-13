package app.muse.puddingeq;

import android.app.Notification;
import android.app.NotificationChannel;
import android.app.NotificationManager;
import android.app.Service;
import android.content.BroadcastReceiver;
import android.content.Context;
import android.content.Intent;
import android.content.IntentFilter;
import android.content.SharedPreferences;
import android.content.pm.PackageManager;
import android.media.AudioAttributes;
import android.media.AudioDeviceCallback;
import android.media.AudioDeviceInfo;
import android.media.AudioManager;
import android.media.AudioPlaybackConfiguration;
import android.media.audiofx.DynamicsProcessing;
import android.os.Handler;
import android.os.HandlerThread;
import android.os.IBinder;
import android.os.Looper;
import android.os.PowerManager;
import android.os.SystemClock;
import android.util.Log;

import java.io.BufferedReader;
import java.io.File;
import java.io.FileOutputStream;
import java.io.InputStream;
import java.io.InputStreamReader;
import java.nio.charset.StandardCharsets;
import java.text.SimpleDateFormat;
import java.util.ArrayList;
import java.util.Date;
import java.util.HashMap;
import java.util.HashSet;
import java.util.LinkedHashSet;
import java.util.List;
import java.util.Locale;
import java.util.Map;
import java.util.Set;
import java.util.concurrent.TimeUnit;
import java.util.regex.Matcher;
import java.util.regex.Pattern;

public class EqService extends Service {
    public static final String ACTION_RECREATE =
            "app.muse.puddingeq.ACTION_RECREATE";
    public static final String ACTION_SET_EQ_ACTIVE =
            "app.muse.puddingeq.ACTION_SET_EQ_ACTIVE";
    public static final String ACTION_APPLY_CURVE =
            "app.muse.puddingeq.ACTION_APPLY_CURVE";
    private static final String CHANNEL_ID = "eq_quiet";
    private static final int NOTIF_ID = 1;
    private static final String TAG = "PuddingEQ";
    private static final String APP_VERSION = "v1.5.1";
    private static final String LOG_FILE = "debug.log";
    private static final String LOG_FILE_PREV = "debug.log.1";
    private static final long LOG_MAX_BYTES = 256L * 1024L;

    // The frequency-resolution DynamicsProcessing engine applies each band's
    // gain flat over the FFT-bin range up to its cutoff frequency, so the
    // bands tile the spectrum as a staircase quantized to FFT bins.
    //
    // v0.7 high-resolution engine (beyond the usual app approach):
    //  - The FFT size is set by the preferred frame duration (default is
    //    10 ms -> 512-point FFT at 48 kHz -> 93.75 Hz bins, which swallows
    //    the whole 50/80/200 Hz region into ~3 bins). Asking for 42.7 ms
    //    gives a 2048-point FFT (23.4 Hz bins) at the cost of ~+33 ms
    //    latency, which is fine for music and noticeable for video.
    //  - 128 bands (the per-stage maximum) instead of 48.
    //  - Bin-aware gains: each band's gain is the mean of the desired RBJ
    //    curve over exactly the FFT bins that band will claim in the
    //    native mapping, instead of a single center sample. Simulated
    //    end-to-end against the native bin mapping, this cuts the curve
    //    error from ~1.9 dB RMS (48 bands / FFT512 / center samples) to
    //    ~0.2 dB RMS (128 bands / FFT2048 / bin-aware means).
    // The standard engine keeps the proven v0.5 path (48 bands, 10 ms,
    // center samples) for video-friendly low latency.
    private static final int BANDS_STD = 48;
    private static final int BANDS_HI = 128;
    private static final float FRAME_MS_STD = 10.0f;
    // 42.6 ms, not 42.667: the native block size is the next power of two
    // >= duration * rate, and 42.667 ms * 48 kHz = 2048.02 would round up
    // to a 4096-point FFT (85 ms latency). 42.6 ms lands on 2048 exactly.
    private static final float FRAME_MS_HI = 42.6f;

    /** Computed band edges + gains for the currently selected engine. */
    private static final class Engine {
        boolean hires;
        int bands;
        int sampleRate;
        int blockSize;
        float[] edges;
        float[] gains;
    }

    private final Object engineLock = new Object();
    private final Map<Long, Engine> engineCache = new HashMap<>();
    private volatile boolean engineFallback = false;

    // Session detection: AudioPlaybackCallback only delivers anonymized
    // configs to non-privileged apps (real uid/session require the signature
    // permission MODIFY_AUDIO_ROUTING). The working route, also used by
    // Wavelet's "enhanced session detection", is to read the audio service
    // dump (protected by the DUMP permission we hold) and parse the real
    // AudioPlaybackConfiguration entries from it.
    private static final Pattern P_UID =
            Pattern.compile("u/pid:(\\d+)/(\\d+)");
    private static final Pattern P_STATE = Pattern.compile("state:(\\w+)");
    // Must accept -1: sessionless players (Brave/Chromium) report
    // "sessionId:-1", and a \d+ pattern silently skipped them entirely.
    private static final Pattern P_SID = Pattern.compile("sessionId:(-?\\d+)");
    private static final Pattern P_PIID = Pattern.compile("piid:(\\d+)");
    private static final Pattern P_PKG = Pattern.compile("package:([\\w.]+)");
    private static final long POLL_MS = 3000;

    private SharedPreferences prefs;
    private AudioManager audioManager;
    private PowerManager powerManager;
    private int lastKnownSampleRate = -1;
    private final Object effectsLock = new Object();
    private final Map<Integer, DynamicsProcessing> effects = new HashMap<>();
    // Session id -> package, so the status line can name the app instead
    // of showing a bare session number (user request, 2026-11-29).
    private final Map<Integer, String> sessionPackages = new HashMap<>();
    private final Map<String, String> labelCache = new HashMap<>();
    // Global (session 0) effect, used only as a fallback for target
    // players that run without an audio session (Brave/Chromium: -1).
    private DynamicsProcessing globalFx;
    // Engine actually used per live effect, so a live curve update pushes
    // each effect the gains of ITS engine even when sessions are mixed
    // (hires + standard fallback). Guarded by effectsLock. (v1.5.1)
    private final Map<Integer, Boolean> effectHires = new HashMap<>();
    private boolean globalUsedHires = false;
    // Deferred hires-create retry deadlines (elapsedRealtime ms): the
    // transient singleton-slot race is retried on a later poll instead of
    // sleeping on the poll thread. Guarded by effectsLock. (v1.5.1)
    private final Map<Integer, Long> hiresRetryAtMs = new HashMap<>();
    private long globalRetryAtMs = 0L;
    private int effectGeneration = 0;
    private boolean destroyed = false;
    private volatile String sessionlessPkg;
    private volatile int sessionlessPid = -1;
    private volatile int sessionlessUid = -1;
    private volatile String lastCreateError = "";
    private final Object fileLogLock = new Object();
    private final SimpleDateFormat logTimeFmt =
            new SimpleDateFormat("yyyy-MM-dd HH:mm:ss.SSS", Locale.US);
    private String lastStatusSnapshot = "";
    private int latencyCount = 0;
    private double latencySumMs = 0.0;
    private double latencyMaxMs = 0.0;

    // AudioFlinger track table line, e.g.
    // " 1890    yes   14040/  10438   19817    3530 A  0x000 ..."
    // groups: active, pid, uid, session, portId
    private static final Pattern P_TRACK = Pattern.compile(
            "^\\s*\\d+\\s+(yes|no)\\s+(\\d+)\\s*/\\s*(\\d+)\\s+(\\d+)\\s+(\\d+)\\s",
            Pattern.MULTILINE);
    private HandlerThread pollThread;
    private Handler pollHandler;
    private volatile boolean polling = false;
    // Adaptive polling (battery): while anything is playing or attached
    // we poll at the fast interval; when fully idle we back off. The
    // playback callback still pokes an immediate poll on any change, so
    // attach latency stays callback-fast in the common path.
    private static final long POLL_IDLE_MS = 15000;
    private static final long POLL_DEEP_IDLE_MS = 30000;
    private static final long POLL_SCREEN_OFF_IDLE_MS = 60000;
    private static final int DEEP_IDLE_THRESHOLD = 4;
    private volatile long pollDelayMs = POLL_MS;
    private volatile int lastCandidates = 0;
    private int idleStreak = 0;
    private volatile long lastPokeNanos = 0L;

    private boolean hasMediaUsage(List<AudioPlaybackConfiguration> configs) {
        if (configs == null) return false;
        for (AudioPlaybackConfiguration cfg : configs) {
            AudioAttributes attr = cfg.getAudioAttributes();
            if (attr == null) continue;
            int u = attr.getUsage();
            if (u == AudioAttributes.USAGE_MEDIA
                    || u == AudioAttributes.USAGE_GAME
                    || u == AudioAttributes.USAGE_UNKNOWN) {
                return true;
            }
        }
        return false;
    }

    private final AudioManager.AudioPlaybackCallback callback =
            new AudioManager.AudioPlaybackCallback() {
                @Override
                public void onPlaybackConfigChanged(
                        List<AudioPlaybackConfiguration> configs) {
                    // Filter out pure notification/system-sound pokes when idle.
                    boolean attached;
                    synchronized (effectsLock) {
                        attached = !effects.isEmpty() || globalFx != null;
                    }
                    if (!attached && !hasMediaUsage(configs)) {
                        return;
                    }
                    lastPokeNanos = SystemClock.elapsedRealtimeNanos();
                    if (pollHandler != null) {
                        pollHandler.post(EqService.this::pollDump);
                    }
                }
            };

    private final AudioDeviceCallback deviceCallback = new AudioDeviceCallback() {
        @Override
        public void onAudioDevicesAdded(AudioDeviceInfo[] addedDevices) {
            handleAudioRouteChange();
        }

        @Override
        public void onAudioDevicesRemoved(AudioDeviceInfo[] removedDevices) {
            handleAudioRouteChange();
        }
    };

    private final BroadcastReceiver screenReceiver = new BroadcastReceiver() {
        @Override
        public void onReceive(Context context, Intent intent) {
            if (Intent.ACTION_SCREEN_ON.equals(intent.getAction()) && pollHandler != null) {
                synchronized (effectsLock) {
                    if (pollDelayMs > POLL_IDLE_MS) pollDelayMs = POLL_IDLE_MS;
                }
                pollHandler.post(EqService.this::pollDump);
            }
        }
    };

    private void handleAudioRouteChange() {
        int sr = outputSampleRate();
        boolean srChanged;
        synchronized (effectsLock) {
            srChanged = (lastKnownSampleRate > 0 && sr != lastKnownSampleRate
                    && (!effects.isEmpty() || globalFx != null));
            if (srChanged) {
                effectGeneration++;
                dbg("audio route sampleRate changed " + lastKnownSampleRate
                        + " -> " + sr + "Hz, recreating effects gen=" + effectGeneration);
                for (Integer sid : new HashSet<>(effects.keySet())) {
                    releaseEffectLocked(sid, "sample_rate_changed");
                }
                releaseGlobalLocked("sample_rate_changed");
            }
            lastKnownSampleRate = sr;
        }
        if (srChanged && pollHandler != null) {
            pollHandler.post(EqService.this::pollDump);
        }
    }

    private final Runnable pollLoop = new Runnable() {
        @Override
        public void run() {
            pollDump();
            if (!destroyed && pollHandler != null) {
                pollHandler.postDelayed(this, pollDelayMs);
            }
        }
    };

    private void dbg(String msg) {
        dbg(msg, true);
    }

    private void dbg(String msg, boolean writeToFile) {
        Log.d(TAG, msg);
        try {
            String prev = prefs.getString(EqSpec.KEY_DEBUG, "");
            String next = prev + msg + "\n";
            if (next.length() > 6000) {
                next = next.substring(next.length() - 6000);
            }
            prefs.edit().putString(EqSpec.KEY_DEBUG, next).apply();
        } catch (Exception ignored) {
        }
        if (writeToFile) {
            appendFileLog(msg);
        }
    }

    private void appendFileLog(String msg) {
        synchronized (fileLogLock) {
            try {
                File dir = getExternalFilesDir(null);
                if (dir == null) return;
                File cur = new File(dir, LOG_FILE);
                if (cur.exists() && cur.length() >= LOG_MAX_BYTES) {
                    File prev = new File(dir, LOG_FILE_PREV);
                    if (prev.exists()) prev.delete();
                    cur.renameTo(prev);
                }
                String line = logTimeFmt.format(new Date())
                        + " [" + APP_VERSION + "] " + msg + "\n";
                try (FileOutputStream fos = new FileOutputStream(cur, true)) {
                    fos.write(line.getBytes(StandardCharsets.UTF_8));
                }
            } catch (Exception ignored) {
            }
        }
    }

    @Override
    public void onCreate() {
        super.onCreate();
        synchronized (effectsLock) {
            destroyed = false;
            effectGeneration++;
        }
        prefs = getSharedPreferences(EqSpec.PREFS, MODE_PRIVATE);
        EqSpec.applyFixedCurve(prefs);
        audioManager = (AudioManager) getSystemService(AUDIO_SERVICE);
        powerManager = (PowerManager) getSystemService(POWER_SERVICE);
        lastKnownSampleRate = outputSampleRate();

        NotificationManager nm = getSystemService(NotificationManager.class);
        nm.createNotificationChannel(new NotificationChannel(
                CHANNEL_ID, "Pudding EQ（常駐）",
                NotificationManager.IMPORTANCE_MIN));
        startForeground(NOTIF_ID, buildNotification());

        dbg("service onCreate (tunable EQ default -2.25dB/+4.75dB bass, bypass toggle, limiter -1dB/1ms/60ms/10:1, file-log rotation, audio-route/screen-off power opt); DUMP granted="
                + (checkSelfPermission("android.permission.DUMP")
                        == PackageManager.PERMISSION_GRANTED));
        Handler mainHandler = new Handler(Looper.getMainLooper());
        audioManager.registerAudioPlaybackCallback(callback, mainHandler);
        audioManager.registerAudioDeviceCallback(deviceCallback, mainHandler);
        IntentFilter screenFilter = new IntentFilter();
        screenFilter.addAction(Intent.ACTION_SCREEN_ON);
        screenFilter.addAction(Intent.ACTION_SCREEN_OFF);
        registerReceiver(screenReceiver, screenFilter);

        pollThread = new HandlerThread("eq-poll");
        pollThread.start();
        pollHandler = new Handler(pollThread.getLooper());
        pollHandler.post(pollLoop);
    }

    @Override
    public int onStartCommand(Intent intent, int flags, int startId) {
        if (intent != null && ACTION_RECREATE.equals(intent.getAction())) {
            // Engine mode changed: configs are fixed at creation time, so
            // drop every effect and let the next poll rebuild them.
            synchronized (effectsLock) {
                effectGeneration++;
                dbg("ACTION_RECREATE: releasing " + effects.size()
                        + " effect(s) gen=" + effectGeneration);
                for (Integer sid : new HashSet<>(effects.keySet())) {
                    releaseEffectLocked(sid, "action_recreate");
                }
                releaseGlobalLocked("action_recreate");
            }
            synchronized (engineLock) {
                engineCache.clear();
            }
            if (pollHandler != null) {
                pollHandler.post(this::pollDump);
            }
            return START_STICKY;
        } else if (intent != null && ACTION_SET_EQ_ACTIVE.equals(intent.getAction())) {
            applyEqActiveState();
            return START_STICKY;
        } else if (intent != null && ACTION_APPLY_CURVE.equals(intent.getAction())) {
            applyLiveCurveUpdate();
            return START_STICKY;
        }
        return START_STICKY;
    }

    // ---- session detection via dumpsys ------------------------------------

    private void pollDump() {
        if (polling || destroyed) return;
        polling = true;
        long pollStartNanos = SystemClock.elapsedRealtimeNanos();
        try {
            int[] dumpLenOut = new int[1];
            List<String> audioLines = execDumpsysAudioLines(dumpLenOut);
            if (audioLines == null) {
                dbg("poll: dumpsys returned nothing");
                return;
            }
            Map<Integer, Integer> wanted = parseWanted(audioLines, dumpLenOut[0]);
            if (sessionlessPkg != null && sessionlessPid > 0) {
                // The session-0 (output mix) effect turned out NOT to be
                // audible for Brave's AAudio track on this device, even
                // though the chain exists and is enabled. But the track
                // itself carries a real session id in AudioFlinger's
                // track table (the -1 is only what the player reports),
                // and per-session attachment is the proven path.
                String af = execDumpsys("media.audio_flinger");
                if (af != null) {
                    Matcher tm = P_TRACK.matcher(af);
                    while (tm.find()) {
                        int pid = Integer.parseInt(tm.group(2));
                        int sess = Integer.parseInt(tm.group(4));
                        if (pid == sessionlessPid && sess > 0
                                && !wanted.containsKey(sess)) {
                            dbg("sessionless player pid=" + pid
                                    + " -> track session " + sess);
                            wanted.put(sess, sessionlessUid);
                            synchronized (effectsLock) {
                                if (sessionlessPkg != null) {
                                    sessionPackages.put(sess, sessionlessPkg);
                                }
                            }
                        }
                    }
                } else {
                    dbg("audio_flinger dump unavailable");
                }
            }
            Set<Integer> toCreate = new HashSet<>();
            boolean needGlobal = false;
            boolean changed = false;
            int genSnapshot;
            synchronized (effectsLock) {
                if (destroyed) return;
                genSnapshot = effectGeneration;
                for (Integer sid : new HashSet<>(effects.keySet())) {
                    if (!wanted.containsKey(sid)) {
                        releaseEffectLocked(sid, "session_ended");
                        sessionPackages.remove(sid);
                        changed = true;
                    }
                }
                for (Integer sid : wanted.keySet()) {
                    if (!effects.containsKey(sid)) {
                        toCreate.add(sid);
                    }
                }
            }
            for (Integer sid : toCreate) {
                if (createEffectSafely(sid, genSnapshot, pollStartNanos)) {
                    changed = true;
                }
            }
            synchronized (effectsLock) {
                if (destroyed || genSnapshot != effectGeneration) return;
                // Global fallback for sessionless target players (Brave
                // plays with sessionId -1, so no per-session effect can
                // ever attach). Per-session effects win: while any exist,
                // the global one stays off to avoid double processing.
                if (!effects.isEmpty()) {
                    if (globalFx != null) {
                        releaseGlobalLocked("per_session_active");
                        changed = true;
                    }
                } else if (sessionlessPkg != null) {
                    if (globalFx == null) {
                        needGlobal = true;
                    }
                } else if (globalFx != null) {
                    releaseGlobalLocked("sessionless_ended");
                    changed = true;
                }
                if (changed && !needGlobal) {
                    updateStatus();
                }
            }
            if (needGlobal && createGlobalSafely(genSnapshot, pollStartNanos)) {
                synchronized (effectsLock) {
                    if (!destroyed && genSnapshot == effectGeneration) {
                        updateStatus();
                    }
                }
            }
            synchronized (effectsLock) {
                boolean active = lastCandidates > 0 || !effects.isEmpty() || globalFx != null;
                if (active) {
                    idleStreak = 0;
                    pollDelayMs = POLL_MS;
                } else {
                    idleStreak++;
                    boolean interactive = (powerManager == null) || powerManager.isInteractive();
                    if (!interactive && idleStreak >= DEEP_IDLE_THRESHOLD) {
                        pollDelayMs = POLL_SCREEN_OFF_IDLE_MS;
                    } else if (idleStreak >= DEEP_IDLE_THRESHOLD) {
                        pollDelayMs = POLL_DEEP_IDLE_MS;
                    } else {
                        pollDelayMs = POLL_IDLE_MS;
                    }
                }
            }
        } catch (Exception e) {
            dbg("poll failed: " + e);
        } finally {
            polling = false;
        }
    }

    /**
     * Streams `dumpsys audio` and retains only piid/playback lines to avoid
     * allocating a multi-hundred-KB string and split array on every poll.
     */
    private List<String> execDumpsysAudioLines(int[] totalLenOut) {
        Process proc = null;
        InputStream stdout = null;
        try {
            proc = new ProcessBuilder("/system/bin/dumpsys", "audio")
                    .redirectErrorStream(true)
                    .start();
            stdout = proc.getInputStream();
            final InputStream in = stdout;
            final List<String> matched = new ArrayList<>(32);
            final int[] len = new int[1];
            Thread reader = new Thread(() -> {
                try (BufferedReader r = new BufferedReader(
                        new InputStreamReader(in, StandardCharsets.UTF_8), 16384)) {
                    String line;
                    while ((line = r.readLine()) != null) {
                        len[0] += line.length() + 1;
                        if (line.contains("new player piid:")
                                || line.contains("AudioPlaybackConfiguration piid:")) {
                            synchronized (matched) {
                                matched.add(line);
                            }
                        }
                        if (len[0] > 4_000_000) break;
                    }
                } catch (Exception ignored) {
                }
            }, "dumpsys-audio-reader");
            reader.setDaemon(true);
            reader.start();
            if (!proc.waitFor(8, TimeUnit.SECONDS)) {
                proc.destroyForcibly();
                try { stdout.close(); } catch (Exception ignored) {}
                dbg("poll: dumpsys audio timed out");
                return null;
            }
            reader.join(2000);
            totalLenOut[0] = len[0];
            synchronized (matched) {
                return new ArrayList<>(matched);
            }
        } catch (Exception e) {
            dbg("poll: dumpsys audio exec failed: " + e);
            return null;
        } finally {
            if (stdout != null) try { stdout.close(); } catch (Exception ignored) {}
            if (proc != null) proc.destroyForcibly();
        }
    }

    private String execDumpsys(String service) {
        Process proc = null;
        InputStream stdout = null;
        try {
            proc = new ProcessBuilder("/system/bin/dumpsys", service)
                    .redirectErrorStream(true)
                    .start();
            stdout = proc.getInputStream();
            // Drain on a helper thread so a stuck child can be timed out
            // and destroyed instead of blocking the poll thread forever.
            final InputStream in = stdout;
            final StringBuilder sb = new StringBuilder();
            Thread reader = new Thread(() -> {
                try (BufferedReader r = new BufferedReader(
                        new InputStreamReader(in,
                                StandardCharsets.UTF_8))) {
                    char[] buf = new char[8192];
                    int n;
                    while ((n = r.read(buf)) > 0) {
                        synchronized (sb) {
                            sb.append(buf, 0, n);
                        }
                        if (sb.length() > 4_000_000) break;
                    }
                } catch (Exception ignored) {
                }
            });
            reader.setDaemon(true);
            reader.start();
            if (!proc.waitFor(8, TimeUnit.SECONDS)) {
                proc.destroyForcibly();
                try { stdout.close(); } catch (Exception ignored) {}
                dbg("poll: dumpsys timed out");
                return null;
            }
            reader.join(2000);
            synchronized (sb) {
                return sb.toString();
            }
        } catch (Exception e) {
            dbg("poll: dumpsys exec failed: " + e);
            return null;
        } finally {
            if (stdout != null) try { stdout.close(); } catch (Exception ignored) {}
            if (proc != null) proc.destroyForcibly();
        }
    }

    /** Returns sessionId -> uid for target-app media players in the dump. */
    private Map<Integer, Integer> parseWanted(List<String> lines, int dumpLen) {
        sessionlessPkg = null;
        sessionlessPid = -1;
        sessionlessUid = -1;
        Map<Integer, Integer> wanted = new HashMap<>();
        PackageManager pm = getPackageManager();
        Map<Integer, Boolean> uidTargetCache = new HashMap<>();
        Map<Integer, String> uidPkg = new HashMap<>();
        // The dump's event log names the package for each player id, which
        // avoids depending on getPackagesForUid visibility for other apps.
        Map<Integer, String> piidPackage = new HashMap<>();
        // The dump's event log is a rolling window: a long-lived player's
        // "new player" line eventually rotates out (observed with Spotify
        // after ~1 h paused). Persist learned piid->package pairs so
        // detection survives that rotation.
        String saved = prefs.getString("piid_packages", "");
        if (!saved.isEmpty()) {
            for (String pair : saved.split(";")) {
                String[] kv = pair.split("=", 2);
                if (kv.length == 2) {
                    try {
                        piidPackage.put(Integer.parseInt(kv[0]), kv[1]);
                    } catch (NumberFormatException ignored) {
                    }
                }
            }
        }
        // Lines are already pre-filtered during streaming.
        boolean learned = false;
        // Piids visible in THIS dump (either line family). The persisted
        // map is pruned to these at the end of this method, so pairs for
        // players that are gone cannot linger forever or crowd out live
        // ones under the save cap. (v1.5.1)
        Set<Integer> seenPiids = new HashSet<>();
        for (String line : lines) {
            if (!line.contains("new player piid:")) continue;
            Matcher mPiid = P_PIID.matcher(line);
            Matcher mPkg = P_PKG.matcher(line);
            if (mPiid.find() && mPkg.find()) {
                String p = mPkg.group(1);
                int id = Integer.parseInt(mPiid.group(1));
                seenPiids.add(id);
                if (!p.equals(piidPackage.put(id, p))) {
                    learned = true;
                }
            }
        }
        int configLines = 0;
        int candidates = 0;
        for (String line : lines) {
            if (!line.contains("AudioPlaybackConfiguration piid:")) continue;
            configLines++;
            Matcher mUid = P_UID.matcher(line);
            Matcher mState = P_STATE.matcher(line);
            Matcher mSid = P_SID.matcher(line);
            Matcher mPiid = P_PIID.matcher(line);
            if (!mUid.find() || !mState.find() || !mSid.find()) continue;
            int uid = Integer.parseInt(mUid.group(1));
            String state = mState.group(1);
            int sid = Integer.parseInt(mSid.group(1));
            if (sid < -1 || sid == 0) continue;
            if (!state.equals("started") && !state.equals("paused")) continue;
            int piid = mPiid.find() ? Integer.parseInt(mPiid.group(1)) : -1;
            if (piid >= 0) seenPiids.add(piid);
            String pkg = piidPackage.get(piid);
            boolean target = pkg != null
                    && EqSpec.TARGET_PACKAGES.contains(pkg);
            if (!target) {
                Boolean cached = uidTargetCache.get(uid);
                if (cached == null) {
                    cached = false;
                    String[] pkgs = pm.getPackagesForUid(uid);
                    if (pkgs != null) {
                        for (String p : pkgs) {
                            if (EqSpec.TARGET_PACKAGES.contains(p)) {
                                cached = true;
                                pkg = p;
                                uidPkg.put(uid, p);
                                break;
                            }
                        }
                    }
                    uidTargetCache.put(uid, cached);
                }
                target = cached;
            }
            candidates++;
            dbg("poll: cand piid=" + piid + " uid=" + uid + " sid=" + sid
                    + " state=" + state + " pkg=" + pkg + " target=" + target, false);
            if (target && sid == -1) {
                // Sessionless player (Chromium/Brave AAudio): handled by
                // the global (session 0) fallback in pollDump.
                sessionlessPkg = pkg;
                sessionlessUid = uid;
                try {
                    sessionlessPid = Integer.parseInt(mUid.group(2));
                } catch (Exception ignored) {
                    sessionlessPid = -1;
                }
            } else if (target) {
                wanted.put(sid, uid);
                String lp = pkg != null ? pkg : uidPkg.get(uid);
                if (lp != null) {
                    synchronized (effectsLock) {
                        sessionPackages.put(sid, lp);
                    }
                }
            }
        }
        // Persist only pairs for players seen in this dump. A long-lived
        // player stays in the config lines even after its "new player"
        // line rotates out of the event log, so the rotation-survival
        // property is kept while dead pairs expire. Skipped when the dump
        // had no config lines at all (transient dump failure must not
        // wipe the map). (v1.5.1)
        if (configLines > 0) {
            piidPackage.keySet().retainAll(seenPiids);
            StringBuilder sb = new StringBuilder();
            int n = 0;
            for (Map.Entry<Integer, String> e : piidPackage.entrySet()) {
                if (n++ > 60) break;
                sb.append(e.getKey()).append('=').append(e.getValue())
                        .append(';');
            }
            if (learned || !sb.toString().equals(saved)) {
                prefs.edit().putString("piid_packages", sb.toString()).apply();
            }
        }
        lastCandidates = candidates;
        dbg("poll: dumpLen=" + dumpLen + " configs=" + configLines
                + " candidates=" + candidates + " wanted=" + wanted.keySet(), false);
        return wanted;
    }

    // ---- effects -----------------------------------------------------------

    private boolean isGenCurrent(int expectedGen) {
        synchronized (effectsLock) {
            return !destroyed && effectGeneration == expectedGen;
        }
    }

    private void logAttachLatency(int sid, boolean hires, long pollStartNanos) {
        long now = SystemClock.elapsedRealtimeNanos();
        double pollMs = (now - pollStartNanos) / 1_000_000.0;
        long poke = lastPokeNanos;
        String pokePart = (poke > 0L && now >= poke && (now - poke) < 10_000_000_000L)
                ? String.format(Locale.US, " pokeToAttach=%.1fms", (now - poke) / 1_000_000.0)
                : "";
        int count;
        double avg;
        double max;
        synchronized (effectsLock) {
            latencyCount++;
            latencySumMs += pollMs;
            if (pollMs > latencyMaxMs) latencyMaxMs = pollMs;
            count = latencyCount;
            avg = latencySumMs / count;
            max = latencyMaxMs;
        }
        dbg(String.format(Locale.US,
                "attach latency sid=%d engine=%s pollToAttach=%.1fms%s | stats count=%d avg=%.1fms max=%.1fms",
                sid, hires ? "hires" : "standard", pollMs, pokePart, count, avg, max));
    }

    private boolean commitEffectIfCurrent(int sid, DynamicsProcessing fx, int expectedGen,
                                          boolean usedHires, boolean wantHires, long pollStartNanos) {
        synchronized (effectsLock) {
            hiresRetryAtMs.remove(sid);
            if (destroyed || effectGeneration != expectedGen) {
                dbg("effect released sid=" + sid + " reason=stale_gen");
                safeRelease(fx);
                return false;
            }
            DynamicsProcessing prev = effects.put(sid, fx);
            effectHires.put(sid, usedHires);
            if (prev != null && prev != fx) {
                dbg("effect released sid=" + sid + " reason=replaced");
                safeRelease(prev);
            }
            engineFallback = wantHires && !usedHires;
        }
        logAttachLatency(sid, usedHires, pollStartNanos);
        return true;
    }

    private boolean createEffectSafely(int sid, int expectedGen, long pollStartNanos) {
        boolean wantHires = prefs.getBoolean(EqSpec.KEY_HIRES, true);
        if (wantHires) {
            DynamicsProcessing fx = tryBuildFx(sid, true);
            if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, true, true, pollStartNanos);
            if (!isGenCurrent(expectedGen)) return false;
            // Transient race seen on device: right after the previous app
            // instance dies, its effect still holds the session's singleton
            // slot for a moment and the first create fails with error -3.
            // Defer the one retry to a later poll instead of sleeping on
            // the poll thread, which stalled all other detection. (v1.5.1)
            long now = SystemClock.elapsedRealtime();
            synchronized (effectsLock) {
                Long at = hiresRetryAtMs.get(sid);
                if (at == null) {
                    hiresRetryAtMs.put(sid, now + 2000);
                    dbg("hires create deferred sid=" + sid + " (retry on next poll)");
                    return false;
                }
                if (now < at) return false;
                hiresRetryAtMs.remove(sid);
            }
            if (!isGenCurrent(expectedGen)) return false;
            fx = tryBuildFx(sid, true);
            if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, true, true, pollStartNanos);
            dbg("hires engine rejected -> falling back to standard engine");
        }
        if (!isGenCurrent(expectedGen)) return false;
        DynamicsProcessing fx = tryBuildFx(sid, false);
        if (fx != null) return commitEffectIfCurrent(sid, fx, expectedGen, false, wantHires, pollStartNanos);
        dbg("effect create FAILED sid=" + sid + ": " + lastCreateError);
        if (lastCreateError.contains("invalid parameter")) {
            // Another EQ app (e.g. Poweramp) owns this session; the
            // singleton DynamicsProcessing slot is taken. Surface the
            // reason on the main screen instead of failing silently.
            prefs.edit().putString(EqSpec.KEY_STATUS,
                    "他のEQアプリが使用中です（Poweramp等をオフにしてください）").apply();
        }
        return false;
    }

    private void releaseEffectLocked(int sid, String reason) {
        DynamicsProcessing fx = effects.remove(sid);
        effectHires.remove(sid);
        hiresRetryAtMs.remove(sid);
        if (fx != null) {
            dbg("effect released sid=" + sid + " reason=" + reason);
            safeRelease(fx);
        }
    }

    private static void safeRelease(DynamicsProcessing fx) {
        if (fx != null) {
            try {
                fx.setEnabled(false);
                fx.release();
            } catch (RuntimeException ignored) {
            }
        }
    }

    private DynamicsProcessing tryBuildFx(int sid, boolean hires) {
        try {
            Engine eng = getOrComputeEngine(hires);
            float preamp = EqSpec.getPreamp(prefs);
            DynamicsProcessing fx =
                    new DynamicsProcessing(0, sid, buildConfig(eng, preamp));
            boolean eqActive = EqSpec.isEqActive(prefs);
            fx.setEnabled(eqActive);
            dbg("effect created sid=" + sid + " engine="
                    + (hires ? "hires" : "standard")
                    + " enabled=" + fx.getEnabled());
            dbg(String.format(Locale.US,
                    "effective config sid=%d engine=%s sr=%d bands=%d block=%d preamp=%.2fdB limiter=(on,thr=%.1fdB,atk=%.1fms,rel=%.1fms,ratio=%.1f,post=%.1fdB,link=0)",
                    sid, eng.hires ? "hires" : "standard", eng.sampleRate, eng.bands, eng.blockSize,
                    preamp, EqSpec.LIMITER_THRESHOLD_DB, EqSpec.LIMITER_ATTACK_MS,
                    EqSpec.LIMITER_RELEASE_MS, EqSpec.LIMITER_RATIO, EqSpec.LIMITER_POST_GAIN_DB));
            return fx;
        } catch (Exception e) {
            dbg("effect create failed engine="
                    + (hires ? "hires" : "standard") + " sid=" + sid
                    + ": " + e);
            lastCreateError = String.valueOf(e);
            return null;
        }
    }

    /** Global (session 0) effect for sessionless players such as Brave. */
    private boolean createGlobalSafely(int expectedGen, long pollStartNanos) {
        boolean wantHires = prefs.getBoolean(EqSpec.KEY_HIRES, true);
        DynamicsProcessing fx = null;
        boolean usedHires = false;
        if (wantHires) {
            fx = tryBuildFx(0, true);
            if (fx == null && isGenCurrent(expectedGen)) {
                // Same deferred retry as createEffectSafely. (v1.5.1)
                long now = SystemClock.elapsedRealtime();
                boolean defer;
                synchronized (effectsLock) {
                    if (globalRetryAtMs == 0L) {
                        globalRetryAtMs = now + 2000;
                        defer = true;
                    } else if (now < globalRetryAtMs) {
                        defer = true;
                    } else {
                        globalRetryAtMs = 0L;
                        defer = false;
                    }
                }
                if (defer) {
                    dbg("global: hires create deferred (retry on next poll)");
                    return false;
                }
                if (isGenCurrent(expectedGen)) fx = tryBuildFx(0, true);
            }
            if (fx != null) usedHires = true;
        }
        if (fx == null && isGenCurrent(expectedGen)) {
            if (wantHires) dbg("global: hires rejected -> standard fallback");
            fx = tryBuildFx(0, false);
        }
        if (fx != null) {
            synchronized (effectsLock) {
                if (destroyed || effectGeneration != expectedGen || !effects.isEmpty()) {
                    dbg("effect released sid=0 reason=stale_global");
                    safeRelease(fx);
                    return false;
                }
                if (globalFx != null && globalFx != fx) {
                    dbg("effect released sid=0 reason=replaced");
                    safeRelease(globalFx);
                }
                globalFx = fx;
                globalUsedHires = usedHires;
                globalRetryAtMs = 0L;
                engineFallback = wantHires && !usedHires;
            }
            logAttachLatency(0, usedHires, pollStartNanos);
            dbg("global effect active for sessionless player: " + sessionlessPkg);
            return true;
        } else {
            dbg("global effect FAILED: " + lastCreateError);
            if (lastCreateError.contains("invalid parameter")) {
                prefs.edit().putString(EqSpec.KEY_STATUS,
                        "他のEQアプリが使用中です（Poweramp等をオフにしてください）").apply();
            }
            return false;
        }
    }

    private void releaseGlobalLocked(String reason) {
        if (globalFx != null) {
            safeRelease(globalFx);
            globalFx = null;
            dbg("effect released sid=0 reason=" + reason);
        }
        globalUsedHires = false;
        globalRetryAtMs = 0L;
    }

    private DynamicsProcessing.Config buildConfig(Engine eng, float preamp) {
        DynamicsProcessing.Config.Builder b = new DynamicsProcessing.Config.Builder(
                DynamicsProcessing.VARIANT_FAVOR_FREQUENCY_RESOLUTION, 2,
                true, eng.bands, false, 0, false, 0, true);
        b.setPreferredFrameDuration(eng.hires ? FRAME_MS_HI : FRAME_MS_STD);
        DynamicsProcessing.Config cfg = b.build();
        cfg.setInputGainAllChannelsTo(preamp);
        for (int ch = 0; ch < 2; ch++) {
            DynamicsProcessing.Eq eq = cfg.getPreEqByChannelIndex(ch);
            for (int i = 0; i < eng.bands; i++) {
                eq.setBand(i, new DynamicsProcessing.EqBand(
                        true, eng.edges[i], eng.gains[i]));
            }
        }
        cfg.setLimiterAllChannelsTo(new DynamicsProcessing.Limiter(
                true, true, 0,
                EqSpec.LIMITER_ATTACK_MS, EqSpec.LIMITER_RELEASE_MS,
                EqSpec.LIMITER_RATIO, EqSpec.LIMITER_THRESHOLD_DB,
                EqSpec.LIMITER_POST_GAIN_DB));
        return cfg;
    }

    // ---- engine computation -------------------------------------------------

    private Engine getOrComputeEngine(boolean hires) {
        int sr = outputSampleRate();
        long key = ((long) sr << 1) | (hires ? 1L : 0L);
        synchronized (engineLock) {
            Engine cached = engineCache.get(key);
            if (cached != null) return cached;
        }
        Engine computed = computeEngine(hires, sr);
        synchronized (engineLock) {
            Engine existing = engineCache.get(key);
            if (existing != null) return existing;
            engineCache.put(key, computed);
            return computed;
        }
    }

    private int outputSampleRate() {
        try {
            String s = audioManager.getProperty(
                    AudioManager.PROPERTY_OUTPUT_SAMPLE_RATE);
            int sr = Integer.parseInt(s);
            if (sr >= 8000 && sr <= 384000) {
                return sr;
            }
        } catch (Exception ignored) {
        }
        return 48000;
    }

    private Engine computeEngine(boolean hires, int sr) {
        Engine eng = new Engine();
        eng.hires = hires;
        eng.bands = hires ? BANDS_HI : BANDS_STD;
        eng.sampleRate = sr;
        // Native block size: next power of two >= frame duration * rate.
        double desired = (hires ? FRAME_MS_HI : FRAME_MS_STD) * sr / 1000.0;
        int block = 8;
        while (block < desired) {
            block <<= 1;
        }
        eng.blockSize = block;

        float[] edges = new float[eng.bands];
        double lo = Math.log(25.0);
        double hi = Math.log(sr / 2.0);
        for (int i = 0; i < eng.bands; i++) {
            edges[i] = (float) Math.exp(lo + (hi - lo) * i / (eng.bands - 1));
        }
        eng.edges = edges;

        float[] bandGains = EqSpec.getGains(prefs);
        float[] bandQs = EqSpec.getQs(prefs);
        float[] out = new float[eng.bands];
        if (hires) {
            // Bin-aware: simulate the native claim rule (bands claim FFT
            // bins in order, up to their cutoff bin) and set each band's
            // gain to the mean desired gain over the bins it will claim.
            int half = block / 2 + 1;
            double[] targetBin = new double[half];
            // Keep DC bin (k=0) at 0 dB to avoid amplifying DC offset and wasting limiter headroom.
            targetBin[0] = 0.0;
            for (int k = 1; k < half; k++) {
                double f = Math.max(k * (double) sr / block, 10.0);
                targetBin[k] = targetDb(f, bandGains, bandQs, sr);
            }
            int binNext = 0;
            double ratio = edges[1] / edges[0];
            for (int i = 0; i < eng.bands; i++) {
                int binStop = (int) (0.5 + edges[i] * (double) block / sr);
                int end = Math.min(binStop, half - 1);
                if (end >= binNext) {
                    double sum = 0;
                    for (int k = binNext; k <= end; k++) {
                        sum += targetBin[k];
                    }
                    out[i] = (float) (sum / (end - binNext + 1));
                } else {
                    double center = edges[i] / Math.sqrt(ratio);
                    out[i] = (float) targetDb(center, bandGains, bandQs, sr);
                }
                binNext = binStop + 1;
            }
        } else {
            double ratio = edges[1] / edges[0];
            double sqrtR = Math.sqrt(ratio);
            for (int i = 0; i < eng.bands; i++) {
                double center = edges[i] / sqrtR;
                out[i] = (float) targetDb(center, bandGains, bandQs, sr);
            }
        }
        eng.gains = out;
        dbg("engine computed: hires=" + hires + " bands=" + eng.bands
                + " sr=" + sr + " block=" + block);
        return eng;
    }

    private static double targetDb(double f, float[] gains, float[] qs,
                                   double fs) {
        double sum = 0;
        for (int i = 0; i < EqSpec.FREQS.length; i++) {
            if (gains[i] == 0f) continue;
            if (i == EqSpec.SHELF_INDEX) {
                sum += shelfLoDb(f, EqSpec.FREQS[i], gains[i], qs[i], fs);
            } else {
                sum += peakDb(f, EqSpec.FREQS[i], gains[i], qs[i], fs);
            }
        }
        return sum;
    }

    private static double peakDb(double f, double f0, double G, double Q,
                                 double fs) {
        double A = Math.pow(10, G / 40.0);
        double w0 = 2 * Math.PI * f0 / fs;
        double al = Math.sin(w0) / (2 * Q);
        double cw = Math.cos(w0);
        return magDb(f, 1 + al * A, -2 * cw, 1 - al * A,
                1 + al / A, -2 * cw, 1 - al / A, fs);
    }

    private static double shelfLoDb(double f, double f0, double G, double Q,
                                    double fs) {
        double A = Math.pow(10, G / 40.0);
        double w0 = 2 * Math.PI * f0 / fs;
        double al = Math.sin(w0) / (2 * Q);
        double cw = Math.cos(w0);
        double s = 2 * Math.sqrt(A) * al;
        return magDb(f,
                A * ((A + 1) - (A - 1) * cw + s),
                2 * A * ((A - 1) - (A + 1) * cw),
                A * ((A + 1) - (A - 1) * cw - s),
                (A + 1) + (A - 1) * cw + s,
                -2 * ((A - 1) + (A + 1) * cw),
                (A + 1) + (A - 1) * cw - s, fs);
    }

    private static double magDb(double f, double b0, double b1, double b2,
                                double a0, double a1, double a2, double fs) {
        double w = 2 * Math.PI * f / fs;
        double c1 = Math.cos(w), c2 = Math.cos(2 * w);
        double nb = b0 * b0 + b1 * b1 + b2 * b2
                + 2 * b1 * (b0 + b2) * c1 + 2 * b0 * b2 * c2;
        double na = a0 * a0 + a1 * a1 + a2 * a2
                + 2 * a1 * (a0 + a2) * c1 + 2 * a0 * a2 * c2;
        return 10 * Math.log10(nb / na);
    }

    // ---- status / notification -------------------------------------------

    /** Human-readable app name for a package (status line, not a number). */
    private String appLabel(String pkg) {
        if (pkg == null) {
            return "対象アプリ";
        }
        String label = labelCache.get(pkg);
        if (label != null) {
            return label;
        }
        label = pkg;
        try {
            PackageManager pm = getPackageManager();
            label = pm.getApplicationLabel(
                    pm.getApplicationInfo(pkg, 0)).toString();
        } catch (Exception ignored) {
            switch (pkg) {
                case "com.spotify.music":
                    label = "Spotify";
                    break;
                case "com.google.android.youtube":
                    label = "YouTube";
                    break;
                case "com.google.android.apps.youtube.music":
                    label = "YouTube Music";
                    break;
                case "com.brave.browser":
                    label = "Brave";
                    break;
                case "com.sonyericsson.music":
                    label = "Music";
                    break;
                default:
                    break;
            }
        }
        labelCache.put(pkg, label);
        return label;
    }

    private void applyEqActiveState() {
        boolean active = EqSpec.isEqActive(prefs);
        synchronized (effectsLock) {
            for (DynamicsProcessing fx : effects.values()) {
                try { fx.setEnabled(active); } catch (RuntimeException ignored) {}
            }
            if (globalFx != null) {
                try { globalFx.setEnabled(active); } catch (RuntimeException ignored) {}
            }
        }
        dbg("eq bypass toggled active=" + active);
        updateStatus();
    }

    private void applyLiveCurveUpdate() {
        synchronized (engineLock) {
            engineCache.clear();
        }
        float preamp = EqSpec.getPreamp(prefs);
        Engine engHi = getOrComputeEngine(true);
        Engine engStd = getOrComputeEngine(false);
        boolean defaultHires = prefs.getBoolean(EqSpec.KEY_HIRES, true) && !engineFallback;
        // Each live effect gets the gains of the engine it was built with;
        // sessions can be mixed (one hires, one standard fallback), and a
        // single shared engine would push wrong band counts/edges into
        // the odd one out. (v1.5.1)
        synchronized (effectsLock) {
            for (Map.Entry<Integer, DynamicsProcessing> e : effects.entrySet()) {
                Boolean h = effectHires.get(e.getKey());
                Engine eng = (h != null ? h : defaultHires) ? engHi : engStd;
                updateFxLive(e.getValue(), eng, preamp);
            }
            if (globalFx != null) {
                updateFxLive(globalFx, globalUsedHires ? engHi : engStd, preamp);
            }
        }
        dbg(String.format(Locale.US, "live curve updated engines=per-session preamp=%.2fdB",
                preamp));
    }

    private void updateFxLive(DynamicsProcessing fx, Engine eng, float preamp) {
        try {
            fx.setInputGainAllChannelsTo(preamp);
            for (int i = 0; i < eng.bands; i++) {
                fx.setPreEqBandAllChannelsTo(i, new DynamicsProcessing.EqBand(
                        true, eng.edges[i], eng.gains[i]));
            }
        } catch (RuntimeException e) {
            dbg("live curve update failed: " + e);
        }
    }

    private void updateStatus() {
        String s;
        String snapshot;
        synchronized (effectsLock) {
            boolean hi = prefs.getBoolean(EqSpec.KEY_HIRES, true)
                    && !engineFallback;
            String engName = hi ? "hires" : "standard";
            String engineSuffix =
                    hi ? "（高精度エンジン）" : "（標準エンジン）";
            boolean eqActive = EqSpec.isEqActive(prefs);
            if (!effects.isEmpty()) {
                Set<String> names = new LinkedHashSet<>();
                StringBuilder sb = new StringBuilder();
                for (Integer sid : effects.keySet()) {
                    String pkg = sessionPackages.get(sid);
                    names.add(appLabel(pkg));
                    if (sb.length() > 0) sb.append(",");
                    sb.append(sid).append("=").append(pkg != null ? pkg : "unknown");
                }
                s = (eqActive ? "適用中: " : "バイパス中（素の音）: ") + String.join("、", names) + engineSuffix;
                snapshot = "state=" + (eqActive ? "active" : "bypass") + " sids={" + sb + "} global=none engine=" + engName;
            } else if (globalFx != null) {
                s = (eqActive ? "適用中: " : "バイパス中（素の音）: ") + appLabel(sessionlessPkg)
                        + "（全体セッション）" + engineSuffix;
                snapshot = "state=" + (eqActive ? "active" : "bypass") + " sids={} global=" + sessionlessPkg + " engine=" + engName;
            } else {
                s = eqActive ? "対象アプリの再生待ち" : "EQオフ中（待機）";
                snapshot = "state=" + (eqActive ? "idle" : "idle_bypass") + " engine=" + engName;
            }
            if (!snapshot.equals(lastStatusSnapshot)) {
                lastStatusSnapshot = snapshot;
                dbg("status snapshot: " + snapshot);
            }
        }
        prefs.edit().putString(EqSpec.KEY_STATUS, s).apply();
        // v1.1 (user request): no playback-status notification. The
        // status text lives only in the app; the foreground-service
        // notification stays static and minimal.
    }

    private Notification buildNotification() {
        android.app.PendingIntent openApp = android.app.PendingIntent.getActivity(
                this, 0,
                new Intent(this, MainActivity.class)
                        .addFlags(Intent.FLAG_ACTIVITY_SINGLE_TOP),
                android.app.PendingIntent.FLAG_UPDATE_CURRENT
                        | android.app.PendingIntent.FLAG_IMMUTABLE);
        return new Notification.Builder(this, CHANNEL_ID)
                .setSmallIcon(android.R.drawable.ic_media_play)
                .setContentTitle("Pudding EQ")
                .setContentText("常駐中")
                .setContentIntent(openApp)
                .setOngoing(true)
                .build();
    }

    @Override
    public void onDestroy() {
        dbg("service onDestroy");
        synchronized (effectsLock) {
            destroyed = true;
            effectGeneration++;
            for (Integer sid : new HashSet<>(effects.keySet())) {
                releaseEffectLocked(sid, "on_destroy");
            }
            releaseGlobalLocked("on_destroy");
        }
        try {
            audioManager.unregisterAudioPlaybackCallback(callback);
        } catch (RuntimeException ignored) {
        }
        try {
            audioManager.unregisterAudioDeviceCallback(deviceCallback);
        } catch (RuntimeException ignored) {
        }
        try {
            unregisterReceiver(screenReceiver);
        } catch (RuntimeException ignored) {
        }
        if (pollHandler != null) {
            pollHandler.removeCallbacksAndMessages(null);
        }
        if (pollThread != null) {
            pollThread.quitSafely();
        }
        prefs.edit().putString(EqSpec.KEY_STATUS, "サービス停止中").apply();
        super.onDestroy();
    }

    @Override
    public IBinder onBind(Intent intent) {
        return null;
    }
}
