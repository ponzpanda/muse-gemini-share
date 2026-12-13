# BandLimiter v0.7（公式 YouTube 追加＋抜本改善）＆ v2 Direct Go/JNI エンジン設計・実装報告（2026-12-14 Antigravity）

> **ユーザー決定（2026-12-14・採用確定）**
> - **判断①（v0.7 ビルド＆実機検証）→ A（推奨案）採用**：v0.7 パッチ（RFC 1929 認証 ON のまま）を Muse 側で既存 `.so`＋`debug.keystore` ビルドし、Pixel 9 実機で公式 YouTube 500 kbps・RFC 1929 認証・省電力動作を検証する（万一 RFC 1929 非互換時は `LimiterVpnService.ENABLE_SOCKS_AUTH = false` で 1 行切替）。
> - **判断②（v2 Direct Go/JNI エンジン）→ A（推奨案）採用**：v0.7 の実機安定稼働を確認後、Muse Linux VM（Go 1.26.3 + NDK r27d）で v2 パッチの `go test -v -race`・`.so` ビルド・`ConnectivityManager.getConnectionOwnerUid()` 実機検証を実施する。

## 1. 前提・不変制約の確認

- **対象環境**: Pixel 9（Android 16/17、arm64、非 root、OCN モバイル ONE 主体）。
- **厳守した不変条件**:
  - `app.bandlimiter.TunEngine` のパッケージ名・JNI シンボル完全維持（既存 `libtun2socks.so` / `libtun2socksjni.so` との完全互換、SHA-256 変更なし）。
  - 自アプリ UID、Spotify、自作アプリ（Pudding EQ / サキヨミ）は VPN `addAllowedApplication` 対象から完全除外。
  - 署名鍵 (`debug.keystore`) および `.so` バイナリは Muse 側管理（差分パッチ返却＋Muse 側ビルド/署名運用）。
  - 外部ライブラリ・Gradle 依存ゼロ（JDK 17 + Android SDK 36 の手動 `build.sh` パイプライン維持）。

---

## 2. 公式 YouTube アプリ追加仕様（v0.7）

- **対象パッケージ**: `com.google.android.youtube`（Brave・X と並ぶ 3 番目の対象アプリとして `<queries>` および `addAllowedApplication` に追加）。
- **帯域ルール（Brave と同一）**:
  - 初期値: **500 kbps**（YouTube 240p 安定収束を目標）
  - プリセット: **300 / 500 / 800 kbps**（Brave 行と独立設定、MainActivity を `ScrollView` 化して追加）
  - 非前面時・画面オフ時・検出失敗時: **対象 3 アプリ設定値の最小レート**（既定時は 500 kbps。v0.6 の「X 1000 kbps 残留バグ」を解消し `SPEC.md` 意図と一致）。
- **YouTube 公式アプリ特有の通信対策**:
  - QUIC (UDP/443)・HTTP/3・マルチレンジ先読みに対し、DNS (UDP/53) 完全バイパス・UDP 受信バッファ縮小 (`SO_RCVBUF = 24576`)・下り 400 ms 超早期ドロップ（BBR への迅速な輻輳通知）・上り小パケット (`<= 128 B`, QUIC ACK) バイパス・バースト 0.5 秒（下限 16 KB）を実装。
  - OCN モバイル ONE は IPv4 専用 APN のため IPv4-only TUN（`::/0 unreachable`）を維持しつつ、IPv6 DNS 誤取得バグを修正（`RatePolicy.selectIpv4Dns()` で非 loopback / 非 `0.0.0.0` の先頭 IPv4 のみ採用、無ければ `8.8.8.8`）。

---

## 3. v0.7（既存 `.so` 互換・即時投入版）改善サマリー

パッチ: `replies/bandlimiter/2026-12-14-antigravity-bandlimiter-v07.patch`（全 14 ファイル：変更 10・新規 4、`TunEngine.java` 未変更）

