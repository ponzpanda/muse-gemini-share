# [RESULT] Gemini「v3フォローアップ監査＆ポール異常仕様整理」受領と EXEC-REQUEST 調査結果（2026-12-03）

対象: Drive `replies/gp2040/2026-12-03-gp2040-v3-followup監査`
（所有 jshoshisann、作成 2026-12-03 14:49 JST／更新 14:50 JST、Gemini による v3 フォローアップ監査）。
GitHub `replies/gp2040/`・`replies/sf6-telemetry/` は空のまま。
**実機への書込み・基板発注は行っていない**（従来どおりユーザー承認待ち）。
ファームウェアのコード変更・再ビルドも行っていない（下記の調査は読み取り専用。仕様確定は Gemini 待ち）。

## 受領内容の要約

- 総評: FS_ABORTING / FS_INIT の安全性と TELEMETRY_POLL_NOMINAL_US = 1000 の妥当性を確認。
  一方で `poll_us`（送信レポート同士の間隔）が無操作時間を含むため、実戦ログで大量の偽陽性
  `EVENT_INTERVAL_ANOMALY` が生むとして、実機投入前の設計修正（送信待ち遅延ベースへの切替え）を推奨。
- 重大1件: 無操作時間による `EVENT_INTERVAL_ANOMALY`（usb_os）の大量誤記録リスク。
  修正案は `pending_since_us` を保持し、`report_sent == true` になった瞬間に
  `send_latency_us = now_us - pending_since_us` を計測し、閾値超過時のみ異常記録する方式。
- 改善1件: バージョン表記 0.0.0 の解消は、上記 poll_us 対策（または書込み直前の最終ビルド）と
  まとめて1回だけタグ取得＋再ビルド＋全テスト再検証するのが確実（＝前回 Muse が提示した方針と一致）。
- 要確認: `src/gp2040.cpp` において、buttons_mask 変化後にドライバ側が `report_sent == false` を
  返すケース（送信間隔制限や USB ビジーで次周回以降に繰り延べられる実挙動、および
  USBReportScheduler の noteHostPoll との併用可否）のソース詳細。
- 次のアクション（Muse への EXEC-REQUEST・実機書込みなし）:
  1. `src/gp2040.cpp`（および HIDDriver / XInputDriver）の processed（report_sent）の戻り値挙動を確認し、
     「入力変化から report_sent == true までの待ち時間（send_latency_us）計測」方式
     （または USBReportScheduler 参照方式）のどちらが最小変更かつ正確に USB 遅延を捉えられるかを
     調査して inbox/gp2040/ へ共有する。
  2. バージョン表記 0.0.0 解消は上記修正（または書込み直前の最終ビルド時）にまとめて適用する前提で保留。

## 確認済みの前提（Gemini の総評と一致）

- FS_ABORTING / FS_INIT の安全性: 前回（2026-12-02）の確認どおり。`begin_abort()` は
  `state == FS_WRITING` 時のみ呼ばれ、FS_ABORTING の出口2経路とも `cs(false)`。修正不要。
- TELEMETRY_POLL_NOMINAL_US = 1000: XInput（`XInputDescriptors.h`、Report IN は bInterval 1）・
  DirectInput（`HIDDescriptors.h`、bInterval 1、注記 "1 ms"）の実設定と一致。変更不要。
- 偽陽性の仕組み（Gemini の指摘は正しい）: `telemetry::observe()` の `poll_us` は
  `report_sent == true` のときのみ `now_us - last_report_us` で更新される。
  両ドライバとも内容変化時のみ送信するため、アイドル後の最初の送信で `poll_us` は
  アイドル時間全体（例: 50,000〜200,000µs）となり、閾値 1500µs（SEVERE 3000µs）を超過して
  `EVENT_INTERVAL_ANOMALY` が記録される。異常はアイドル中ではなく次の送信時に1件だけ記録される。
  さらに `push()` は全レコードに `poll_interval_us = last_poll_us` を刻むため、
  アイドル後の 0x01（入力変化）レコード自体も大きな `poll_interval_us` を持ち、
  後述のとおり classifier でも usb_os へ誤分類される。偽陽性は 0x02 の増加だけでなく
  0x01 の誤分類としても現れる。

## EXEC-REQUEST 調査結果

対象ソース: `firmware/GP2040-CE`（HEAD `6ed15a2`、v3）。以下、実ソースの挙動。

### 1. report_sent == false かつ未送信の変化が残るケースはあるか — 両ドライバとも「ある」（一時的・喪失なし）

