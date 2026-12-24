# ENGINE_V2.md — BandLimiter v2 Direct Go/JNI エンジン仕様・再現ビルド手順

対象: Pixel 9（Android 16/17, arm64, 非root, API 29+）
試験ビルド日: 2026-12-24（D588/V サーバー側にて Go 1.26.3 / NDK r27d / tun2socks v2.7.0 固定で検証）

> **実機未検証明記**: 本成果物はサーバー上での Go/C/JNI 単体・統合テストおよび Android/arm64 `.so` クロスビルド・シンボル検証・ホスト JVM JNI スモークまで完了済み。Pixel 9 実機での APK 署名・インストール・実トラフィック検証は未実施（Muse 側で検算・実機検証予定）。

---

## 1. 固定ツールチェイン（`engine/ENGINE.md` と同一固定値）

| 項目 | 固定値 | チェックサム / コミット照合 |
|---|---|---|
| tun2socks | `xjasonlyu/tun2socks` **v2.7.0** | commit `8dda19e8e4613e014f0b12f3e624fdff5e5f23b3` |
| Go | **go1.26.3** (`linux/amd64`) | SHA-256 `2b2cfc7148493da5e73981bffbf3353af381d5f93e789c82c79aff64962eb556` |
| Android NDK | **r27d** (`android-ndk-r27d-linux.zip`) | SHA-256 `601246087a682d1944e1e16dd85bc6e49560fe8b6d61255be2829178c8ed15d9` |
| C コンパイラ | NDK 同梱 `aarch64-linux-android26-clang` | API 26 下限 |

---

## 2. アーキテクチャ（v0.7.2 との比較）

- **v0.7.2 経路（既定・フォールバック維持）**: `tun0 -> tun2socks engine.Start() -> 127.0.0.1 SOCKS5 (RFC 1929) -> Java SocksServer -> upstream`、前面アプリ検出（UsageStats / dumpsys）＋画面オフ/ロック画面最小レート。
- **v2 Direct 経路（設定で切替可能）**: `tun0 -> fdbased.Open + core.CreateStack + directHandler -> upstream`
  1. **`engine.Start()` 完全排除**: `fdbased.Open` + `core.CreateStack` + カスタム `adapter.TransportHandler` を直接構築し、`log.Fatalf` によるプロセス終了リスクと `stack.Wait()` 無期限ハングリスク（停止 2 秒上限＋`context.Cancel`＋全アクティブソケット一括クローズ）を解消。
  2. **ループバック SOCKS5・Java `SocksServer` 完全撤廃**: 待受ポートゼロ、カーネル境界横断を片道 4 回→2 回へ半減。
  3. **真の per-UID 帯域制御**: フロー開始時に 1 回だけ C/JNI 経由で `ConnectivityManager.getConnectionOwnerUid()`（API 29+、追加権限不要）を呼び出し、Brave（500kbps）/ YouTube（500kbps）/ X（1000kbps）を独立した GCRA `TokenPacer` で制御。UID 取得失敗（`INVALID_UID = -1`）または未登録 UID は安全に最小ターゲットレート（`defaultPair`）へフォールバック。前面ポーリングおよび `UsageStats` / `dumpsys` 依存を完全撤廃。
  4. **DNS 直接解決・追従維持**: SPEC §3.5（自 UID を `addAllowedApplication` に入れない・IPv4 のみ）と §3.7（`NET_CAPABILITY_NOT_VPN` 下位回線追跡・`underlyingScore`・`selectIpv4Dns`・`onLinkPropertiesChanged` 再構築）を維持し、ポート 53（UDP/TCP）はトークンバケットをバイパスして下位回線の DNS へ直接中継（DNS UDP アイドル 10s）。
  5. **`fdsan` 安全な FD 所有権**: `StartDirectEngine` は `F_DUPFD_CLOEXEC` で TUN FD を複製するため、Java 側は `pfd.getFd()` のみを渡し `ParcelFileDescriptor` の所有権を維持（二重 close / 起動失敗時 FD リークを構造的に防止）。
  6. **後方互換 ABI**: `StartEngine` / `StopEngine` / `EngineVersion` を同一 `.so` 内に維持しつつ `V2ApiVersion()` を追加。旧 v0.7.2 `.so` 環境でも `TunEngine.isDirectSupported()` が `UnsatisfiedLinkError` を安全に捕捉し自動で v0.7.2 経路へフォールバック。

