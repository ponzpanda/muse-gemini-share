# 帯域調節アプリ 仕様書 v0.7.2（2026-12-21）

パッケージ: `app.muse.bandlimiter` / アプリ名: BandLimiter
対象端末: Pixel 9（Android 16/17, arm64, 非root）
目的: OCN モバイル ONE（6GB/月、2027-01-01から。それ以前は10GB）の月末速度制限を回避するため、ギガ消費の主因アプリの
モバイル通信速度を絞り、適応的ビットレート（ABR）で低画質に落とさせる。

## 1. 要件（ユーザー確定事項）
- **R1. 制限対象は指定アプリのみ**: Brave（`com.brave.browser`）、公式 YouTube（`com.google.android.youtube`）、X（`com.twitter.android`）の 3 アプリ。`AndroidManifest.xml` の `<queries>` に明示し、インストール済み対象のみ `VpnService.Builder.addAllowedApplication()` で取り込む。
- **R2. 動画アプリ（Brave / 公式 YouTube）**: 144p〜240p が途切れず再生できる速度にする。Brave・YouTube それぞれ独立設定とし、上限の初期値は各 500kbps、プリセットは `300 / 500 / 800kbps`。
- **R3. X**: 画像と動画は視聴できるが無駄に高画質にしない。上限の初期値は 1000kbps、プリセットは `600 / 1000 / 1500kbps`。
- **R4. 自動切替**: 従量回線（モバイル）でのみ制限し、非従量（Wi-Fi）では無制限にする。判定は `NetworkCapabilities.NET_CAPABILITY_NOT_METERED` を使う（SSID リスト非依存）。`onLost()`・境界チャタリング対策として 1500ms デバウンス後に再評価し、圏外/機内モード時は VPN を停止する。
- **R5. モードは3つ**: (a) 自動（既定） (b) 制限ON固定 (c) 制限解除（常時無制限＝VPN停止）。アプリ内 UI と **クイック設定タイル（`BandLimiterTileService`）** の双方から切替可能。
- **R6. 省電力設計**: 制限が効いていないとき（Wi-Fi / 解除モード / オフライン）は VPN を確立しない（転送コストゼロ）。前面検出は画面オフ時に完全停止し、画面オン時も `UsageStatsManager` を第 1 優先として `fork/exec` を排除する。
- **R7. Google による VPN は使わない**: 端末側で無効化済み。本アプリが唯一の VPN。
- **R8. Spotify は対象に含めない**: MUSIC カウントフリー対象。対象外アプリのトラフィックは `tun` を通さない（`addAllowedApplication` 方式）。
- **R9. 自作アプリ（Pudding EQ / サキヨミ）は対象に含めない**。
- **R10. 可逆性**: 通知アクション・アプリ UI・クイック設定タイルから即時停止でき、停止すれば通常通信に完全に戻る。