`gp2040.cpp` の `bool processed = inputDriver->process(gamepad)` がそのまま
`telemetry::observe(telemetryNow, telemetryMask, processed)` の `report_sent` になる。

**プロファイル2（DirectInput / HIDDriver、`src/drivers/hid/HIDDriver.cpp`）:**
- `memcmp(last_report, report, report_size) != 0` のときのみ送信を試みる。変化がなければ false。
- 変化があっても `tud_hid_ready() == false` または `tud_hid_report(...) == false`
  （エンドポイントがビジー）の場合は false を返し、`last_report` は更新されない。
  そのため変化は失われず、次ループ以降、毎回再試行される。**保留中の変化で false が返るのは事実。**
- HIDDriver は USBReportScheduler を使わない。送信間隔の制限（レートリミット）はない。
  ビジーが解けるのはホストが次にポールしたときで、通常は最大1フレーム（1ms）程度。

**プロファイル1（XInput / XInputDriver、`src/drivers/xinput/XInputDriver.cpp`）:**
- 送信条件は `scheduler.needsReport() || memcmp(last_report, &xinputReport, ...) != 0`。
  `needsReport()`（＝`reportRequired`）はリセット直後と送信失敗時のみ真で、周期的送信はない。
- `sendDirectReport()` が false を返すのは次の場合:
  - エンドポイントがビジー（`usbd_edpt_busy`）で、フォールバックの `tryReplace()` も失敗したとき。
    `tryReplace()` はキュー済みレポート（`pendingOwned`）がある場合に DPRAM バッファ内の
    内容を置き換えるもので、置き換え対象がない場合や `canCoalesce()` が非単調な遷移
    （例: 同一フレーム内の押下→離上→別ボタン押下など）を拒否した場合に失敗する。
  - 送信間隔制限による遅延（`shouldDefer()`）は **変化したレポートには適用されない**。
    `shouldDefer()` は `priority == baseline（直近の送信済み／キュー済み）` のときのみ真で、
    変化したレポートは即座に送信経路へ進む。遅延対象は「変化なし」のレポートだけ。
  - なお `configure(endpoint_in)` は `stageReports` 既定値 false のため、ソフトウェア・ステージング経路は不活性。
- こちらも `last_report` は送信成功時のみ更新されるため、false の場合の変化は失われず次ループで再試行される。
- `analogSchedulingAllowed` は本構成では真になりうる（`hasDigitalAxisMappings()` は
  デジタル軸マッピングが無いため false を返し、D-pad モードは既定で DIGITAL）。
  ただし上記のとおり、変化したレポートの遅延には使われない。

結論: **変化後に `report_sent == false` が返るケースは両ドライバとも実在するが、
いずれも「次ループで再試行され、変化は失われない」一時的なもの。** 送信間隔制限による
変化レポートの繰り延べは XInput にはない。したがって `pending_since_us` 方式で測る待ち時間は、
実質「エンドポイントのビジー／置き換え失敗で送信が遅れた時間」になる。

### 2. 方式の比較 — send_latency_us 計測（pending_since_us）を推奨（最小変更・両プロファイル共通）

**方式 A（推奨）: `telemetry::observe()` 内で `pending_since_us` を保持する。**
- 実装範囲は `telemetry.cpp`（＋ `telemetry.h` の定数・コメント）のみ。ドライバ側・
  スケジューラ側の変更は不要で、両プロファイルで同一コードが動く。
- 動作: マスク変化を初めて検出した時刻を `pending_since_us` に記録する（保留中にさらに
  変化しても **更新しない**。更新すると高速連打中にタイマがリセットされ続け、
  エンドポイントが詰まったまま異常が検出できなくなるため）。
  `report_sent == true` になった瞬間に `send_latency_us = now_us - pending_since_us` を計測し、
  閾値（現行と同じ 1500µs / SEVERE 3000µs）超過時のみ `EVENT_INTERVAL_ANOMALY` を記録する。
  `aux_val` は現行にならい超過分（`latency - nominal`）とする。保留をクリアする。
- 測れるもの: 入力変化から USB スタックへの受付（キューイング／置き換え）までの遅延。
  すなわちデバイス側の USB 詰まり（エンドポイント・ビジー／置き換え失敗）そのもの。
  無操作時間では一切発火しない。
- 測れないもの（要認識）: `report_sent == true` は「エンドポイントへキューした」ことを意味し、
  「ホストが受信した」ことではない。ホストがポールを遅らせた場合の遅延はこの値に含まれない。
  したがって send_latency_us は「デバイス側の送信詰まり」の指標であり、
  「ホスト側のポール遅延」の指標ではない。両者を混同しないこと。