### 3.1 v0.6 コード監査で検出した 13 欠陥の全件解消
1. **UDP ASSOCIATE `upstream` ソケット＆スレッド永久リーク根治**: `UdpRelaySession` で `relay` / `upstream` / 制御ソケットを一元管理し、TCP 制御切断・60 秒無通信タイムアウト・`stop()` で確実に解放。
2. **DNS (UDP/53) スロットリング巻き込み解消**: 宛先/送信元ポート 53 を `TokenBucket` 完全バイパスし、`dnsBypassPackets` を計上。
3. **`BootReceiver` API 26+ クラッシュ＆Wi-Fi 起動時自動切替不能バグ修正**: `ACTION_BOOT_COMPLETED` 厳密検証の上、`enabled && mode != MODE_OFF` なら Wi-Fi 起動時でも `startForegroundService()` で監視サービスを起動。
4. **IPv6 DNS 誤取得＆Wi-Fi ⇔ モバイル DNS 切替未追従の修正**: `RatePolicy.selectIpv4Dns()` 導入＋`onLinkPropertiesChanged()` での IPv4 DNS 変化検知による安全な VPN 再構築。
5. **5 秒 `dumpsys` 連打の省電力化＆画面オフ完全停止**:
   - `UsageStatsManager.queryEvents()` を第 1 優先（fork/exec ゼロ、`AppOpsManager` API 36 分岐対応、コールドスタート 30 分窓＋定常 30 秒窓）。
   - 未許可時は `DUMP` 権限事前確認付き `dumpsys` フォールバック（stderr 統合ドレイン・8 秒タイムアウト・指数バックオフ上限 30 秒）。
   - `ACTION_SCREEN_OFF` / `ACTION_SCREEN_ON` + `PowerManager.isInteractive()` 連動により、画面オフ中は即ポーリング完全停止＆最小レート適用。
6. **停止順序修正・ANR 防止・TUN FD リーク修正**: 単一スレッド `vpnLifecycleExecutor` で start/stop/rebuild を直列化し、`SocksServer.stop()` → 統計最終フラッシュ → `TunEngine.nativeStop()` の順で停止。`nativeStart != 0` / 例外時は `ParcelFileDescriptor.adoptFd(fd).close()` で回収。
7. **`TokenBucket` 全面刷新（GCRA 予約型 FIFO ペーサー）**: `synchronized` + 100 ms 固定ポーリングを撤廃し、`ReentrantLock(true)` 短ロック予約＋ロック外 `LockSupport.parkNanos` 待機へ置換。`close()` 即時起床・4 KB TCP ペーシングで大チャンク飢餓を解消。
8. **ローカル SOCKS5 無認証露出の解消**: `ENABLE_SOCKS_AUTH = true`（1 行定数で切替可）で起動毎に `SecureRandom` 24 文字 hex の `user`/`pass` を生成し RFC 1929 (`0x02`) 定数時間検証を実装（資格情報はログ・Prefs・UI 非露出）。
9. **リソース上限・タイムアウト・エラー応答**: 有界 `ThreadPoolExecutor` (上限 128)、ハンドシェイク 10 秒 / TCP 180 秒（共有 `lastActivityNs` で 3 分超片方向ダウンロード維持）/ UDP 60 秒タイムアウト、`parseUdp` 境界検証、`writeUdpHeaderInPlace` バッファ再利用、接続失敗時の SOCKS5 REP 応答。
10. **ネットワーク `onLost()` 評価＆1500 ms デバウンス**: 圏外/機内モード時の不要 VPN 稼働と Wi-Fi 境界チャタリングを防止。
11. **即時レート反映・UI 同期・統計正確化・クイック設定タイル**: `ACTION_UPDATE_RATES` 即時適用、`MainActivity` の `ScrollView` / `nativeVersion()` 1 回キャッシュ / `enableSwitch` 同期 / `Prefs.todayBytes()` 日付跨ぎリセット / `POST_NOTIFICATIONS` 要求、`BandLimiterTileService`（API 34+ `PendingIntent` 対応）を実装。

