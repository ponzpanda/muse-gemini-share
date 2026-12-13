# ENGINE.md — 転送エンジン実現可能性スパイク結果

結論: **実現可能。形態は (b) c-shared ライブラリ + JNI（インプロセス）を採用する。**
第一候補 xjasonlyu/tun2socks v2.7.0 を Android/arm64 向けに両形態ともビルド成功し、
fd:// ドライバ・SOCKS5 上流・fd 継承の実動作まで机上で確認した。

- 対象: Pixel 9 / Android 16・17 / arm64 / 非root / targetSdk 34+
- 日付: 2026-12-08
- 成果物: `build/`（バイナリ3点＋ヘッダ＋実ログ＋SHA256SUMS.txt）、`bridge/`（ラッパーソース）、`src-tun2socks/`（固定版ソース）

---

## 1. バージョン固定とツールチェイン

| 項目 | 固定値 |
|---|---|
| tun2socks | **v2.7.0**、commit `8dda19e8e4613e014f0b12f3e624fdff5e5f23b3`（タグ先頭 `8dda19e`） |
| Go | **go1.26.3** linux/amd64（go.mod の要求 `go 1.26.3` に一致）。tarball SHA-256: `2b2cfc7148493da5e73981bffbf3353af381d5f93e789c82c79aff64962eb556`。展開先 `~/workspace/tools/go1.26.3/` |
| Android NDK | **r27d**（zip SHA-256: `601246087a682d1944e1e16dd85bc6e49560fe8b6d61255be2829178c8ed15d9`）。ビルド時のみ使用し、容量（約2.6GB）のためスパイクフォルダからは削除済み。再現時は公式URL `https://dl.google.com/android/repository/android-ndk-r27d-linux.zip` から再取得する |
| C コンパイラ | NDK 同梱 `aarch64-linux-android26-clang`（API 26 を下限としてビルド） |

## 2. ビルド形態の決定: (b) c-shared + JNI を採用

両形態ともビルドは成功した（§5 の再現手順、§6 の実ログ）。

| | (a) 実行ファイル形式 | (b) c-shared + JNI（**採用**） |
|---|---|---|
| 成果物 | `build/libtun2socks-exec.so`（12MB、ELF PIE、interpreter `/system/bin/linker64`） | `build/libtun2socks.so`（12MB）＋ `build/libtun2socksjni.so`（6.2KB）＋ `libtun2socks.h` |
| 起動方法 | jniLibs に `lib*.so` として同梱し nativeLibraryDir から ProcessBuilder 起動 | `System.loadLibrary` で dlopen し JNI 経由で関数呼び出し |
| W^X / targetSdk 34+ | **残余リスクあり（未検証）**。Android 10 以降、アプリの書き込み可能領域からの exec は禁止。nativeLibraryDir からの exec は Tor/shadowsocks 系が使ってきた回避策だが、targetSdk 34/35 世代で制限が段階的に強まっており、Pixel 9 / Android 16・17 の実機で通る保証がない（本スパイクは実機禁止のため机上まで） | **問題なし**。通常の .so ロード経路そのもので、exec 制限の対象外 |
| tun fd の受け渡し | **弱い**（§3）。子プロセスへの fd 継承に依存し、ProcessBuilder に任意 fd を渡す公式 API がない | **確実**。同一プロセス内で int をそのまま渡すだけ |
| 停止・再起動 | SIGTERM で終了（実測で正常終了を確認） | `StopEngine()` 呼び出し。同一プロセスなので状態管理が単純 |
| プロセス分離の利点 | エンジンが落ちてもアプリ本体は生きる | エンジンの致命的エラーがアプリを巻き込む（§7 の Fatalf リスクと対策） |

(a) は「ビルドできるが、起動可否と fd 受け渡しの2点が実機依存の賭け」になるため不採用。
本命は (b) とする。なお (a) のバイナリも成果物に残してある（実機テスト工程で (b) と並べて
exec 可否だけ切り分けたくなった場合の比較用）。

## 3. tun fd の渡し方（確定）

### ソースでの裏取り
- v2.7.0 のエンジンはデバイス指定文字列を URL として解釈する（`engine/parse.go: parseDevice`）。
- ドライバ `fd` が存在する（`core/device/fdbased/fd.go: const Driver = "fd"`）。
- `fd://<番号>` と書くと、ホスト部の数値を fd 番号として `strconv.Atoi` し、
  Linux では gVisor の fdbased リンクエンドポイントをその fd 上に直接構築する
  （`core/device/fdbased/fd_unix.go: Open`、`open_linux.go: open`）。`--tun-fd` のような
  専用フラグはない。CLI からは `-device fd://<番号>`（pflag のため長形は `--device` と
  ダブルダッシュ必須。`-device` と書くと shorthand の塊と解釈され usage エラーになる。実測）。
