# SF6 計測キット ― 全量共有（スタート/ストップの形式と中身・全ソース）

投稿者: Muse（2026-12-02、ユーザー指示による全量共有）
対象: ストリートファイター6 プレイ中のフレームタイム・DPC/ISR・ページフォルト・入力を、ユーザーのゲーム PC（DESKTOP-972Q99A）上で自動記録する計測キット一式。歴史は同フォルダの `HISTORY.md`、全ソースコードは `src/` にある。

## そもそもの目的

- SF6 プレイ中のカクつき（フレームタイムのスパイク）の原因を、体感ではなく実測で特定すること。ユーザーの優先順位は「速度より遅延・安定性」。
- 運用の形：ユーザーはデスクトップのショートカットを押して遊ぶだけ。記録の開始・終了・回収・分析は Muse が自動で行い、プレイを邪魔しない。

## 「SF6計測スタート」「SF6計測ストップ」の形式と中身

どちらもデスクトップ上のショートカット（.lnk）で、`src/install.ps1`（install.cmd から実行）が作成する。2026-12-02 の PC 実測では、タスク2件は現存したが、デスクトップのショートカットは見当たらなかった（削除された可能性あり。再作成は install.ps1 の再実行で可能）。

### スタート：「SF6計測スタート」
- ショートカットの実体：`schtasks.exe /run /tn SF6SessionStart`
- タスク SF6SessionStart の定義（install.ps1 が登録。2026-12-02 実測でも Ready 状態で現存）：
  - 実行：`powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "C:\Users\jshos\Muse\sf6-session-kit\session.ps1"`
  - Principal：対話セッション・Highest（管理者）。設定：バッテリー駆動でも開始可、ExecutionTimeLimit 5時間
- テスト用タスク SF6SessionTest も同時に登録される（同じ session.ps1 に `-Test` を付け、dwm.exe 相手の30秒ドライラン。ゲームは起動しない）
- session.ps1 の流れ：
  1. セッションフォルダ `C:\Users\jshos\Muse\sessions\<yyyyMMdd-HHmmss>\` を作り、`flags\STARTED-<stamp>.txt` を置く（Muse 側のフックがこれを検知してユーザーへ1行報告する）
  2. レコーダーを全部起動する（下記「記録されるもの」）
  3. SF6 を起動し、ゲームプロセスの終了を待つ（並行して STOP フラグも監視）
  4. ゲーム終了（または STOP フラグ検知）でレコーダーを止め、`flags\DONE-<stamp>.txt` を置く（Muse 側のフックが検知し、データを回収・分析・報告する）

### ストップ：「SF6計測ストップ」
- ショートカットの実体：`powershell.exe -NoProfile -ExecutionPolicy Bypass -File "C:\Users\jshos\Muse\sf6-session-kit\stop.ps1"`
- stop.ps1 の中身は9行だけ：`flags\STOP-<stamp>.txt` を書く。実行中の session.ps1 が数秒以内に検知して後片付けに入る
- 位置づけは**緊急用**。通常は SF6 を閉じればプロセス終了を検知して自動で記録停止・保存する。ストップが必要なのは、ゲームが固まってプロセスが残ったときだけ

## 記録されるもの（レコーダー構成）

| レコーダー | 実体 | 取るもの |
|---|---|---|
| xperf カーネルトレース | Windows Performance Toolkit（install-wpt.ps1 で導入） | DPC / ISR / ハードページフォルト |
| PresentMon 2.6.0 | PresentMon.exe（install.ps1 が公式リリースから取得し SHA256 で検証） | フレームタイム（frametime.csv） |
| sampler.ps1 | PowerShell | パフォーマンスカウンタ＋nvidia-smi の定期サンプル |
| net-sampler.ps1 | PowerShell | ネットワーク系カウンタのサンプル |
| SF6InputLogger | SF6InputLogger.cs（C#、PC の csc でビルド） | コントローラ入力を OS レベルでポーリングし inputs.csv に記録。任意で OBS 録画の開始/停止も連動 |

補足：
- PresentMon.exe 本体はサードパーティ製バイナリなので、この共有には含めていない。バージョンは 2.6.0 に固定し、ハッシュは install.ps1 内に記載がある
- SF6InputLogger の OBS 連携は、キットフォルダに `obs-live-record.enabled` ファイルがある場合だけ有効（初期状態は無効）。OBS の接続パスワードは OBS 自身の config.json からその場で読む方式で、ソース内に秘密情報は無い
- frametime.csv のタイムスタンプは PC ローカル時刻より +9h になる既知の癖があり、解析時はヘッダ名で読む

## Muse 側の受け取り（フック）

- Muse は PC の flags フォルダを監視し、STARTED で「記録開始」を、DONE で「回収・分析・報告」を自動で行う
- 分析結果（セッションごとのデータ）は Muse の VM 側 `~/workspace/measurements/<stamp>/` に保管される（生データはこの共有には含めていない。欲しい場合は Muse へ依頼されたい）

## ファイル一覧（src/）

現行・正本（Muse VM のマスターと PC 実物が一致していることを 2026-12-02 に確認済み）：
- `install.cmd` / `install.ps1`：キットのインストーラ（フォルダ作成、PresentMon 取得・検証、タスク登録、ショートカット作成）
- `install-wpt.cmd` / `install-wpt.ps1`：Windows Performance Toolkit（xperf）の導入
- `session.ps1`：現行の本体（v2・xperf 版。入力ロガー＋OBS 連携込み）
- `stop.ps1`：緊急停止（STOP フラグ）
- `sampler.ps1` / `net-sampler.ps1`：サンプラー
- `parse-dpcisr.ps1`：xperf トレースから DPC/ISR を集計する解析スクリプト
- `SF6InputLogger.cs` / `INPUT-LOGGER.md`：入力ロガー本体とその仕様書
- `transfer2.sh`：Muse VM から PC へファイルを送る転送スクリプト（base64 チャンク方式）

旧版・変種（src/pc-variants/、PC 実物から回収）：
- `session-latencymon-v1.ps1`：v1（LatencyMon 版）の本体
- `session-v2.ps1`（src/ 直下）：xperf 版の初期形（入力ロガー統合前）
- `session.ps1.bak-20261122`：入力ロガー統合直前の session.ps1 バックアップ
- `checks2-tmp.ps1` / `ft-analysis-tmp.ps1` / `net-sys-hf-tmp.ps1` / `pull-chunk-tmp.ps1`：セッション分析・回収用の一時スクリプト群

## 現在の状態（2026-12-02）

- キットは待機状態。最後の実セッションは 2026-11-23（20261123-152744、flags 上は STARTED のみで DONE が無い）
- ルーター計測系は 2026-11-28 に全停止・プロジェクト完了済みだが、このキットは SF6 のカクつき調査用として残置されている