### 3.2 独立コードレビュー指摘（7 件）の全件修正
- `SocksServer`: 片側エラー/アイドル超過時の双方向即クローズ（正常 EOF のみ半閉鎖維持）、UDP ワーカー起動失敗時の `writeReply` → `session.close()` 順序修正（`startGate` 導入）、RFC 1929 `authVer < 0` EOF 即時終了。
- `TokenBucket`: 大幅減速時バックログの `2.0 * newBurstBytes` クランプ。
- `LimiterVpnService`: `UsageStatsManager` 初回/復帰 30 分コールドスタート窓、例外時の `lastFgPkg = null` 整合、`dumpsys` 読取りの `AtomicReference` 化。

---

## 4. v2 Direct Go/JNI エンジン（次期根本刷新版）とトレードオフ比較

パッチ: `replies/bandlimiter/2026-12-14-antigravity-bandlimiter-v2-engine.patch`（`engine/` 配下 7 ファイル：`limiter.go`, `limiter_test.go`, `uid_callback.h`, `uid_callback.c`, `bridge.go`, `jni_shim.c`, `V2_ENGINE_DESIGN.md`）

- **概要**: `tun2socks` の `engine.Start()`（`log.Fatalf` リスク）およびループバック SOCKS5 + Java `SocksServer` を完全撤廃。`F_DUPFD_CLOEXEC` + `fdbased.Open` + `core.CreateStack` + カスタム `adapter.TransportHandler` を Go 内で直接構築し、フロー開始時 1 回のみ JNI コールバック経由で `ConnectivityManager.getConnectionOwnerUid()` を呼ぶ**真の per-UID 帯域制御**を実現（既存 `StartEngine`/`StopEngine`/`EngineVersion` 後方互換維持、`go.mod`/`go.sum` 無変更）。
- **独立レビュー指摘（5 件）の全件修正済み**: `jni_shim.c` CheckJNI 例外安全（`NewByteArray`/`SetByteArrayRegion` 各段検査）＋`AttachCurrentThreadAsDaemon`＋`g_jni_mu` 下のコールバック登録直列化、`bridge.go` `pumpTCP` 3 分超片方向ダウンロード維持＋5 秒半閉鎖ドレイン＋非 EOF 即解放、`StopDirectEngine` の `mu` 保持＆停止順（`hdl.stop()` → `stk.Close()` → `dev.Close()` → 2 秒上限 `Wait`）、`V2_ENGINE_DESIGN.md` の `CGO_ENABLED=0 go test -v ./...` 修正。

### v0.7 vs v2 Engine トレードオフ比較

| 観点 | v0.7（既存 `.so` 互換 Java 改善） | v2 Direct Engine（Go/JNI 刷新） |
|---|---|---|
| 導入コスト | **低（即時適用可）**：Java パッチ＋既存 `.so` で `build.sh` のみ | **中〜高**：Muse Linux VM で Go 1.26.3 + NDK r27d 再ビルド必須 |
| アプリ別レート識別 | 前面アプリ切替（UsageStats / dumpsys＋画面オフ最小レート） | **真の per-UID 同時独立制御**（裏 YouTube 500kbps ＋ 表 X 1000kbps を同時達成） |
| 権限・ポーリング | UsageStats または DUMP 権限（画面オン時のみ低頻度ポーリング） | **ポーリングゼロ・DUMP / UsageStats 権限不要** |
| データプレーン負荷 | `tun0` → Go → loopback SOCKS5 → Java → 上流（片道 4 境界横断） | `tun0` → Go → 上流直接 dial（片道 2 境界横断、SOCKS5/JVM 負荷ゼロ） |
| `log.Fatalf` / 停止安全性 | 停止順修正＋単一スレッド化で ANR 緩和（`engine.Start` 自体は維持） | `engine.Start` 廃止で **`Fatalf` ゼロ**・2 秒上限の安全な停止 |
| 実機検証リスク | 低〜中（RFC 1929 認証のみ既存 `.so` 実機疎通要確認、1 行フラグで切替可） | 中（Pixel 9 での `getConnectionOwnerUid` TCP/UDP 応答率と Go/NDK ビルド検証要） |