## 2. 方式（v0.7 現行エンジン互換アーキテクチャ）
### 2.1 データプレーン（既存 `libtun2socks.so` 完全互換）
- `VpnService` + `addAllowedApplication(対象アプリ)` で対象 3 アプリの IPv4 通信のみを `tun0`（`172.19.0.1/30`, `0.0.0.0/0`, MTU 1500）へ取り込む。
- `app.bandlimiter.TunEngine`（Go `tun2socks v2.7.0`, `c-shared` + JNI）→ ループバック SOCKS5（`127.0.0.1:<ephemeral>`, セッション毎ランダム 24 文字 hex の RFC 1929 認証、`ENABLE_SOCKS_AUTH` 定数で 1 行切替可能）→ Java `SocksServer` → 上流直通。
- **GCRA / 予約型 FIFO ペーサー（`TokenBucket`）**: 従来の `synchronized` + 100ms 固定ポーリングを撤廃し、短ロックで送信可能時刻を予約→ロック外で `LockSupport.parkNanos` 待機。バースト容量は `max(rateBps * 0.5, 16384B)`、TCP は 4KB チャンクでペーシングし、大チャンク飢餓と thundering herd を根治。
- **DNS（UDP/53）完全バイパス**: 宛先または送信元ポート 53 の UDP パケットはトークンバケットを通さず即時中継し、動画再生でバケット枯渇中でも名前解決が詰まらないようにする。
- **QUIC / UDP 最適化（公式 YouTube 対応）**:
  - `UdpRelaySession` により `relay` と `upstream` 両ソケットを一元管理し、TCP 制御切断・60 秒無通信タイムアウト・`stop()` の全経路で確実にクローズ（v0.6 の `upstream` 永久リークを根治）。
  - `upstream.setReceiveBufferSize(24576)` でカーネル滞留遅延（bufferbloat）を抑制。
  - 下り非 DNS パケットは `tryAcquireWithMaxWait(len, 400ms)` で 400ms 超の過負荷滞留時に早期ドロップ（QUIC PTO 連鎖・再送ループ防止）。
  - 上り非 DNS の極小パケット（`<= 128B`, QUIC ACK 等）は上りバケットをバイパス（統計には計上）し、ACK 遅延による BBR 誤推定を防ぐ。
  - スレッド内 UDP バッファ再利用・有界スレッドプール・`SO_TIMEOUT`（ハンドシェイク 10s / TCP 180s / UDP 60s）でリソース枯渇を防止。
- **VPN ライフサイクルと停止安全性**:
  - VPN の開始・停止・再構築は単一スレッド `vpnLifecycleExecutor` で直列化し、メインスレッド ANR を防止。
  - 停止時は必ず **`SocksServer.stop()` を `TunEngine.nativeStop()` より先に実行**し、待機中スレッドとループバックソケットを即時閉じることで gVisor `stack.Wait()` のハングを防ぐ。
  - `TunEngine.nativeStart()` が非 0 を返した場合は `detachFd()` 済み FD を `ParcelFileDescriptor.adoptFd(fd).close()` で確実に閉じる。
- **DNS 選定とネットワーク切替追従**:
  - `RatePolicy.selectIpv4Dns()` でアクティブ回線の IPv4 DNS のみを選択（IPv6 DNS 誤選択を防止、未取得時は `8.8.8.8`）。
  - `onLinkPropertiesChanged()` で IPv4 DNS の変化を検知し、`MODE_ALWAYS` 稼働中の Wi-Fi ⇔ モバイル切替等でも VPN を安全に再構築する。

### 2.2 前面検出・非前面最小レート・画面オフ連動
- **優先度 1: `UsageStatsManager.queryEvents()`**（`PACKAGE_USAGE_STATS` / 「使用状況へのアクセス」）：adb 不要・`fork/exec` ゼロ。初回（コールドスタート/画面オン復帰直後）は 30 分窓、定常時は直近 30 秒の `ACTIVITY_RESUMED` イベントを `ForegroundParser.resolveLatestResumed()` で解析（3 秒間隔）。
- **優先度 2: `dumpsys activity activities`**（未許可時フォールバック）：`DUMP` 権限を事前チェックした上で `ProcessBuilder.redirectErrorStream(true)` + 8 秒タイムアウトで実行し、`ForegroundParser.parseDumpsysLine()`（マルチユーザ `u\d+` 対応）で解析（5 秒間隔）。
- **優先度 3: フォールバック**: 両権限とも未付与時は `fork/exec` を行わず最小レートを適用（失敗時は指数バックオフ上限 30 秒）。
- **非前面・画面オフ時のルール（`RatePolicy.resolveKbps`）**:
  - 対象 3 アプリ以外のアプリが前面のときは **最小レート（`min(brave, youtube, x)`）** を適用する。
  - `ACTION_SCREEN_OFF` / `PowerManager.isInteractive() == false` のときは **ポーリングを即時完全停止し、最小レートを適用**する（X 閲覧直後に画面オフして YouTube / Brave をバックグラウンド再生しても X の 1000kbps が残留しない）。さらに `KeyguardManager.isKeyguardLocked() == true`（ロック画面点灯中）の間は前面ポーリングを開始せず最小レートを維持し、`ACTION_USER_PRESENT`（ロック解除）で即時再開する（ロック画面無効端末では `ACTION_SCREEN_ON` で即再開）。