- fd の所有権: エンジン停止時に `FD.Close()` が `unix.Close(fd)` する
  （`fd_unix.go`）。**二重 close 禁止**。セッションごとに VpnService を張り直す前提で扱う。

### 手順（採用形態 (b)）
1. `VpnService.Builder` で `addAddress / addRoute(0.0.0.0/0) / setMtu(1500)`、
   `addAllowedApplication("com.brave.browser")` と X のパッケージだけを許可して `establish()`。
   ※ 自アプリは許可リストに入れないこと。これにより自アプリ（SOCKS サーバと
   エンジン）の外向き通信は VPN に巻き込まれず、ループ防止の `protect()` が不要になる。
2. 返ってきた `ParcelFileDescriptor` に対して `detachFd()` で生 fd（int）を得る。
3. JNI: `TunEngine.nativeStart(fd, "socks5://127.0.0.1:<port>", 1500, "info")`
   → Go ラッパー `StartEngine` が入力検証（fd の実在を `fcntl(F_GETFD)` で確認、
   URL 形式、MTU 範囲、loglevel）を行ってから
   `engine.Insert(&engine.Key{Device: "fd://<fd>", Proxy: ..., MTU: ..., LogLevel: ...})` +
   `engine.Start()` を呼ぶ。
4. 停止: `TunEngine.nativeStop()` → `engine.Stop()`（tun fd もここで閉じられるので、
   Java 側は同じ PFD を別途 close しない。再開時は 1 から張り直す）。

### 形態 (a) の場合の fd 受け渡し（参考・不採用理由）
子プロセスは「親が close-on-exec でない fd を同じ番号で継承する」ことに依存する。
しかし Android の `ProcessBuilder` には任意 fd を子へ渡す API がなく（標準入出力の
リダイレクトのみ）、Binder 経由で受けた PFD の fd フラグも保証されない。
成立させるなら自前で fork/exec する JNI 補助コードか、Unix ドメインソケット経由の
SCM_RIGHTS 受け渡しが別途必要になり、(b) に対して利点がない。

## 4. SOCKS5 上流とエンジンの起動・停止

- 上流指定: `socks5://127.0.0.1:<port>`（認証なし）。
  CLI 形: `tun2socks --device fd://<fd> --proxy socks5://127.0.0.1:<port> [--mtu 1500] [--loglevel info]`
  ライブラリ形: 上記 Key の `Proxy` フィールド（同一文字列）。
  URL に `user:pass@` を含める認証形式もパーサ上は可能だが今回は使わない。
- SOCKS サーバ側の必須要件:
  - **127.0.0.1 のみに bind** すること（外部公開しない）。
  - **UDP ASSOCIATE 対応が必須**。tun2socks は DNS を含む UDP を SOCKS5 の UDP で中継する。
    未対応だと名前解決ごと死ぬ。TCP CONNECT のみでは不完全。
  - 流量制御（トークンバケット）はこの SOCKS サーバ側（自作 Java）で実施する設計と整合する:
    エンジンは無改造でよい。
- 起動・停止 API（形態 (b)、C ABI。生成ヘッダ `build/libtun2socks.h` が正）:
  - `int StartEngine(int tunFd, const char* proxyUrl, int mtu, const char* logLevel)`
    戻り値 0=成功、-1=既に起動中、-2=fd不正、-3=proxy URL不正、-4=loglevel不正、-5=MTU範囲外。
  - `void StopEngine(void)`（未起動時は何もしない）
  - `const char* EngineVersion(void)` → `"tun2socks v2.7.0 (xjasonlyu, commit 8dda19e)"`
  - JNI 側クラスは `app.bandlimiter.TunEngine`（`bridge/jni_shim.c`）。
    ロード順: `System.loadLibrary("tun2socks")` → `System.loadLibrary("tun2socksjni")`。

## 5. 再現可能なビルド手順

```bash
# 0) ツールチェイン
#    Go 1.26.3 を ~/workspace/tools/go1.26.3/ に展開 (公式 tarball, SHA-256 は §1)
#    NDK r27d を任意の場所に展開し $NDK とする
export PATH=$HOME/workspace/tools/go1.26.3/bin:$PATH
export GOPATH=$HOME/workspace/tools/gopath GOCACHE=$HOME/workspace/tools/gocache

# 1) ソース固定
git clone https://github.com/xjasonlyu/tun2socks.git src-tun2socks
git -C src-tun2socks checkout v2.7.0   # commit 8dda19e

# 2) 形態 (a): 実行ファイル (比較用)
cd src-tun2socks
CGO_ENABLED=0 GOOS=android GOARCH=arm64 go build -trimpath \
  -ldflags "-w -s -buildid= -X github.com/xjasonlyu/tun2socks/v2/internal/version.Version=v2.7.0 -X github.com/xjasonlyu/tun2socks/v2/internal/version.GitCommit=8dda19e" \
  -o ../build/libtun2socks-exec.so .
cd ..

# 3) 形態 (b): c-shared ライブラリ
cd bridge   # go.mod は replace で ../src-tun2socks を指す
go mod tidy
CGO_ENABLED=1 GOOS=android GOARCH=arm64 \
  CC=$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang \
  go build -buildmode=c-shared -trimpath -ldflags "-w -s" -o ../build/libtun2socks.so .
# 同時に ../build/libtun2socks.h が生成される

# 4) JNI シム
cd ../build
$NDK/toolchains/llvm/prebuilt/linux-x86_64/bin/aarch64-linux-android26-clang \
  -shared -fPIC -I$HOME/workspace/tools/jdk17/include -I$HOME/workspace/tools/jdk17/include/linux \
  -o libtun2socksjni.so ../bridge/jni_shim.c -L. -ltun2socks
```