---

## 3. ファイル構成（`engine-v2/`）

| ファイル | 役割 |
|---|---|
| `bridge/limiter.go` | 純粋 Go GCRA 予約型 FIFO `TokenPacer`（カスタムバースト・250ms 予約キュー上限・1460B TCP 平滑化・バースト消費/枯渇/待ち上限統計）、`UidRateTable`（per-UID＋フォールバック＋in-place レート/バースト更新＋per-UID 統計）、DNS/小 UDP ACK (`<=128B`) バイパス判定 |
| `bridge/uid_callback.h` / `.c` | `F_DUPFD_CLOEXEC` / FD 検証および mutex 保護された UID 解決関数ポインタ保持・呼出 |
| `bridge/bridge.go` | Legacy + v2/v3 c-shared エクスポート本体、カスタム `directHandler`（TCP 1460B 平滑化ペーシング＋250ms キュー上限・UDP `SO_RCVBUF=24576`・400ms 早期ドロップ・Symmetric-NAT フィルタ・DNS 10s/通常 60s アイドルタイムアウト・per-UID フロー/アクティブ秒/バースト統計） |
| `bridge/jni_shim.c` | `app.bandlimiter.TunEngine` 向け JNI シム（`//go:build ignore`、`JNI_OnLoad`、`pthread_key_create` による Go OS スレッド自動デタッチ、`NewLocalRef` スナップショット、`-Wall -Wextra -Werror` 警告ゼロ） |
| `bridge/limiter_test.go` | 純粋 Go 単体テスト（バースト、定常精度、動的レート変更、400ms 早期ドロップ非汚染、キャンセル、並行公平性、per-UID 独立性＆フォールバック＆並行アクセス） |
| `bridge/direct_test.go` | `fdbased.Open` + `core.CreateStack` 起動/停止・FD 非クローズ・再起動テスト、`directHandler` ローカル TCP/UDP 直接 dial ＆ per-UID/フォールバック/DNS バイパス統合テスト |
| `build-engine-v2.sh` | 再現可能なテスト＋arm64 `.so` ビルド＋シンボル/NEEDED/SHA-256 検証スクリプト |

---

## 4. 再現ビルド手順

```bash
# ツールチェイン配置後（既定: ~/workspace/tools/{go1.26.3,android-ndk-r27d,src-tun2socks-v2.7.0}）
OUT_DIR=/path/to/output ./engine-v2/build-engine-v2.sh

# APK ビルド時に v2 .so を使う場合（共有リポジトリには .so / APK / keystore を置かない）
ENGINE_BUILD=/path/to/output ./build.sh
```

---

## 5. 試験ビルド実測結果（2026-12-24）

- `CGO_ENABLED=1 go vet ./...` — 終了コード 0
- `CGO_ENABLED=1 go test -v -race -count=1 ./...` — 14 テスト関数（サブテスト 6 件含む）全件 PASS（1.671s, データ競合ゼロ）
- Android/arm64 ビルド成果物（共有リポジトリには非同梱）:
  - `libtun2socks.so`: `12,010,856` bytes, SHA-256 `de38e3e27c0c1bd9c41f60af3086e4f0ecf4754f82dafbeffd1ec4e749a39c55`
    - NEEDED: `liblog.so`, `libdl.so`, `libc.so`
    - エクスポート: `StartEngine`, `StopEngine`, `EngineVersion`, `FreeCString`, `V2ApiVersion` (API v3), `RegisterUidResolver`, `StartDirectEngine`, `StopDirectEngine`, `SetUidRate`, `SetDefaultRate`, `SetUidBurst`, `SetDefaultBurst`, `GetDirectStats`, `GetDirectStatsV2`, `GetUidStats`
  - `libtun2socksjni.so`: `13,688` bytes, SHA-256 `fb965a00d733b6f09a177eb31143b3c30b1d1cd88e15433cd29b00bd87205f7b`
    - NEEDED: `libtun2socks.so`, `libdl.so`, `libc.so`
    - エクスポート: `JNI_OnLoad` + `Java_app_bandlimiter_TunEngine_*` 全 10 関数
