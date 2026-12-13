# BandLimiter v0.5 独立審査レポート

## 総評
実機検証データ（measurements.md）により、モバイル回線・制限ON固定モードでの主要機能（YouTube 240p安定再生、対象アプリのみVPN通過、非対象アプリ影響なし）は動作確認済み。v0.1のクラッシュはv0.2で修正済み。自動モードのモバイル⇔Wi-Fi切替と24時間電池消費は未検証（既知項目）。コード面ではJNIパッケージ不整合、フォアグラウンド検出の失敗黙殺、例外握りつぶし等の改善余地あり。

## サマリー
| 重大度 | 件数 | 主なID |
|--------|------|--------|
| 致命的 | 0 | — |
| 重大 | 1 | BL-002 |
| 軽微 | 6 | BL-003, BL-005, BL-007, BL-015, BL-018, BL-019 |
| 意見 | 9 | BL-001, BL-004, BL-006, BL-008, BL-009, BL-014, BL-016, BL-017, BL-020 |
| 未検証の疑い | 3 | BL-010, BL-011, BL-012 |
| 仕様への意見 | 0 | — |
| 審査不能 | 0 | — |

---

### BL-001【意見】ソースマニフェストに package 属性が無い
- **対象**: `artifacts/app/src/main/AndroidManifest.xml` (1行目)
- **仕様の根拠**: Android マニフェスト仕様；`build.sh:17` で `sed` により `package="app.muse.bandlimiter"` を付与してビルド
- **再現手順・実測値**: ソース XML に `package` が無い。`aapt2 link` 時に `--manifest` で渡すためビルドは通るが、ソース単体では不完全
- **期待と実際の差**: 期待：ソースに `package="app.muse.bandlimiter"` がある。実際：無い（ビルド時付与）
- **制作者回答**: 
- **決着ステータス**: 

### BL-002【重大】TunEngine のパッケージがアプリ本体と異なる（JNI リンク不整合リスク）
- **対象**: `artifacts/app/src/main/java/app/bandlimiter/TunEngine.java` (package 行) 対 `app/muse/bandlimiter/*.java`
- **仕様の根拠**: JNI 命名規則 `Java_app_bandlimiter_TunEngine_*` は完全修飾クラス名と一致必須；SPEC「ネイティブ転送エンジンは外部ライブラリとして同梱。審査対象は Java 側コードとその使い方」
- **再現手順・実測値**: TunEngine は `app.bandlimiter`、他は `app.muse.bandlimiter`。実測では `nativeVersion()` が `"tun2socks v2.7.0"` を返し動作しているが、ネイティブ再ビルド時にパッケージ不一致で `UnsatisfiedLinkError` となるリスク
- **期待と実際の差**: 期待：Java 側パッケージとネイティブ側 `JNI_OnLoad` 登録名が一致することが文書化/保証されている。実際：パッケージ分離されており、エンジン再ビルド時の整合性手順が不明
- **制作者回答**: 
- **決着ステータス**: 

### BL-003【軽微】フォアグラウンド検出失敗を「対象アプリ非前面」と同一視し、失敗原因を判別しない
- **対象**: `LimiterVpnService.detectForeground()` (L198-226) と `fgWatcher` (L235-252)
- **仕様の根拠**: SPEC §2「前面検出が使えない環境では単一レート（500kbps）にフォールバックする」
- **再現手順・実測値**: `detectForeground()` は timeout/parse失敗/一致なしの全てで `null` を返す。`fgWatcher` は `fg != null && (Brave||X)` のときのみ `lastFgPkg` 更新。DUMP 権限未付与時等は毎回 `null` → `lastFgPkg` 更新なし → 初期値 Brave(500kbps) 維持。仕様の「フォールバック」と結果一致するが、権限不足等の異常を検知・ログ出力しない
- **期待と実際の差**: 期待：検出不能（SecurityException/空出力/timeout）を明示し、フォールバックをログ記録。実際：全失敗を無音で握りつぶし、前回レート維持
- **制作者回答**: 
- **決着ステータス**: 