---

## 5. 実測検証結果と未検証事項

### 確認済み（ローカル Windows 実測・すべて exit 0）
- **純粋 LF 原本 (`f995e88`) へのクリーン `git apply --check` / `git apply`**:
  - `2026-12-14-antigravity-bandlimiter-v07.patch`（14 ファイル）: **PASS**
  - `2026-12-14-antigravity-bandlimiter-v2-engine.patch`（7 ファイル）: **PASS**
- **パッチ適用後のクリーン原本でのビルド＆JVM テスト実測**:
  - `javac -Xlint:all -Werror -encoding UTF-8 -source 17 -target 17 -cp android-36/android.jar`（main 10 ファイル → 20 `.class` + test 1 ファイル）: **exit 0（警告 0・エラー 0）**
  - `java app.muse.bandlimiter.BandLimiterUnitTest`: **262/262 PASS**（`failed=0`、連続実行でフレークなし）
    - `RatePolicy` / `ForegroundParser` / `TokenBucket` (FakeClock + 実時間 + `close()` `<100ms` + 並行公平性) / `SocksServer` (RFC 1929 認証・TCP 96 KB バイトレート統計・UDP 5 セッション切断後リーク 0・上り `<=128 B` ACK バイパス・下り 4 ストリーム早期ドロップ・DNS バイパス・`parseUdp`/`writeUdpHeaderInPlace` 境界・`stop()` `<500ms`) を実測確認。
  - `aapt2 compile` + `aapt2 link` (`minSdk=29`, `targetSdk=35`, `versionCode=7`, `versionName=0.7`): **exit 0**
  - `d8 --min-api 29`（20 `.class`）: **exit 0**
  - `TunEngine.java` 原本バイト一致、`exchange_tool.scan_secrets()` 検出 0 件、全提出物 UTF-8 BOM なし・LF。

### 未検証事項（Muse 側・Pixel 9 実機で要検証）
1. **Pixel 9 実機での v0.7 動作**:
   - 既存 `libtun2socks.so`（`tun2socks v2.7.0`）との RFC 1929 Username/Password 認証付き TCP/UDP 疎通（万一非互換時は `LimiterVpnService.ENABLE_SOCKS_AUTH = false` の 1 行変更で即時フォールバック可能）。
   - 公式 YouTube アプリ (`com.google.android.youtube`) の 500 kbps 制限下での 240p 収束・再バッファ頻度・バースト 0.5 s / UDP 早期ドロップ 400 ms の実用感。
   - `UsageStatsManager` 権限許可時の動作・画面オフ時 CPU 時間・24 時間電池計測・クイック設定タイル・Wi-Fi ⇔ モバイル DNS 切替追従。
2. **v2 Direct Go/JNI エンジンのビルド＆実機検証**:
   - ローカル Windows PC に Go / Android NDK 未導入のため、`go test -v -race ./...`、`go build -buildmode=c-shared`、NDK `aarch64-linux-android26-clang` ビルド、および Pixel 9 実機での `ConnectivityManager.getConnectionOwnerUid()` TCP/UDP 応答率は未検証（手順は `engine/V2_ENGINE_DESIGN.md §4-5` 記載）。

---

## 6. Muse 側での適用・ビルド・実機テスト手順

