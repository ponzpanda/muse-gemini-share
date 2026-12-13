# Pudding EQ

Spotify / YouTube / YouTube Music / Brave / Sony Music（com.sonyericsson.music）の再生セッションにだけ DynamicsProcessing EQ を当てるシンプルな自作アプリ。
EQは v1.0 から固定（ユーザー指示で調整パラメーターは廃止）。固定カーブ（2026-11-29 バランス）：
プリアンプ −2.25 dB / 50Hz +4.75 Q0.9 / 80Hz ローシェルフ +4.75 Q0.71 / 200Hz −4.5 Q0.8 / 2500Hz +3.0 Q2.0 / 4500Hz −2.5 Q1.5 / 8200Hz −5.0 Q3.0。
PC（Equalizer APO）と同じバランス。カーブを変えるときは EqSpec の定数を変えて再ビルドする。

## 方式（v0.2〜）

公開APIの EqBand には Q がない。AOSP ネイティブ実装（DPFrequency）では、周波数分解能バリアントの
各バンドは「カットオフ周波数までの帯域にゲインを一律適用」する階段状タイルとして動作する。
そこでアプリ側で RBJ 式（ピーキング/ローシェルフ、Q付き）の目標カーブを計算し、
25Hz〜24kHz に対数間隔で48点サンプリングしてバンドゲインとして与える。
シミュレーション誤差は RMS 約0.3 dB（最急峻なノッチ斜面で最大約1.5 dB、実際はFFT窓でさらに滑らか）。
スライダー変更は setPreEqBandAllChannelsTo / setInputGainAllChannelsTo でライブ更新（再生成なし、無音断なし）。

- パッケージ: app.muse.puddingeq
- ソース: app/src/main/java/app/muse/puddingeq/（EqSpec / MainActivity / EqService）
- セッションIDとUIDは @SystemApi のためリフレクションで取得（Wavelet と同じ方式）
- エフェクトは DynamicsProcessing(priority, sessionId, config) の3引数コンストラクタで作成（2引数版と setConfig は非公開）

## 初回セットアップ（1回だけ）

要 PC + adb（USBデバッグ有効化）:

```
adb shell pm grant app.muse.puddingeq android.permission.DUMP
```

## ビルド（VMではGradleデーモンがレジストリ消失で死ぬため手動パイプライン）

```
source ~/workspace/tools/env.sh
BT=$ANDROID_HOME/build-tools/36.0.0
AJ=$ANDROID_HOME/platforms/android-36/android.jar
W=manual-build; mkdir -p $W/classes $W/dex
sed 's/<manifest /<manifest package="app.muse.puddingeq" /' app/src/main/AndroidManifest.xml > $W/AndroidManifest.xml
$BT/aapt2 link -o $W/app-unsigned.apk -I $AJ --manifest $W/AndroidManifest.xml --min-sdk-version 29 --target-sdk-version 36 --version-code 1 --version-name 0.1
javac -encoding UTF-8 -source 17 -target 17 -cp $AJ -d $W/classes $(find app/src/main/java -name '*.java')
$BT/d8 --min-api 29 --output $W/dex $(find $W/classes -name '*.class')
(cd $W/dex && zip -q -X ../app-unsigned.apk classes.dex)
$BT/zipalign -f 4 $W/app-unsigned.apk $W/app-aligned.apk
$BT/apksigner sign --ks debug.keystore --ks-pass pass:android --key-pass pass:android --out PuddingEQ.apk $W/app-aligned.apk
```

署名は同梱の debug.keystore（pass: android）。更新版を上書きインストールするには同じ鍵で署名すること。

## Version history and hard-won findings (2026-11-28)

- v0.1/v0.2: session detection via AudioPlaybackCallback + reflection on
  getSessionId()/getClientUid(). FAILED silently: the framework anonymizes
  configs for non-privileged callers (AudioService checks
  MODIFY_AUDIO_ROUTING, a signature permission; DUMP does not help).
  Observed values were uid=-1 / sessionId=0 for every config.
- v0.3: added debug logging (logcat tag "PuddingEQ" + in-app debug view fed
  from SharedPreferences KEY_DEBUG). This is what made the anonymization
  visible. Keep this instrumentation in future builds.