- **UI / 操作性 / `MODE_OFF` サービス起動方針**:
  - `MainActivity` は `ScrollView` ラップ、レート変更時は `ACTION_UPDATE_RATES` により VPN 再起動・再認証なしで即時レート反映。
  - 通知には適用中レート・対象アプリ名・停止アクションを表示（文言変化時のみ更新）。
  - `BandLimiterTileService` は `停止 → 自動 → ON固定 → 解除 → 停止` を循環切替し、VPN 未許可時のみ API 34+ 準拠の `startActivityAndCollapse(PendingIntent)` で `MainActivity` を開く。
  - **`MODE_OFF`（制限解除モード）時は監視サービス（`LimiterVpnService`）自体を起動しない方針に統一**（`RatePolicy.shouldRunService(enabled, mode)`）。`BootReceiver`・`MainActivity`（`onResume()` / モード切替 / 有効スイッチ / レート変更）・`BandLimiterTileService`・`LimiterVpnService` の全経路で一致させ、`MODE_OFF` へ切替えた場合は稼働中の監視サービスを停止する。`enabled && mode != MODE_OFF` の場合は Wi-Fi 起動時でも `startForegroundService()` で監視サービスを起動し、起動後の Wi-Fi → モバイル自動切替を維持する。

## 3. 受け入れ基準
- **A1.** Pixel 9 実機・モバイル回線＋制限 ON で、Brave の YouTube および公式 YouTube アプリが 240p 以下に収束し、途切れず再生できる。
- **A2.** 実測スループット（制限対象アプリ）が設定上限の ±20% に収まる。
- **A3.** Wi-Fi 接続で自動的に VPN が停止して無制限へ戻り、モバイル復帰で再制限される（再起動直後の Wi-Fi 起動からの遷移含む）。
- **A4.** 制限解除モードおよび停止操作（UI / 通知 / QS タイル）で VPN が完全停止し、通常通信に戻る。
- **A5.** 対象外アプリ（Spotify / Pudding EQ / サキヨミ / LINE / Chrome 等）の通信が影響を受けない。
- **A6.** 画面オフ中は前面検出ポーリングが完全停止し最小レートへ落ちる。24 時間常駐しても電池消費が上位に来ない（目安: CPU 時間 10 分未満/日）。
- **A7.** `MODE_ALWAYS` 稼働中に Wi-Fi ⇔ モバイル切替しても DNS 追従により名前解決不能にならない。
- **A8.** VPN 停止・アプリ終了で端末の通信が壊れない（可逆性確認）。

## 3.5 設計メモ（不変条件・制約）
- JNI ブリッジ `app.bandlimiter.TunEngine` のパッケージは、既存 `libtun2socksjni.so` の JNI シンボル名と一致させるため意図的に `app.muse.bandlimiter` と分離している。リネームは `.so` 再ビルドとセットでのみ可能。
- 自アプリの UID は `addAllowedApplication` に決して入れない（不変条件）。これにより `SocksServer` の上流ソケットは VPN の外を直接通信し `protect()` 不要という前提を維持する。
- VPN は IPv4 のみ維持する（対象アプリの IPv6 は `::/0 unreachable` で遮断側に倒れる）。主用途の OCN モバイル ONE が IPv4 専用であるため、常時 IPv6 化すると Happy Eyeballs 試行で初動遅延・ハングを招く逆効果がある。
- 前面検出方式の既知の限界: YouTube の PiP（ピクチャインピクチャ）や分割画面で X と同時表示した場合、前面アプリ 1 系統のレートが共有される。真の解決は次期 v2 Engine の per-UID 制御で対応する。

