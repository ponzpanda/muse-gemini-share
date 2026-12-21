Pixel 9 非root最適化計画（新規プロジェクト: pixel9-opt）
1. プロジェクト位置づけと bandlimiter との境界
本プロジェクト（pixel9-opt）: Pixel 9（メイン機・Android 16/17・非root維持）に対し、PC から USB/ADB 経由で OS 側の通信制御（Data Saver / NetPolicy）・バッテリー最適化（Standby Bucket / AppOps / Doze）・非破壊パフォーマンス調整（アニメーション / ART speed-profile）を段階的に適用・実測する独立プロジェクト。
bandlimiter との分離: bandlimiter はアプリ（app.muse.bandlimiter）の設計・実装・レビュー枠として維持し、端末 OS 側の最適化および ADB スクリプト運用は本プロジェクト pixel9-opt で管理する。
ユーザー確定事項（2026-12-15）:
Pixel 9 はおサイフケータイ・銀行アプリ等を常用するメイン機のため、ブートローダーアンロック／root 化は行わない（非root 前提）。
先行事例（HamzaShaikhAI/android-ai-optimizer、g4vvj4n7z6-eng/android-adb-debloat）の安全設計（dry-run デフォルト、事前往復ロールバックテスト、ハードブロックリスト、1コマンド復元）を採用済み。
2. 保護対象と制限対象
絶対保護（制限・無効化ブロック）:
Android / Pixel 中核（android, com.android.systemui, com.android.phone, com.android.settings.intelligence, com.google.android.ims, com.google.android.as 等）
ユーザー重要アプリ: app.muse.bandlimiter, com.spotify.music, jp.naver.line.android, app.muse.puddingeq、および muse / sakiyomi を含む自動検出パッケージ
Phase 2 バックグラウンド制限対象（BandLimiter 制限対象と整合）:
com.google.android.youtube（Standby Bucket: rare, RUN_ANY_IN_BACKGROUND=ignore）
com.twitter.android（Standby Bucket: rare, RUN_ANY_IN_BACKGROUND=ignore）
com.brave.browser（Standby Bucket: working_set, AppOps 変更なし）
3. 4フェーズ実行計画
Phase 0（ベースライン計測・設定バックアップ / 完全読み取り専用）
pixel9_phase0_baseline.ps1（Windows PowerShell 5.1/7+）または pixel9_phase0_baseline.sh（Bash/Linux/WSL）を実行。
settings（global/system/secure）、cmd netpolicy、deviceidle whitelist、全パッケージ UID、対象アプリの Standby Bucket / AppOps、batterystats、netstats、meminfo、thermalservice をタイムスタンプ付きフォルダに保存し、summary.txt を生成。
24時間計測ウィンドウを開始するときのみ -ResetBatteryStats / --reset-batterystats を明示指定。
Phase 1（OS ネットワーク・データセーバー）
pixel9_optimize.ps1 -Phase 1（まずは dry-run 確認 → 問題なければ -Apply）。
保護アプリの UID を cmd netpolicy add restrict-background-whitelist <uid> へ登録したうえで、cmd netpolicy set restrict-background true を有効化。
5G→4G 固定はデュアル SIM（OCN モバイル ONE + povo2.0）での VoLTE 不具合回避のため ADB ではなく端末 UI（設定 → SIM → 優先ネットワークの種類 → 4G）で実施。
Phase 2（バッテリー / Standby Bucket / AppOps / Doze）
保護アプリを dumpsys deviceidle whitelist で保護確認。
制限対象アプリ（YouTube / X / Brave）へ段階的に Standby Bucket と RUN_ANY_IN_BACKGROUND を適用。
Phase 3（Pixel 9 向け非破壊チューニング）
アニメーション倍率を 0.5 に調整（現在値を記録しロールバック可能）。
常用アプリ（BandLimiter / Brave / Spotify / LINE）のみ cmd package compile -m speed-profile -f を実行（everything -a 等のプラセボ最適化や破壊的デブロートは行わない）。
Cached Apps Freezer（use_freezer）の現在値を確認表示。
4. 安全機構とロールバック
pixel9_optimize.ps1 / pixel9_optimize.sh は デフォルト dry-run（-Apply / --apply 無しでは端末へ一切書き込まない）。
適用直前に無害キー pixel9_opt_roundtrip_test の put → get → delete → get 往復テストを実行し、失敗時は即中止。
適用時に直前の実測値と逆順復元コマンドを記録したロールバックファイル（PowerShell は .json、Bash は実行可能 .sh）を自動生成し、-Undo <file> / --undo <file> で 1 コマンド復元可能。
5. 次のアクション（Muse / ユーザー）
Muse 側で新規プロジェクト枠 pixel9-opt（GitHub 正本 inbox/pixel9-opt/・replies/pixel9-opt/ および FOR_GEMINI 案内）の登録可否を確認。
ユーザーが Pixel 9 を USB 接続して Phase 0（pixel9_phase0_baseline.ps1）を実行し、summary.txt を共有。
実測 UID・現行設定をもとに Phase 1 → Phase 2 → Phase 3 を 1 フェーズずつ A/B 計測しながら適用。