- v0.4: switched detection to Wavelet's method: run
  `/system/bin/dumpsys audio` from the app (works because the app holds the
  DUMP permission) and parse the AudioPlaybackConfiguration lines
  (u/pid, state, sessionId). FAILED to match: package lookup via
  PackageManager.getPackagesForUid(otherUid) returns nothing useful under
  package-visibility rules.
- v0.5 (WORKING, user-confirmed audibly 2026-11-28 01:50): package matching
  now joins on piid using the dump's own event-log lines
  ("new player piid:N ... package:com.spotify.music ... session:S"), with
  getPackagesForUid kept only as a fallback. Poll every 3s on a
  HandlerThread; the anonymized playback callback is kept as a change poke.
  Exec reading drains on a helper thread with an 8s waitFor timeout.
- DynamicsProcessing is a singleton per session on this HAL: if another
  EQ app (Poweramp Equalizer) creates one first, our creation throws
  UnsupportedOperationException "AudioEffect: invalid parameter operation"
  on every retry. Whoever attaches first wins; the apps cannot coexist on
  the same session. Poweramp must be OFF while Pudding EQ is used.
- Spotify's playback player is AAudio, session persists across pause
  (state started/paused both appear in the dump); attach in both states.
- v0.6 (2026-11-28, user request): Material redesign + resident-by-design.
  Theme changed to Theme.Material (top app bar shows the app name, so the
  content no longer slides under the status-bar clock). Controls use the
  Material slider pattern (header line with name + value, full-width slider
  below) so large font scales never wrap labels mid-word. Debug log and
  permission details moved into a collapsed "トラブルシューティング"
  section at the bottom (function kept, incl. the emergency service
  switch and a clear-log button). The service is now always on: a one-time
  migration (prefs flag resident_v06) enables it, MainActivity auto-starts
  it on launch, and a BootReceiver starts it on BOOT_COMPLETED. If effect
  creation fails with "invalid parameter" (another EQ app owns the
  session), the main status line now says so instead of failing silently.
  Verified on device: versionName 0.6 installed, EqService isForeground
  after a plain app launch.
- v0.7 (2026-11-28, high-resolution engine): AOSP source analysis showed
  the real accuracy limit is FFT-bin quantization, not band count: the
  default preferred frame duration (10 ms) gives a 512-point FFT at
  48 kHz (93.75 Hz bins), so the 50/80/200 Hz region collapses into ~3
  bins and the end-to-end error vs the RBJ target is ~1.9 dB RMS in
  simulation (the v0.2-era 0.3 dB figure ignored bin quantization).
  The hires engine sets the preferred frame duration to 42.6 ms
  (2048-point FFT, 23.4 Hz bins; 42.667 ms would round up to 4096),
  uses the per-stage maximum of 128 bands, computes the target curve at
  the actual output sample rate, and sets each band's gain to the mean
  target over exactly the FFT bins the native claim rule will assign to
  it. Simulated end-to-end error: ~0.20 dB RMS / ~0.63 dB max, about a
  tenth of the standard path. Cost: ~+33 ms latency, so a main-screen
  switch selects hires (music) vs standard (video, the old 48-band /
  10 ms path). Switching sends ACTION_RECREATE (configs are fixed at
  creation). Verified on device: logs show "engine computed: hires=true
  bands=128 sr=48000 block=2048" and "effect created ... engine=hires".
  One transient found: right after the previous app instance is killed,
  its effect holds the session slot briefly and the first create fails
  with error -3; createEffectLocked now retries hires once after 2 s
  before falling back to standard.
- v0.8–v0.8.2 (2026-11-28, Brave fix): Brave (Chromium AAudio) plays with
  sessionId -1 — it never allocates an audio session, so per-session
  effects had nothing to attach to and Brave was silently unprocessed.
  v0.8 adds a global (session 0) fallback effect, active only while a
  sessionless target player is present AND no per-session effect exists
  (avoids double processing). Two follow-up bugs were found by live
  log inspection: the dumpsys event log rotates, so a long-lived
  player's piid->package line disappears (Spotify went pkg=null after
  ~1 h paused) — fixed with a <queries> manifest declaration for the
  four target packages (makes getPackagesForUid work) plus a persisted
  piid->package map; and the sessionId regex (\d+) did not match "-1",
  which had silently disabled the whole sessionless path — fixed to
  (-?\d+). Verified live while Brave was playing: "cand ... sid=-1
  pkg=com.brave.browser target=true" followed by "effect created sid=0
  engine=hires" and "global effect active".
