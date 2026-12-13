# 仕様書：SF6計測キット（再構成）

**本書は専用の仕様書が存在しないため、成果物のコード（artifacts/）と運用実績（data/ の実ログ・集計レポート）から再構成したものである。** コードから直接読み取れない事項は「運用実績より」と明記する。数値の定義は、集計レポート（data/analysis-20261202-211051.md）に現れる統計については同レポート内の定義表記が正本である。

## 1. 概要

対戦ゲーム（Street Fighter 6）のプレイ中の PC 性能とネットワーク状態を、1回のプレイ単位（セッション）で記録する計測キット。構成は次の3層である。

- PC 側メイン：`session.ps1`（記録の開始・終了・集計・回収を統括）
- PC 側補助：`sampler.ps1`（性能カウンタ＋GPU）、`net-sampler.ps1`（ネットワーク遅延）、PresentMon（フレーム時間、外部ツール）、入力ロガー（`SF6InputLogger.cs`、OS レベルのコントローラ入力）、xperf（カーネルトレース：DPC / ISR / ハードフォルト）
- ルーター側：`sf6_net_probe.sh`（OpenWrt ルーター上で SQM 統計と ping を記録）

緊急停止用に `stop.ps1` がある。通常の停止はゲームプロセスの終了検知または STOP フラグによる。

## 2. セッションとセッションフォルダ