## 4. 次期ロードマップ（v2 Engine — 2026-12-24 試験ビルド実装済み・既定は v0.7.2 維持）
既存 `libtun2socks.so` 互換の v0.7.2 経路を**既定（フォールバック）として維持**しつつ、設定画面の「転送エンジン（試験切替）」から切り替え可能な **v2 Direct Engine**（`engine-v2/` に分離実装、詳細は `engine-v2/ENGINE_V2.md`）を試験ビルドした（既定は `ENGINE_V1_SOCKS = 0` のまま）。

### 4.1 v2 Direct Engine のデータプレーンと制御
- **`engine.Start()` 撤廃**: `fdbased.Open` + `core.CreateStack` + カスタム `adapter.TransportHandler`（`engine-v2/bridge/bridge.go`）で直接上流へ dial し、`engine.Start()` の `log.Fatalf` 残余リスクおよび停止時 `stack.Wait()` ハングリスク（2 秒上限＋`context.Cancel`＋全ソケット一括クローズ）を排除。
- **SOCKS5 / Java `SocksServer` 完全撤廃**: v2 稼働時はループバック SOCKS5 待受ポートおよび `SocksServer` を一切起動しない。`StartDirectEngine` は `F_DUPFD_CLOEXEC` で TUN FD を複製し、Java 側は `pfd.getFd()` を渡すことで `fdsan` 安全性を確保。
- **真の per-UID 帯域制御（前面ポーリング撤廃）**: フロー開始時に 1 回だけ JNI 経由で `ConnectivityManager.getConnectionOwnerUid()`（API 29+、追加権限不要）を呼び出し、Brave（既定 500kbps）・YouTube（既定 500kbps）・X（既定 1000kbps）を独立した GCRA `TokenPacer` で制限する（PiP・分割画面・裏再生の完全独立制御）。v2 稼働時は `fg-watcher`（`UsageStats` / `dumpsys` ポーリング）を起動しない。UID 取得失敗（`INVALID_UID = -1`）または未登録 UID は安全に最小ターゲットレート（`defaultPair`）へフォールバックする。
- **不変条件・DNS 追従の維持**: §3.5（自 UID を `addAllowedApplication` に入れない・IPv4 のみ）と §3.7（`NET_CAPABILITY_NOT_VPN` 下位回線追跡・`RatePolicy.underlyingScore`・`selectIpv4Dns`・`onLinkPropertiesChanged` による DNS 変更追従再構築）をそのまま維持。DNS（ポート 53）はトークンバケットおよび UID 解決をバイパスして下位回線の DNS へ直接解決する。
- **安全な段階移行・自動フォールバック**: `engine-v2/` が生成する `.so` は v0.7.2 の `StartEngine`/`StopEngine`/`EngineVersion` ABI を完全維持した上で v2 API（`V2ApiVersion` 等）を追加。万一旧 `.so` のまま v2 が選択された場合でも `TunEngine.isDirectSupported()` が未対応を検知し v0.7.2 経路へ自動フォールバックする。
- **未検証事項**: サーバー側での Go `-race` 単体/統合テスト・Java 単体テスト・Android/arm64 `.so` クロスビルド・ホスト JVM JNI スモークまで確認済み。Pixel 9 実機での APK 署名・インストール・`getConnectionOwnerUid` 応答率・PiP 同時独立レート・24 時間電池計測は未実施（Muse 側で検算・実機検証予定）。

## 5. ビルド・運用
- 手動ビルドパイプライン（JDK 17 + Android SDK 36, `build-tools 36.0.0`, `platforms/android-36`, `minSdk 29`, `targetSdk 35`, Gradle 不使用）。
- `build.sh` は `ENGINE_BUILD` 環境変数 → `engine-v2/build/` → `engine/build/` → `engine-spike/build/` の順で `libtun2socks.so` / `libtun2socksjni.so` を自動探索する。
- 署名は Muse 側保管の専用 `debug.keystore` で行う（共有リポジトリに鍵・`.so`・完成 APK は置かない）。