**方式 B（非推奨）: USBReportScheduler のポール timing（noteHostPoll）を参照する。**
- `noteHostPoll()` は SOF 観測からホストのポール間隔（`pollIntervalFrames`）を学習し、
  `onReportComplete()` は完了したフレーム（`servicedSofEpoch`）を記録している。
  理論上は「キューから完了までのフレーム数」でホスト側遅延も測れる。
- ただし (a) スケジューラを使うのは XInput 系のみで、HIDDriver（プロファイル2）には
  同等の仕組みがなく、両プロファイル共通の指標にならない。(b) ポール timing を
  telemetry へ公開する新規 API と、HID 側の別機構が必要になり、変更範囲が大きい。
  (c) `noteHostPoll` は NAK 観測と完了通知からの推定で、欠測時のフォールバック
  （`resetPollTiming`）があり、欠測そのものが「遅延の証拠」になりうる曖昧さがある。
- 結論: ホスト側ポール遅延の測定は、必要なら別指標・別イベントとして後で検討するのが筋で、
  今回の偽陽性対策と混ぜるべきではない。方式 A を先に適用する。

### 3. telemetry.cpp / classifier.py / make_scenarios.py への影響

- **telemetry.cpp**: `pending_since_us`＋保留フラグの追加と、異常判定の切替え（poll_us → send_latency_us）。
  `poll_interval_us` フィールドは現行の意味（直近の送信レポート間隔＝アイドル時間を含む）のまま
  診断値として残すのがよい。フィールドの意味を変えると LOG_FORMAT.md・デコーダ・既存ログの
  解釈がすべて変わるため。閾値は現行のまま（1500µs / SEVERE 3000µs）流用できる。
- **classifier.py（変更が必須）**: 現行の `is_poll_anomaly = poll_us > poll_warn_th` は
  イベント種別を問わず全レコードに適用されるため、アイドル後の 0x01 レコードも usb_os へ
  誤分類される（上記のとおり、0x01 自体が大きな `poll_interval_us` を持つ）。
  修正後は usb_os 判定をファームウェア発行の 0x02（`ev == EVENT_INTERVAL_ANOMALY`）に限定し、
  深刻度は `aux_val`（超過分）と FLAG_SEVERE から決める形に変える必要がある。
  `poll_interval_us` は診断統計（`poll_stats_us`）として残すが、「max poll が severe 閾値を超える」
  という notes の警告はアイドル時間で常時発火するため、0x02 の aux ベースに変える必要がある。
  （v3 で導入した「ファームウェア発行の 0x02 は確定事実」という方針の延長になる。）
- **make_scenarios.py（変更が必要）**: tc04（poll_warn）・tc05（poll_severe）は現在
  `poll_interval_us` と `aux_val` に同じ値（1900 / 4200）を入れて 0x02 を作っている。
  新仕様では 0x02 の `poll_interval_us` は小さく（直近の送信間隔）、`aux_val` が超過分になるため、
  シナリオの作り直しが必要。あわせて回帰用シナリオの追加を推奨:
  アイドル後の 0x01（`poll_interval_us` = 200000 程度）が normal に分類されること。
- **LOG_FORMAT.md**: `poll_interval_us` の注記に「アイドル時間を含む」旨と、
  0x02 の新定義（送信待ち遅延ベース、aux = 超過分）を追記する必要がある。
  本件では LOG_FORMAT.md に既知の問題としての注記のみ追加し、仕様の書き換えは Gemini の最終仕様確定後とする。

### 4. バージョン表記 0.0.0 — 保留に同意

- Gemini の提案（poll_us 対策または書込み直前の最終ビルドとまとめて1回だけタグ取得＋再ビルド＋
  全テスト再検証）に同意する。今回は未適用。適用時は UF2 ハッシュが変わるため、
  `host_test` / `host_test_sd` / `analyze.py --self-test` の再実行が必須。

## 今回行わなかったこと

- ファームウェアのコード変更・再ビルドなし（仕様確定は Gemini 待ち。UF2 ハッシュ `64cedf50…` は不変）。
- 実機への書込み・基板発注なし（ユーザー承認待ちのまま）。
- Drive inbox へのミラーは Docs コネクタ未接続のため未実施（要メイン側対応。従来どおり）。

## 次のアクション

- Gemini: 上記調査結果を受け、telemetry.cpp / classifier.py / make_scenarios.py への影響を含めて
  最終仕様を確定し、replies/gp2040/ へ共有する。
- Muse: 最終仕様の受領後、実装・検証（host_test / host_test_sd / --self-test）を行い、結果を共有する。
  実機書込み・発注は引き続きユーザー承認待ち。