- v0.9 (2026-11-28, Brave audibility): the session-0 effect existed and
  was enabled in AudioFlinger's dump but was NOT audible on Brave's
  AAudio track. The flinger track table showed the track itself carries
  a real session id (e.g. 19817) even though the player reports -1.
  v0.9 therefore also runs `dumpsys media.audio_flinger` when a
  sessionless target player is present, maps its pid to the track
  session, and attaches per-session (the proven path); the global
  effect remains only as a last resort. USER-CONFIRMED WORKING on
  Brave the same night ("行けてます").
- v1.0 (2026-11-29): both pending requests from the user are in, plus a
  balance update. (1) The status line now names the app ("適用中:
  Spotify") via a session->package map filled during parsing (including
  the flinger-mapped sessionless path) and PackageManager labels.
  (2) The user had been running the preamp at 0 dB, so 0 dB is now the
  fixed value; bass went +4.5 -> +5.0 on both 50 Hz and the 80 Hz shelf
  ("a little more bass"); the rest of the curve is unchanged. The same
  balance was applied to the PC's Equalizer APO config the same day.
  (3) EQ parameters are gone from the UI by request: EqSpec constants
  are pinned into prefs by a one-time migration (KEY_FIXED_V10), the
  sliders/reset button were removed, and the screen is status + engine
  switch + a read-only curve summary + troubleshooting. (4) Battery:
  polling is adaptive — 3 s while anything is playing/attached, 15 s
  when fully idle; the playback-callback poke still triggers an
  immediate poll, so attach latency is unchanged in the common path.
  Material theme/UI rules from v0.6 are unchanged.
  Built and staged on the PC 2026-11-29; install was pending the phone
  being plugged in (adb saw no device that morning). NOTE: v1.0 was
  never installed — v1.1 superseded it the same morning (below), and
  v1.1 was installed and verified on device at 08:17 (service up,
  idle polling backed off to 15 s as designed).
- v1.1 (2026-11-29): two corrections from the user's own listening.
  (1) Bass: at preamp 0 the user had already tried +5.0 by hand and
  some songs clipped; their settled value is +4.75 (+0.25 over the old
  +4.5), so DEFAULT_GAINS for 50 Hz / 80 Hz shelf are 4.75 and the
  fixed-curve migration key moved to fixed_v11. The PC's Equalizer APO
  config was corrected to +4.75 the same morning (the +5.0 build is
  kept as config.txt.bass50-20261129). (2) No more playback-status
  notification: updateStatus writes only to prefs (the in-app status
  line), and the foreground-service notification is now static
  ("Pudding EQ / 常駐中") on a new IMPORTANCE_MIN channel (eq_quiet).
  An FGS notification cannot be removed entirely on Android; the user
  can also hide it via system notification settings without stopping
  the service.
- EQ performance study with Gemini (standing policy from 2026-11-29:
  keep studying and apply what holds up; save battery; respond faster;
  gradual improvements are fine). Round 1: study-2026-11-29.md —
  shortlist: (1) enable the DP limiter stage as a clipping safety net
  for the preamp-0 / boosted-bass balance (curve unchanged; needs AOSP
  + on-device verification), (2) event-driven detection with a longer
  backstop poll, (3) Config caching + measuring real attach latency
  before optimizing it.
- v1.2 (2026-11-29): added Sony's Music app (com.sonyericsson.music,
  found on the user's phone via pm list packages) to TARGET_PACKAGES,
  the manifest <queries> list, the label fallbacks, and the activity
  subtitle. Installed and service-verified on device the same morning.