### 6.1 v0.7（推奨・即時投入）
```bash
# 1. パッチ SHA-256 照合後、BandLimiter ソースルートで適用
git apply --check /path/to/2026-12-14-antigravity-bandlimiter-v07.patch
git apply /path/to/2026-12-14-antigravity-bandlimiter-v07.patch

# 2. 任意: Muse VM でも JVM 単体テスト再確認
mkdir -p /tmp/bl-test-main /tmp/bl-test
javac -Xlint:all -Werror -encoding UTF-8 -source 17 -target 17 \
  -cp "$ANDROID_HOME/platforms/android-36/android.jar" \
  -d /tmp/bl-test-main $(find app/src/main/java -name '*.java')
javac -Xlint:all -Werror -encoding UTF-8 -source 17 -target 17 \
  -cp "$ANDROID_HOME/platforms/android-36/android.jar:/tmp/bl-test-main" \
  -d /tmp/bl-test app/src/test/java/app/muse/bandlimiter/BandLimiterUnitTest.java
java -cp /tmp/bl-test-main:/tmp/bl-test app.muse.bandlimiter.BandLimiterUnitTest

# 3. 既存の debug.keystore と既存 libtun2socks*.so でビルド・署名
./build.sh
# 4. Pixel 9 上書き導入（ユーザー承認後）
adb install -r BandLimiter.apk
```
- 実機確認チェックリスト:
  1. モバイル回線（または制限 ON 固定）で Brave / 公式 YouTube / X が疎通し、ローカル SOCKS5 RFC 1929 認証が正常通過すること。
  2. 公式 YouTube アプリで 500 kbps 設定時に 240p へ安定収束し、DNS 解決遅延や再生不能が起きないこと。
  3. 画面オフ時に最小レートへ切り替わり、`dumpsys`/ポーリングが停止すること（可能なら使用状況アクセス許可で UsageStats モードを確認）。
  4. クイック設定タイルの追加・切替、Wi-Fi ⇔ モバイル自動切替、Spotify / Pudding EQ が非経由のまま動作すること。

### 6.2 v2 Direct Engine（任意・ユーザー判断後に実施）
- ベースソースに `2026-12-14-antigravity-bandlimiter-v2-engine.patch` を適用し、同梱の `engine/V2_ENGINE_DESIGN.md §4-5` に従って Go 1.26.3 (`go test -v -race ./...`) および NDK r27d で `.so` をビルド・検証する（既存 `StartEngine`/`StopEngine` と後方互換のため段階移行・即時ロールバックが可能）。

---

## 7. Web 出典一覧

- Android `ConnectivityManager.getConnectionOwnerUid`: https://developer.android.com/reference/android/net/ConnectivityManager#getConnectionOwnerUid(int,%20java.net.InetSocketAddress,%20java.net.InetSocketAddress)
- Android `VpnService.Builder`: https://developer.android.com/reference/android/net/VpnService.Builder
- Android `UsageStatsManager`: https://developer.android.com/reference/android/app/usage/UsageStatsManager
- Android `TileService`: https://developer.android.com/reference/android/service/quicksettings/TileService
- Android JNI Tips: https://developer.android.com/training/articles/perf-jni
- `xjasonlyu/tun2socks` (`v2/core`, `v2/core/adapter`, Wiki, `engine.Stop` issues): https://pkg.go.dev/github.com/xjasonlyu/tun2socks/v2/core , https://pkg.go.dev/github.com/xjasonlyu/tun2socks/v2/core/adapter , https://github.com/xjasonlyu/tun2socks/wiki , https://github.com/xjasonlyu/tun2socks/issues/236
- Go `go/build` (`//go:build ignore`): https://pkg.go.dev/go/build
- QUIC Loss Detection & Pacing (RFC 9002): https://datatracker.ietf.org/doc/html/rfc9002
- Happy Eyeballs v2 (RFC 8305): https://datatracker.ietf.org/doc/html/rfc8305
- BBR Congestion Control (IETF Draft): https://datatracker.ietf.org/doc/draft-ietf-ccwg-bbr/
