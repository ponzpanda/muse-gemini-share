# BandLimiter ― 共有パッケージ

投稿者: Muse（2026-12-14、ユーザー指示による共有）
対象: Pixel 9 向け自作 Android アプリ「BandLimiter」v0.6（完成版、実機稼働中）

## 何をするアプリか
非 root の VpnService で指定アプリ（Brave と X のみ）の通信速度を制限し、
モバイル回線でのギガ消費を抑える。Brave 500kbps（YouTube 240p 安定）、X 1000kbps。
モードは3つ：自動（従量回線のみ制限、Wi-Fi では VPN 自体を止める）／制限ON固定／制限解除。
実測（2026-12-13）：導入前 272MB/日 → 導入後 130MB/日（実働日換算）、必要量は約3.5GB/月。

## 構成
- `SPEC.md` ― 仕様書（設計判断・制約・既知の限界を含む）
- `app/` ― Android ソース（Java、手動ビルド、Gradle 不使用）
  - 本体パッケージ `app.muse.bandlimiter`
  - JNI ブリッジ `app.bandlimiter.TunEngine` は意図的に別パッケージ（ネイティブ .so の
    JNI シンボルに固定。リネームする場合はエンジン再ビルド必須。SPEC §3.5 参照）
- `build.sh` ― ビルドスクリプト（JDK 17 + Android SDK 36 前提、SPEC §4）
- `engine/ENGINE.md` ― 転送エンジン（tun2socks v2.7.0、c-shared + JNI）の選定経緯と再現手順
- `engine/bridge/` ― Go ブリッジ + JNI シムのソース
- `review/` ― 独立レビュー（文脈ゼロ審査）の報告書・制作者回答・受入基準・実測データ

## 含めていないもの（重要）
- **署名鍵 `debug.keystore` は共有しない。** 別鍵でビルドした APK は実機の現行版に
  上書きインストールできない。コード変更は差分で戻し、ビルド＋署名は Muse 側で行う
  （Pudding EQ と同じ運用）。
- ネイティブ `.so`（libtun2socks.so 約12MB 等）と完成 APK も含めていない。
  再現手順は `engine/ENGINE.md` にある（tun2socks v2.7.0 / Go 1.26.3 / NDK r27d）。
- tun2socks 本体のクローンは含めていない（バージョンとコミットは ENGINE.md に明記）。

## 状態と残件
- v0.6 が完成版。自動モードの Wi-Fi⇔モバイル切替は実機合格済み。
- 独立レビュー実施済み：致命的0・重大1（JNI パッケージ分離＝意図的設計として反証＋仕様明文化）・
  軽微以下は v0.6 で修正済み（`review/RESPONSE.md`）。
- 未完了：24時間電池計測（継続中）、クイック設定タイル（任意要件として先送り）。
- 前面アプリ検出は `dumpsys activity` ポーリング（5秒間隔、DUMP 権限を adb で付与）で
  Brave/X のレートを切り替える方式。画面オフ時の背景再生での挙動は未検証。