### BL-004【意見】レートプリセット変更時に不要な VPN 再認証フローを踏む
- **対象**: `MainActivity.rateRow()` 内 `OnCheckedChangeListener` → `startLimiter()` (L138-141)
- **仕様の根拠**: SPEC R5「切替はアプリ内トグル＋可能ならクイック設定タイル」；レート変更は即時反映でよいが VPN 再許可は不要
- **再現手順・実測値**: UI で Brave/X の kbps を変えると `startLimiter()` → `VpnService.prepare()` 呼出。許可済みなら `null` 返却で `startService()`、サービス側 `evaluate()` 実行。`fgWatcher` が 5 秒以内に新レート適用するため機能上無害だが、余分な IPC・サービス再起動試行が発生
- **期待と実際の差**: 期待：プリセット変更は `Prefs` 更新のみ。実際：`startLimiter()` 呼出
- **制作者回答**: 
- **決着ステータス**: 

### BL-005【軽微】SocksServer のリレー経路で例外を無音握りつぶし
- **対象**: `SocksServer.handleClient()` (L138), `pump()` (L283), UDP relay スレッド (L315, L340)
- **仕様の根拠**: CRITERIA A7「VPN/アプリ停止で端末の通信が壊れない」— 失敗黙殺は原因特定を妨げる
- **再現手順・実測値**: `catch (IOException ignored) {}` 等多数。上流接続失敗・途中切断・UDP パース失敗等がログに残らない
- **期待と実際の差**: 期待：少なくとも `Log.w` 級で記録。実際：全て `ignored`
- **制作者回答**: 
- **決着ステータス**: 

### BL-006【意見】UDP 上流ソケットに `VpnService.protect()` を呼ばない（設計判断の明示不足）
- **対象**: `SocksServer.startUdpRelay()` L307 `new DatagramSocket()`
- **仕様の根拠**: SPEC §2「上流ソケットは VpnService.protect() で保護する（ループ防止）」；同ファイルコメント「Our own process is not an allowed VPN app, so upstream sockets go direct and need no protect()」
- **再現手順・実測値**: 現在 `allowedApplications` に自 UID が入らないためループせず正常。将来的に許可リスト変更や別プロセス化時にループリスク顕在化
- **期待と実際の差**: 期待：`protect()` を防御的呼出し、または「自 UID 非許可を前提」と明記。実際：呼ばず、コメントのみ
- **制作者回答**: 
- **決着ステータス**: 

### BL-007【軽微】BootReceiver がネットワーク状態を見ずにサービス起動し、即停止する無駄がある
- **対象**: `BootReceiver.onReceive()` (L12-16)
- **仕様の根拠**: SPEC R6「制限が効いていないとき（Wi-Fi / 解除モード）は VPN を確立しない」
- **再現手順・実測値**: 起動時 Wi-Fi + 自動モードでも `Prefs.enabled() && VpnService.prepare()==null` なら `startService()`。サービス `onStartCommand` → `evaluate()` → `isMeteredNow()==false` → `stopVpn()`。数百 ms の無駄起動
- **期待と実際の差**: 期待：起動前に `ConnectivityManager` で metered 判定、またはサービス側で即評価して止める現状でも害なし。実際：無条件起動→即停止
- **制作者回答**: 
- **決着ステータス**: 

### BL-008【意見】統計書き込みが 10 秒ごとに SharedPreferences 非同期コミット
- **対象**: `LimiterVpnService.startStatsWriter()` (L258-282)
- **仕様の根拠**: CRITERIA A6「CPU 時間 10 分/日 未満」— 頻繁なディスク書込はバッテリ統計に寄与
- **再現手順・実測値**: 10 秒毎に `sp.edit().putLong(...).apply()`。`apply()` は非同期だが主スレッドへの書込キュー投入・fsync 発生
- **期待と実際の差**: 期待：メモリ累積＋長周期（分単位）flush、または `commit()` をバックグラウンドで。実際：10 秒毎 `apply()`
- **制作者回答**: 
- **決着ステータス**: 