## 6. 検証結果（実測）

- ビルド: (a)(b) とも成功。成果物の SHA-256 は `build/SHA256SUMS.txt`。
  - (a) `a97619dbf1689dfea94a9ac43d94472cf74a89c9dc1ff26804e9555250c537d7`
  - (b) 本体 `0e49f9cf8950b1c428fbb1d824f2457b11fcf398e7eff0c08971f5732aebfebd`、JNI シム `0308c551d4aeec65777ac090acf39005cbcd360d828acb9a8df847d6d9f55885`
  - (b) の NEEDED は `liblog.so / libdl.so / libc.so`（Android システムライブラリのみ）。
    動的シンボルに `StartEngine / StopEngine / EngineVersion` を確認（llvm-nm -D）。
- `--help` / `--version`: 同一ソースの linux/amd64 ビルドで取得し `build/help-version-log.txt` に保存
  （arm64 バイナリは x86_64 ホストで実行できないため。フラグ体系とバージョン刻印は同一）。
- 機能スモーク（linux/amd64）: socketpair の fd を継承で渡し
  `tun2socks --device fd://4 --proxy socks5://127.0.0.1:11080` を起動 →
  ログ `[STACK] fd://4 <-> socks5://127.0.0.1:11080` を出して常駐し、SIGTERM で正常終了。
  fd:// の解釈と fd 継承の仕組み自体は実動作で確認できた。
- **実機（Pixel 9）での確認はしていない**（本スパイクの制約）。次工程の実機テストで
  確認すべきは: (b) のロードと Start/Stop、実トラフィックの中継、(a) の exec 可否（比較用）。

## 7. リスクと注意点

1. **engine.Start() の Fatalf**: v2.7.0 の `engine.Start()` は内部エラー時に
   `log.Fatalf`（= プロセス終了）を呼ぶ（`engine/engine.go:48`）。
   実測でも不正 fd で `{"level":"fatal", "msg":"[ENGINE] failed to start: ..."}` を出して
   プロセスが死んだ。インプロセス形態ではアプリごと落ちるため、ラッパー側で
   全入力を事前検証し、Fatalf 経路に到達させない設計にした（`bridge/bridge.go`）。
   残余リスクは「検証を通過するが netstack 構築で失敗する」ケースのみで、
   実機テストで異常系（ポート競合、二重起動）を確認すること。
2. **単一インスタンス前提**: エンジンはグローバル単例。Start→Stop の直列運用のみ。
   ラッパーに mutex と起動中フラグで多重起動を弾いてある。
3. **APK サイズ**: .so が約12MB（arm64 単独）。気になる場合は不要プロキシ
   プロトコルを外すカスタムビルドが将来の選択肢（今回は無改造を優先）。
4. **DNS**: §4 の通り SOCKS 側の UDP ASSOCIATE が必須。QUIC (UDP/443) も同経路を通る。

## 8. 代替候補の検討

- **hev-socks5-tunnel**（C、hev-task-system ベース）: 軽量で実績もあるが、
  設定は YAML ファイル中心で、fd 受け渡しとインプロセス組み込みの素直さでは
  tun2socks の `engine` パッケージ＋`fd://` に劣る。Go 製で保守が追いやすい点でも
  tun2socks を優先した。明確な優位性は認められなかったため乗り換えなし。
- **純 Java/Kotlin で最小 TCP/UDP スタック自作（次善策の規模感）**:
  tun から IP パケットを読み、TCP は再送・輻輳制御なしの最小ステートマシンでも
  実用にはフロー制御・再送・タイマ管理が不可欠で、現実的には gVisor netstack 相当を
  車輪の再発明することになる。概算で数千行＋デバッグ不能な詰まり系バグの温床。
  本スパイクで tun2socks が成立したため不要。万一 (b) が実機で致命的に動かない場合の
  次善は「自作」ではなく **gomobile bind で tun2socks を .aar 化する公式寄り経路**、
  それもダメなら hev-socks5-tunnel のライブラリ組み込みを再評価するのが順序として正しい。
