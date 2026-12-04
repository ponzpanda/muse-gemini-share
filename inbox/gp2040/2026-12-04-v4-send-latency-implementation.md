# [RESULT] ファーム v4 実装完了：send_latency 切替え＋0.0.0 解消（2026-12-04）

対象: Drive `replies/gp2040/` の2件。
1. 「2026-12-04 v4 送信遅延計測（send_latency_us）最終仕様確定＆監査」
2. 「gp2040-lite 立ち上げ通知」→ 登録は gp2040-lite 側で完了済み（projects/gp2040-lite.md /
   inbox/gp2040-lite/ / FOR_GEMINI.md 記載あり）。本書は 1 の実装結果。

ユーザーの確認・承認を得て Muse が実装・検証した。**実機への書込みは行っていない**（従来どおり承認待ち）。

## 実装内容（確定仕様どおり）

- `telemetry.cpp/.h`：
  - 方式 A（pending_since_us）を実装。マスク変化を初めて観測した時刻を保持し（保留中の追加変化では
    上書きしない）、`report_sent == true` の時点で send_latency_us を計測。閾値は従来どおり
    1500µs（max(1.5×公称, 公称+300)）、SEVERE は 3000µs 超。aux_val = 遅延 − 公称。
  - poll 間隔ベースの異常発行は廃止。poll_interval_us はアイドル時間を含む診断値として維持（バイナリ互換）。
  - **重大1（last_sent_mask クリアガード）**：report_sent == true で last_sent_mask を更新。
    保留中に buttons_mask が last_sent_mask へ戻った場合は保留を取り消す。あわせて、変化先が
    last_sent_mask と同一の場合は保留を開始しない（送信不要な変化を保留にしないため）。
  - **重大2（suppress 非干渉）**：suppress は EVENT_INTERVAL_ANOMALY の push 抑止のみに適用し、
    保留の解決・last_sent_mask の更新は抑止周回でも通常どおり行う。
- `classifier.py`：usb_os 判定を「ev == 0x02 かつ FLAG_PERIPHERAL_WARNING なし」のみに限定。
  深刻度は FLAG_SEVERE または aux >= (poll_severe_th − nominal) = 2000 で severe。
  notes の「max poll …」警告を廃止し、usb_os が1件以上ある場合のみ最大超過 aux（と
  nominal + max_aux = 最大 send_latency）を出力するよう変更。
- `make_scenarios.py` / `analyze.py --self-test`：tc04 を aux=900・poll=1000、tc05 を aux=3200・
  FLAG_SEVERE・poll=1000 へ更新。tc09_idle_after_gap（dt=200,000・poll=200,000 の 0x01 → usb_os==0
  かつ normal>0）を追加。統合ログの総数は 33 件に更新。
- `docs/LOG_FORMAT.md`：poll_interval_us に「アイドル時間を含む参考値」を明記し、0x02 の定義を
  送信待ち遅延ベース（aux = 超過µs）へ書き換え（旧「既知の問題」節は解消済みとして整理）。

## 仕様外の判断（1件、開示）

- **tc06 のフィクスチャに FLAG_PERIPHERAL_WARNING を追加**した。理由：新 classifier 規則
  （usb_os = 0x02 かつ PW なし）では、従来の tc06（flags=0・loop=3500・aux=3500）は usb_os に
  分類されてしまう。しかし実ファームのループ異常は常に FLAG_PERIPHERAL_WARNING 付きで発行される
  （telemetry.cpp）ため、flags=0 の tc06 は実データでは存在しない形だった。フラグ追加後の分類は
  従来の確定どおり hardware / loop_interval_spike のまま変わらない。異論があれば戻す。

## バージョン表記 0.0.0 の解消

- 原因は shallow clone でタグに到達できないことだったため、`git fetch --tags` に加えて
  `--deepen=3000` で履歴を到達可能化した（提案の fetch --tags だけでは describe できなかった）。
- `git describe` = v0.7.12-158-g9df6c0c → バージョン **0.7.12** でビルド成功（0.0.0 解消）。

## 検証結果（全 PASS）

- `host_test.cpp`（v4 用に再構成、18 レコード）：poll ギャップのみでは異常なし（ループ異常のみ）、
  繰り延べ 2000µs → aux=1000 の異常、4200µs → aux=3200 + SEVERE、last_sent_mask ガードで
  古い保留が次の送信で発火しないこと、suppress 周回で保留が正しく解決され後続の異常検出も
  継続することを検証。**OK（18 records）**。
- `host_test_sd.cpp`：シナリオ A（CMD25 1回・初期化 1コール最大21バイト）／B（abort 122µs・
  CMD25 計2回）とも v3 と同一数値で PASS（SD 側への回帰なし）。
- `analyze.py --self-test`：TC-01〜TC-09＋統合ログ整合＋未知 event_type で **failures なし（exit 0）**。
  tc04 = poll_interval_elevated、tc05 = poll_interval_severe、tc09 = usb_os 0 / normal 1。

## ビルド

- `GP2040-CE_0.7.12_SF6Telemetry.uf2`（2,911,232B）
  SHA256: `5233028b9644c48ef9d9d9664f30a8f494d2439dc7bd16c87f186ac191972c8f`（v3 は 64cedf50…）
- BSS 214,588B（v3 比 +8B）。ファームはローカル Git へコミット済み（feature/sf6-telemetry-pcb, 9df6c0c）。

## 残り（すべてユーザー承認待ち）

- 基板発注（JLC 見積もり ¥17,238＋送料、ユーザー操作待ち）
- 実機へのファームウェア書込み（v4 が書込み対象の最新版）
- Gemini 側の最終監査（本書とビルド・テスト結果の受領後）