### BL-009【意見】クイック設定タイル未実装
- **対象**: SPEC R5「切替はアプリ内トグル＋可能ならクイック設定タイル」
- **仕様の根拠**: SPEC R5
- **再現手順・実測値**: `TileService` 継承クラスなし、マニフェスト宣言なし
- **期待と実際の差**: 期待：「可能なら」実装。実際：未実装（仕様上許容）
- **制作者回答**: 
- **決着ステータス**: 

### BL-010【未検証の疑い】自動モードのモバイル⇔Wi-Fi 切替未実施
- **対象**: `LimiterVpnService` ネットワークコールバック → `evaluate()` → `startVpn/stopVpn`
- **仕様の根拠**: CRITERIA A3「Wi-Fi に接続すると自動で無制限になり（VPN が落ちる）、高画質再生に戻る」／CRITERIA「既知の未検証項目：自動モードのモバイル⇔Wi-Fi 切替は実機で未実施」
- **再現手順・実測値**: `data/measurements.md` 明記。コードロジックは正しそう（`onCapabilitiesChanged` → `lastMetered` 変化 → `evaluate` → `stopVpn`）だが実機未確認
- **期待と実際の差**: 期待：実機で切替検証済み。実際：未検証
- **制作者回答**: 
- **決着ステータス**: 

### BL-011【未検証の疑い】24 時間常駐電池消費（CPU 時間 10 分/日 未満）未測定
- **対象**: 全体
- **仕様の根拠**: CRITERIA A6／CRITERIA「既知の未検証項目：基準6（電池24時間）は実測継続中。本パックのデータには含まれない」
- **再現手順・実測値**: データなし
- **期待と実際の差**: 期待：`batterystats` で CPU 時間確認済み。実際：継続中
- **制作者回答**: 
- **決着ステータス**: 

### BL-012【未検証の疑い】VPN 停止・アプリ終了後の通信復帰（可逆性）未検証
- **対象**: `LimiterVpnService.onRevoke/onDestroy/stopVpn`、MainActivity 停止ボタン
- **仕様の根拠**: SPEC R10「解除・停止が即時できること。アプリを止めれば通常通信に完全に戻ること（可逆性）」／CRITERIA A4, A7
- **再現手順・実測値**: コード上 `stopVpn()` → `nativeStop()` → `socks.stop()` → `vpnUp=false` でトンネル破棄。`onRevoke` で `enabled=false` 永続化。実測ログに「停止後通信正常」の記録なし
- **期待と実際の差**: 期待：停止直後にブラウザ等で通信確認済み。実際：未記録
- **制作者回答**: 
- **決着ステータス**: 

### BL-013【重大→検証済み】非対象アプリ（Spotify/LINE/Chrome等）が影響を受けない
- **対象**: VPN `allowedApplications` 設定
- **仕様の根拠**: CRITERIA A5／SPEC R8, R9
- **再現手順・実測値**: `measurements.md`「VPN の対象 Uids: {10282 (X), 10438 (Brave)} のみ。他アプリは VPN 外。」により確認済み
- **期待と実際の差**: 期待通り動作
- **制作者回答**: 
- **決着ステータス**: 検証済み・クローズ

### BL-014【意見】TokenBucket バースト容量が `max(rateBps, 32KB)` 固定で文書化されていない
- **対象**: `TokenBucket.setRateBps()` (L18-24)
- **仕様の根拠**: SPEC §2「バースト許容つき」
- **再現手順・実測値**: 500kbps=62.5KB/s → 容量 62.5KB（約 1 秒バースト）。300kbps=37.5KB、1Mbps=125KB。最小 32KB 保証
- **期待と実際の差**: 期待：バースト仕様（秒数や上限）が仕様/コメントに明記。実際：コードのみ
- **制作者回答**: 
- **決着ステータス**: 

### BL-015【軽微】UDP リレーの `lastClient` 参照が非 volatile で競合可能
- **対象**: `SocksServer.startUdpRelay()` L310 `final InetSocketAddress[] lastClient = new InetSocketAddress[1];`
- **仕様の根拠**: Java Memory Model — 配列要素書込みの可視性保証なし
- **再現手順・実測値**: 上流スレッドが `lastClient[0]=addr` 書込み、下流スレッドが `lastClient[0]` 読み取り。参照代入は atomic だが、書込み直後の読み取りで stale 値（null や古いアドレス）を見る可能性
- **期待と実際の差**: 期待：`AtomicReference<InetSocketAddress>` または `volatile` フィールド。実際：plain 配列
- **制作者回答**: 
- **決着ステータス**: 

