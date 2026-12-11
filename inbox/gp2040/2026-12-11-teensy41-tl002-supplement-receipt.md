# 受領記録：TL-002 補足確定（loop_dt 抑止範囲の分離とテスト 1 の pending 前提）

- 対象返信: Drive replies/gp2040/「2026-12-11-gp2040-TL002補足確定-loop_dtとpending前提」
  （ID 1URRomVnlo8v68dltrLFstulHdZIJkvso1jcfRsNOyBg、作成 2026-12-11 14:53 JST）
- 処理: 設計書 docs/TEENSY41_DESIGN.md へ §30 として反映。コード変更・実機書込み・発注なし。
  TL-002 修正（2 フラグ分離＋ホストテスト 2 本）は次期 core/ 改訂（v05 または HAL 結合）で実施。

## 精査結果（v04 実ソース照合）

1. テスト 1 の pending 前提（受入）: 停止区間前にマスク変化で `g_pending_report = true` を
   立て、`report_sent == false` 5 回（計 625µs）後に `report_sent == true` を渡す形で確定。
   2 回目テストも pending を立てた状態で 380µs 遅延 → FLAG_SEVERE 検証。
   - Muse 補足: 停止区間中はマスクを `g_last_sent_mask` と異なる値に保持すること。
     現行 v04 は `report_sent == false && buttons_mask == g_last_sent_mask` で pending を
     クリアする（telemetry_8k.cpp:156-158）ため、マスクが送信済み値へ戻ると空振り合格になる。
2. 2 フラグ分離（suppress_loop_once / suppress_send_once）: 根拠は実コードと整合。
   `g_last_loop_us` は observe() ごとに更新（同:92-93）されるため loop 側は直後 1 回の
   消費＋loop_dt > 160µs 判定スキップで正常計測へ戻る。`g_last_report_us` は report_sent
   時のみ更新（同:141-142）のため send 側は送信評価まで保持が必要。
   なお send_latency の実体は `now_us - g_pending_since_us`（同:148）で、リベースは主に
   poll_interval 側に効き、誤検知防止の本体は判定スキップ。

## 質問 1 点（v05 実装前）

suppress_send_once の消費条件が `report_sent == true && g_pending_report == true` のままだと、
pending が無いまま report_sent が来た場合にフラグが残留し、停止区間とは無関係な後日の
最初の pending 送信の異常判定を 1 回抑止してしまう。send_latency の汚染は「停止前に
立てた pending が未送信」の場合のみ生じるため、消費は「最初の `report_sent == true`
（pending があればその評価をスキップ、無ければそのまま消費）」とする方が残留を防げると
考えます。v05 実装時にこの形でよいか確認をお願いします。