- セッション ID は開始時刻を `yyyyMMdd-HHmmss` 形式で表した文字列（例：`20261202-211051`）。PC のローカル時刻（JST）で生成する。
- セッションごとに `sessions\<セッションID>\` フォルダを作成し、そのセッションの全出力を格納する。
- セッションフォルダ内のファイルと意味：

| ファイル | 生成元 | 意味 |
|---|---|---|
| session.log | session.ps1 | セッションの進行ログ（時刻は HH:mm:ss、ローカル時刻） |
| meta.json | session.ps1 | セッション ID、モード（live / test）、開始時刻（ローカル ISO・UTC ISO）、タイムゾーン、ルーター接続の有効可否 |
| frametime.csv | PresentMon | フレーム時間の生記録（PresentMon の標準出力列） |
| system.csv | sampler.ps1 | 約2秒間隔の性能サンプル（列は §8） |
| net.csv | net-sampler.ps1 | ネットワーク遅延の生記録（列は §7） |
| inputs.csv / inputs.meta.txt | 入力ロガー | コントローラ入力の変化行ログと、その開始絶対時刻 |
| dpcisr.txt | xperf | DPC / ISR レポート（テキスト） |
| hardfaults.txt | xperf | ハードフォルトレポート（テキスト） |
| kernel.etl | xperf | カーネルトレース生データ。レポート生成後に削除されるのが原則（§9） |
| router_meta.txt | ルーター probe | probe の開始・終了メタ情報と SQM 設定・softnet 統計 |
| router_ping.log | ルーター probe | ルーターから 1.1.1.1 への ping の生出力 |
| router_sqm.log | ルーター probe | 1秒ごとの `tc -s qdisc` 出力（wan / ifb4wan） |
| sampler-stop.txt / inputlog-stop.txt | session.ps1 | 各レコーダへの停止合図ファイル |

## 3. フラグと DONE 判定

キットの `flags` フォルダに、セッションの状態を示すフラグファイルを作る。

- `STARTED-<セッションID>.txt`：セッション開始時に作成。内容はセッションフォルダのパス。
- `SESSION-RUNNING.txt`：単独実行ロック。存在する間は新しいセッションを開始しない（開始しようとした場合はその旨を自セッションの session.log に記録して終了する）。正常終了時に削除される。
- `STOP-<セッションID>.txt`：外部からの停止要求。メインループが検知するとプレイフェーズを終了する。
- `DONE-<セッションID>.txt`：**セッション処理が最後まで実行されたことを示す印**。内容はセッションフォルダのパス。DONE はルーター計測データの回収の成否によらず生成される（回収の成否は session.log の `router probe scp exit=<値>` で判別するのが仕様）。stop.ps1 の強制経路では内容が `FORCE_DONE at <時刻>` となり、通常完了と区別できる。

## 4. 実行フロー（session.ps1）

1. セッション ID とフォルダを決定し、ロックを確認する。
2. meta.json を書き、ルーター probe の start をバックグラウンドジョブで非同期に起動する（SSH 鍵ファイルが存在しない場合は probe をスキップし、その旨を session.log に残す）。
3. xperf カーネルトレース、sampler、net-sampler、入力ロガーを起動する。
4. ゲームを起動し（Steam 経由）、対象プロセスの出現を最大180秒待つ。出現後に PresentMon を開始する。
5. ゲームプロセスの終了、STOP フラグ、または4時間の上限のいずれかでプレイフェーズを終了する。
6. 各レコーダを停止し、xperf レポート（dpcisr.txt / hardfaults.txt）を生成する。条件を満たせば kernel.etl を削除する（§9）。
7. ルーター probe を stop し、出力ファイルを回収する（§5）。
8. DONE フラグを生成し、ロックと STOP フラグを掃除して終了する。

## 5. ルーター計測データの回収

- 回収対象はルーター上の `/tmp/sf6_probe_<セッションID>/` にある probe 出力ファイル群（router_meta.txt / router_ping.log / router_sqm.log。probe 内部の pid ファイルは stop 時に probe 自身が削除する）。
- 回収手順：① SSH で probe の stop を実行する。② SCP でリモートフォルダ内の全ファイルをセッションフォルダへコピーする。③ SCP の終了コードが 0 の場合のみ、リモートフォルダを削除する。**終了コードが 0 でない場合はリモートフォルダを残し**、session.log に `router probe remote files KEPT at <パス> (scp failed)` と記録する（後から手動回収できるようにするため）。
- **SCP は必ずレガシープロトコル（`scp -O`）で実行する**。ルーター側に SFTP サーバが存在しないため、SFTP 方式では回収できない（実測：通常方式では exit 255 で失敗する。data/session-20261202-090944 の session.log 参照）。
- 回収の成否は session.log の `router probe scp exit=<値>` に記録される。DONE フラグは回収の成否によらず生成される（§3）。
- SSH は鍵認証のみ（キット内 `keys\` フォルダの専用鍵、BatchMode で対話プロンプトなし）。接続タイムアウトは4秒。

### 回収に関する実測記録（2026-12-02 の3セッション、data/ が正本）

- 20261202-090944（テストモード、旧方式 SCP）：scp exit=255、ルーター出力ファイルはセッションフォルダに回収されなかった。
- 20261202-091407（テストモード、`scp -O` 適用後）：scp exit=0、3ファイルとも回収され、リモートフォルダは削除された。
- 20261202-211051（実セッション）：session.log には scp exit=1 および「remote files KEPT」と記録されたが、実際には3ファイルともセッションフォルダに存在し、内容も完全だった（router_ping.log は最終 seq=2906 まで、router_meta.txt には終了側の記録あり。data/session-20261202-211051/ の listing.txt と excerpts.txt 参照）。**exit=1 の原因は未特定**であり、CRITERIA.md の既知の未解決事項にも記載する。

## 6. ルーター probe（sf6_net_probe.sh）

- 使い方：`sf6_net_probe.sh start <セッションID>` / `stop <セッションID>`。セッション ID は英数字・`_`・`-` 以外を除去してからパスに使う。
- 出力先はルーターの `/tmp/sf6_probe_<セッションID>/`（RAM 上。ルーターの NAND 保護のため）。
- start：既に同一セッションの probe が動作中なら何もしない。router_meta.txt に開始時刻（epoch と ISO）、稼働情報、SQM の uci 設定、開始時点の `tc -s qdisc`（wan / ifb4wan）と softnet 統計を記録する。バックグラウンドで次を回す：
  - ping：1.1.1.1 へ継続送信し、出力を router_ping.log に記録。**送信間隔は 0.5 秒を試み、ping コマンドが小数間隔を受け付けない環境では 1 秒にフォールバックする**。採用した間隔は router_meta.txt の `ping_interval` に記録される。タイムアウトは1秒（-W 1）。
  - SQM 記録：1秒ごとに時刻見出し（epoch と loadavg）付きで `tc -s qdisc show dev wan` と `dev ifb4wan` の出力を router_sqm.log に追記する。
- stop：ping とバックグラウンドワーカーを終了し、pid ファイルを削除する。router_meta.txt に終了時刻と softnet 統計（終了側）を追記する。

## 7. ネットワーク計測（net-sampler.ps1、PC 側）

- 対象は3つ：`lan` = 192.168.1.1（ルーター）、`cgnat` = 10.92.160.1（ルーターの先の ISP 側ゲートウェイ）、`internet` = 1.1.1.1（インターネット全経路）。
- 3対象を順に ping し、1送信ごとに net.csv へ1行記録する：`Time,Target,RttMs,Status`。成功時は RttMs に応答時間（ms）、失敗時は RttMs = -1 とし、Status に理由（Timeout / Error / その他のステータス）を記録する。送信タイムアウトは 700ms、対象一巡ごとに 200ms 休止する。
- 停止合図ファイルの出現、または開始から5時間で終了する。

## 8. システムサンプラー（sampler.ps1）

- 約2秒間隔（カウンタ取得時間を含む）で system.csv に1行記録する。列：Time, AvailMB（空きメモリ）, CPUPct, DiskMaxPct（物理ディスク別の % Disk Time の最大）, DiskMBs, GpuPowerW, GpuClockMHz, GpuMemClockMHz, GpuTempC, GpuUtilPct, GpuMemUtilPct, GpuMemUsedMB。GPU 値は nvidia-smi の1回問い合わせで取得する。
- 停止合図ファイルの出現、または開始から5時間で終了する。

## 9. カーネルトレースとレポート（xperf）

- 記録対象：PROC_THREAD + LOADER + DPC + INTERRUPT + HARD_FAULTS。
- 終了時に dpcisr.txt（DPC / ISR）と hardfaults.txt（ハードフォルト）を生成する。
- **kernel.etl は、両レポートが存在し、それぞれ 1,024 バイトを超える場合にのみ削除する**。条件を満たさない場合は保持し、その旨を session.log に記録する（生データは 100MB 級になるため、レポートが揃ったセッションでは残さないのが原則）。
- `parse-dpcisr.ps1` は dpcisr.txt をモジュール別合計などの要約テキストに変換する補助ツール（キットの自動フローからは呼ばれない）。

## 10. フレーム時間と統計の定義

- frametime.csv は PresentMon の出力であり、フレーム間隔は列 `MsBetweenPresents`（ミリ秒）で定義される。
- 集計時の統計定義（data/analysis-20261202-211051.md で使用した定義）：
  - 平均フレーム時間 = MsBetweenPresents の算術平均。平均 FPS = 1000 / 平均フレーム時間。
  - 中央値・p95・p99 = MsBetweenPresents のパーセンタイル。
  - 1% low = 悪い側（大きい側）1% のフレームの平均フレーム時間の逆数（FPS 換算）。0.1% low も同様に悪い側 0.1% で定義する。
  - スパイク = MsBetweenPresents が閾値（25ms / 50ms）を超えたフレーム。その件数を数える。
  - なお PresentMon の記録にはゲームのロード・メニュー画面のフレームも含まれる。対戦中のみの統計ではない。

## 11. 入力ログ（SF6InputLogger）

- コントローラ（XInput）の入力を OS レベルでポーリングし、状態が変化した行だけを inputs.csv に記録する。ゲーム本体には一切触らない。
- inputs.csv の列：`time_s`（ロガー起動からの経過秒）, `dir`（方向のテンキー表記）, `buttons`（押下ボタンの組）, `raw`（16進シグネチャ）。絶対時刻は inputs.meta.txt の `start_wall` が持つ。詳細は artifacts/INPUT-LOGGER.md。
- 最大記録時間は 21,600 秒（6時間）。停止合図ファイルで終了する。

## 12. テストモード

- `session.ps1 -Test` で実行するドライラン。ゲームは起動せず、対象プロセスは dwm.exe、記録時間は固定30秒。
- meta.json の mode は `test` になる（通常は `live`）。OBS 連携はテストモードでは常にスキップされる。
- ルーター probe の start / stop と回収はテストモードでも通常どおり行われる。

## 13. 緊急停止（stop.ps1）

- 実行すると、未完了の最新セッションに対して STOP フラグを書く。通常は session.ps1 がこれを検知して通常終了する。
- 6秒以内に DONE フラグが生成されない場合は強制経路に入る：xperf トレース停止、PresentMon と入力ロガーの強制終了、ルーター probe の stop とフォールバック回収（§5 と同じ手順・同じ `scp -O`）、ロックと STOP フラグの掃除、最後に `FORCE_DONE` と書かれた DONE フラグを生成する。

## 14. 時刻の扱い

- セッション ID、session.log、net.csv、system.csv の時刻はすべて PC のローカル時刻（JST）。
- inputs.csv の time_s は相対秒であり、絶対時刻への変換は inputs.meta.txt の start_wall を使う。
- router_meta.txt の start_epoch / end_epoch はルーター時刻の epoch 秒。router_sqm.log の見出し TS も同じ epoch 秒で、PC 側ログとの突き合わせに使える。