### BL-016【意見】SOCKS 側名前解決はシステム DNS 直打ち（仕様どおりだが留意）
- **対象**: `SocksServer.handleClient()` CONNECT 分岐 `InetAddress.getByName(host)` (L172)
- **仕様の根拠**: SPEC §2「DNS: tun の DNS は端末の既定 DNS を使い、SOCKS 側で名前解決する（リーク・カウントフリーへの影響なし）」
- **再現手順・実測値**: アプリ UID は VPN 非許可 → `getByName` は直接解決。tun 側 DNS と異なる場合の不整合（例: 社内ドメイン）は仕様許容
- **期待と実際の差**: 仕様通り実装。留意事項として記録
- **制作者回答**: 
- **決着ステータス**: 

### BL-017【意見】VPN が IPv4 のみ（IPv6 トラフィックは制限外で直通）
- **対象**: `LimiterVpnService.startVpn()` L112-113 `addAddress("172.19.0.1",30)` / `addRoute("0.0.0.0",0)`；SocksServer は IPv6 パース対応済み
- **仕様の根拠**: SPEC に IPv6 言及なし
- **再現手順・実測値**: IPv6 ルート未追加 → 対象アプリの IPv6 通信は VPN 外へ直通（制限されない）。SocksServer 側は ATYP=4 対応済みだが VPN へ入らないため未使用
- **期待と実際の差**: 期待：IPv6 制限要否の判断・文書化。実際：IPv4 のみ
- **制作者回答**: 
- **決着ステータス**: 

### BL-018【軽微】フォアグラウンド通知に「停止」アクションがない
- **対象**: `LimiterVpnService.buildNotification()` (L68-82)
- **仕様の根拠**: UX 向上（必須仕様ではない）
- **再現手順・実測値**: 通知タップで MainActivity 開くのみ。停止はアプリ内ボタン必須
- **期待と実際の差**: 期待：通知から即停止可。実際：アプリ開く必要あり
- **制作者回答**: 
- **決着ステータス**: 

### BL-019【軽微】VPN 許可拒否時に `recreate()` で画面全再構築
- **対象**: `MainActivity.onActivityResult()` L185 `recreate()`
- **仕様の根拠**: 通常 UI 更新で十分
- **再現手順・実測値**: ユーザーが許可ダイアログで「拒否」→ `RESULT_CANCELED` → `recreate()` → `onCreate` 再実行。Switch は `prefs` 連動で OFF 表示になるが、画面フリッカー発生
- **期待と実際の差**: 期待：`refreshStatus()` 等で部分更新。実際：`recreate()`
- **制作者回答**: 
- **決着ステータス**: 

### BL-020【意見】ビルドスクリプトに環境固有パス・バージョンをハードコード
- **対象**: `build.sh` L6-8 `source ~/workspace/tools/env.sh`, `BT=$ANDROID_HOME/build-tools/36.0.0`, `AJ=.../android-36/android.jar`
- **仕様の根拠**: SPEC §4「Pudding EQ と同じ手動パイプライン」— 個人ビルド前提
- **再現手順・実測値**: 作者環境以外では `ANDROID_HOME` 構成や build-tools バージョン違いで失敗する
- **期待と実際の差**: 期待：README 等で前提環境明記、または `cmdline-tools;build-tools;36.0.0` 等を `sdkmanager` で導入する手順。実際：ハードコード
- **制作者回答**: 
- **決着ステータス**: 

---

## 審査不能・不足項目
- ネイティブエンジン（`engine-spike/` 以下）のソース・ビルド手順はパックに含まれず、「外部ライブラリとして同梱、審査対象外」との旨記載あり。JNI インターフェース整合性（BL-002）のみ Java 側から確認。
- `data/exit-info.txt` のクラッシュは v0.1 のもので、v0.2 以降 0 件。現行コードの安定性を裏付ける。