### 3.6 既知の制約（2026-12-16 Gemini独立レビュー BLR-05/07 を受けて明記）
- **fail-open窓**: Wi-Fi→モバイル切替時の1500msデバウンス中、DNS変更によるVPN再構築中、VPN確立失敗時は、対象アプリの通信が非制限で通常回線へ直通する。VPNが立っていない間は制限できないという構造上の制約。
- **UDPリレーの無認証露出**: SOCKS5 UDP ASSOCIATEのリレーソケットは127.0.0.1のエフェメラルポートで待ち受け、送信元がループバックであることのみ確認する（RFC 1929認証はTCP制御チャネルのみ保護）。同一端末内の他アプリからは到達し得る。
- **DNSバイパスはUDP/53のみ**: AndroidプライベートDNS（DoT、TCP/853）やDoH（443）はバイパス対象外で、トークンバケット制限の影響を受ける。
- **IPv6遮断の実測**: 2026-12-14のdumpsys connectivityでVPNルートに `::/0 unreachable` を確認済み（Wi-Fi下・制限ON固定）。povo2.0（IPv6対応回線）での実測は未実施。


### 3.7 v0.7.1 修正（2026-12-21 実機で発見）
- **Wi-Fi復帰で制限が解除されないバグ**: v0.7は `registerDefaultNetworkCallback` で回線変化を見ていたが、VPN確立後はデフォルトネットワークが自VPNになり、Wi-Fi復帰イベントがVPNとして弾かれて再評価されなかった（Wi-Fi上でも500kbps制限が継続。ユーザーがOFFにしていた可能性）。あわせて `getActiveNetwork()` もVPN自身を返すため従量判定に使えない。
- 修正: `NET_CAPABILITY_NOT_VPN` の `registerNetworkCallback` で下位回線（Wi-Fi／モバイル）を直接追跡し、検証済み優先・次に非従量優先（`RatePolicy.underlyingScore`）で採用回線を決めて従量判定・DNS解決を行う。
- BLR-06（ロック画面誤復帰）／BLR-12（MODE_OFF起動不一致）は未修正のまま次回に残る。

### 3.8 v0.7.2 修正（2026-12-21、Geminiレビュー BLR-06 / BLR-12 反映）
- **BLR-06（ロック画面点灯での誤復帰防止）**: 画面オフ後に通知確認等でロック画面が点灯（`ACTION_SCREEN_ON` 発火・`KeyguardManager.isKeyguardLocked() == true`）した際、初回30分窓の `UsageStats` 走査が走って画面オフ前の X（1000kbps）へ誤復帰する問題に対処。`RatePolicy.canPollForeground(screenInteractive, keyguardLocked)` を導入し、`isKeyguardLocked()` が `true` の間は前面ポーリングを開始せず最小レート（`ロック画面・最小レート`）を維持、`ACTION_USER_PRESENT`（ロック解除）で再開するよう変更した（画面オフ中のポーリング停止は維持、ロック画面なし端末は `ACTION_SCREEN_ON` で即再開）。
- **BLR-12（`MODE_OFF` 時のサービス起動方針統一）**: `BootReceiver` と `MainActivity.onResume()` 等で `MODE_OFF` 時の挙動が不一致だった問題に対処。`RatePolicy.shouldRunService(enabled, mode)`（`enabled && mode != MODE_OFF`）に統一し、`MODE_OFF` 時は監視サービス（`LimiterVpnService`）自体を起動せず、稼働中であれば停止する仕様とした（`BootReceiver` / `MainActivity` / `BandLimiterTileService` / `LimiterVpnService` すべて統一）。
- **v0.7.1 経路の非変更**: `NET_CAPABILITY_NOT_VPN` 下位回線追跡・`RatePolicy.underlyingScore`・IPv4 DNS 解決経路は一切変更していない。
- **バージョン**: `versionName 0.7.2` / `versionCode 9` へ更新。
