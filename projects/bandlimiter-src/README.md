# BandLimiter v0.7 ― 共有パッケージ

対象: Pixel 9 向け自作 Android アプリ「BandLimiter」v0.7（既存 `libtun2socks.so` 完全互換）

## 何をするアプリか
非 root の `VpnService` で指定アプリ（**Brave / 公式 YouTube / X** のみ）の通信速度を制限し、
モバイル回線（OCN モバイル ONE 等）でのギガ消費と動画画質を抑える。
Spotify・Pudding EQ・サキヨミ等の対象外アプリは `addAllowedApplication` の外に置き、一切影響を与えない。

- 既定上限: **Brave 500kbps**（300/500/800）・**YouTube 500kbps**（300/500/800）・**X 1000kbps**（600/1000/1500）
- モード: **自動**（従量回線のみ制限、Wi-Fi や圏外では VPN を停止）／**制限ON固定**／**制限解除**
- 操作: アプリ UI・通知アクション（停止）・**クイック設定タイル**

## v0.7 の主な改善点（v0.6 からの変更）
1. **公式 YouTube アプリ（`com.google.android.youtube`）対応**: `<queries>`・VPN 対象・独立レート設定（300/500/800kbps, 初期 500）・`ScrollView` UI 追加。
2. **省電力前面検出＋画面オフ連動**:
   - `UsageStatsManager`（「使用状況へのアクセス」、adb 不要・`fork/exec` ゼロ）を第 1 優先、未許可時は既存 `dumpsys` へ自動フォールバック（権限事前チェック・タイムアウト・指数バックオフ付）。
   - 画面オフ時は前面ポーリングを即時完全停止し最小レートを適用（X 閲覧直後の裏再生で 1000kbps が残留する問題を解消）。非対象アプリ前面時も最小レートへフォールバック。
3. **データプレーン根本改善（既存 `.so` 完全互換）**:
   - **UDP `upstream` 永久リーク根治**: `UdpRelaySession` による一元管理＋ 60 秒無通信タイムアウト。
   - **DNS（UDP/53）完全バイパス**: 動画再生でバケット枯渇中でも名前解決を遅延させない。
   - **QUIC / UDP 最適化**: `SO_RCVBUF` 縮小（24KB）・400ms 超過時の下り早期ドロップ・`<= 128B` 上り ACK バイパス・UDP バッファ再利用・有界スレッドプール・`SO_TIMEOUT`。
   - **GCRA 予約型 FIFO `TokenBucket`**: 0.5 秒バースト（下限 16KB）・TCP 4KB ペーシングで飢餓と thundering herd を根治。
   - **ローカル SOCKS5 RFC 1929 認証**: VPN 起動ごとにランダム資格情報を発行しローカル無認証露出を緩和（`ENABLE_SOCKS_AUTH` 定数で 1 行切替可能）。※既存 `libtun2socks.so` 実機での認証付き疎通は Muse 側実機テスト要。
4. **安定性・UX 修正**:
   - `BootReceiver`: `ACTION_BOOT_COMPLETED` 厳密検証＋`startForegroundService()` 修正＋Wi-Fi 起動時も監視サービスを起動して自動切替を維持。
   - `LimiterVpnService`: `SocksServer.stop()` → `TunEngine.nativeStop()` の安全停止順序＋単一スレッド直列化（ANR 防止）、`nativeStart != 0` 時の TUN FD リーク修正、IPv4 DNS 限定＋`onLinkPropertiesChanged` による DNS 切替追従、`onLost` 1500ms デバウンス、`ACTION_UPDATE_RATES` による即時レート反映、停止時統計フラッシュ。
   - `MainActivity`: `TunEngine.nativeVersion()` 1 回キャッシュ、`enableSwitch`/モード同期、`KEY_TODAY_DATE` 日付跨ぎ 0 表示、`POST_NOTIFICATIONS` (API 33+) 対応、`pendingStart` 状態保持、使用状況アクセス設定ボタン追加。
   - `BandLimiterTileService`: クイック設定タイル追加（API 34+ `startActivityAndCollapse(PendingIntent)` 対応）。

## 構成
- `SPEC.md` ― v0.7 仕様書（不変条件・設計判断・次期 v2 Engine ロードマップ含む）
- `app/src/main/AndroidManifest.xml` ― 権限・`<queries>`・サービス・QS タイル定義
- `app/src/main/java/app/muse/bandlimiter/`
  - `RatePolicy.java` ― 対象アプリ・レート解決・IPv4 DNS 選定・ポーリング間隔（純粋 Java）
  - `ForegroundParser.java` ― `UsageStats` / `dumpsys` 前面アプリ解析（純粋 Java）
  - `TokenBucket.java` ― GCRA 予約型 FIFO ペーサー（純粋 Java）
  - `SocksServer.java` ― ローカル SOCKS5 プロキシ（RFC 1929・DNS バイパス・QUIC 最適化・UDP リーク対策）
  - `Prefs.java` ― 設定・統計アクセス
  - `LimiterVpnService.java` ― VpnService 本体（前面検出・画面オフ連動・DNS 追従・安全停止）
  - `MainActivity.java` ― 設定・状態表示 UI
  - `BandLimiterTileService.java` ― クイック設定タイル
  - `BootReceiver.java` ― 端末再起動時の自動監視復帰
- `app/src/main/java/app/bandlimiter/TunEngine.java` ― JNI ブリッジ（既存 `.so` 互換のためパッケージ固定・変更禁止）
- `build.sh` ― 手動ビルドスクリプト（JDK 17 + Android SDK 36, `versionCode 7` / `versionName 0.7`, `engine/build/` および `engine-spike/build/` 自動探索）
- `engine/` ― 現行転送エンジン（tun2socks v2.7.0）の再現手順・ソース
- `review/` ― v0.6 独立レビューの記録

## 含めていないもの（重要）
- **署名鍵 `debug.keystore` は共有しない。** ビルド・署名は Muse 側で行う。
- **ネイティブ `.so`（`libtun2socks.so`, `libtun2socksjni.so`）と完成 APK は含めていない。** 既存の v0.6 用 `.so` をそのまま利用可能。

## 次期ロードマップ（v2 Engine）
ループバック SOCKS5 を全廃し、Go `tun2socks` (`core.CreateStack` + カスタム `TransportHandler`) と JNI 経由 `ConnectivityManager.getConnectionOwnerUid()` による **真の per-UID 帯域制御** へ刷新する設計を別途進めている（Muse Linux VM での `.so` 再ビルドが必要）。