- v1.3 (2026-11-29): preamp 0 -> -2.25 dB, the middle ground the user
  chose between 0 and the original -4.5 after the headroom discussion
  (the summed curve peaks at +8.52 dB / 46 Hz, so preamp 0 can clip on
  loud low-frequency content before the Bluetooth encode; -2.25 keeps
  most of the loudness, and phone volume via absolute volume makes up
  the rest after decoding). Migration key moved to fixed_v13. The PC's
  Equalizer APO config was set to -2.25 the same morning (verified by
  readback; the preamp-0 file is kept as config.txt.preamp0-20261129).
  The app build was staged on the PC the same morning and installed
  later that day over USB (versionName 1.3 verified; service log
  shows the v1.3 banner and DUMP granted=true).
- v1.4 (2026-11-30): safety-net limiter + lifecycle hardening.
  Limiter: threshold -1.0 dB / attack 1 ms / release 60 ms / ratio
  10 / postGain 0 (the middle of two Gemini reviews; constants in
  EqSpec). EqService restructured to a single effectsLock with
  effect creation OUTSIDE the lock and a generation-checked commit
  (createEffectSafely / createGlobalSafely, stale creations are
  released immediately) - this architecture came from the app-side
  Gemini's clean-room rewrite, verified by applying its diff to the
  pristine v1.3 tree and compiling before adoption. Engine cache
  keyed by (hires, sampleRate); attach-latency logging (poll and
  callback-poke origins); staged idle backstop 15 s -> 30 s after 4
  consecutive idle polls; MainActivity preference listener is now a
  strong-referenced field (the anonymous listener could be GC'd and
  silently stop status updates). KEY_FIXED_V10 renamed to
  KEY_FIXED_CURVE (stored value "fixed_v13" unchanged). Device
  verified 2026-11-30: versionName 1.4, v1.4 banner, effect created
  WITH the limiter on the hires engine (no invalid-parameter error),
  first attach-latency sample pollToAttach=246.6 ms /
  pokeToAttach=241.0 ms.

## 開発フロー（GitHub、2026-11-29 ユーザー指示）

リポジトリ: https://github.com/ponzpanda/pudding-eq （private）

- 改善バックログは GitHub Issues で管理する（#1 リミッター、#2 イベント駆動化、#3 遅延実測）。
- バージョンごとにタグを打ち、Release に APK を添付する（v1.3 から開始）。
- 変更はコミット単位で履歴を残し、検証が済んだら push する。大きな変更はブランチを切る。
- 学習ノート（study-*.md）もこのリポジトリで版管理する。

- v1.5 (2026-11-30, Gemini-built / Claude-verified, device-verified the same
  night): file debug log at getExternalFilesDir/debug.log (256KB rotation,
  timestamped, readable via adb shell cat) with an effective-config line per
  effect creation, change-only status snapshots, attach-latency stats and
  release reasons; streaming dumpsys line filter; Material 3 UI (framework
  system colors); boot notification instead of the prohibited FGS start on
  API 35+; usage-filtered playback pokes; screen-off 60s backstop;
  sample-rate-change rebuilds; hires DC bin forced to 0 dB; EQ bypass toggle;
  EqTuningActivity (preamp -6..0, per-band gain/Q, live apply on release,
  reset-to-best). Post-verification fix round: enforceIntentFilter removed
  (it broke `am start -n`), banner wording updated, EqSpec comments restored.
  Only unverified item: the boot-notification tap flow (next reboot).
- v1.5.1 (2026-12-07, Muse, from the independent review of v1.5): three
  minor hardening fixes, no change to the curve math or steady-state gains.
  (1) Live curve updates now use each effect's own engine (per-session
  effectHires map + globalUsedHires) instead of one global engine choice
  derived from the shared engineFallback flag, so mixed hires/standard
  sessions cannot receive the wrong band layout. (2) The hires-create
  transient retry no longer sleeps 2 s on the poll thread; it is deferred
  to a later poll (hiresRetryAtMs / globalRetryAtMs deadlines). (3) The
  persisted piid->package map is pruned to piids seen in the current dump
  (config lines keep long-lived players alive), so dead pairs expire
  instead of crowding the 60-entry save; pruning is skipped when a dump
  has no config lines. Device-verified: install -r Success, versionCode 16,
  [v1.5.1] onCreate banner in debug.log, DUMP granted.
