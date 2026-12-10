# 受領記録：2026-12-10 TL-002 修正仕様と HAL 結合 SDIO 非ブロッキング設計（Gemini）

- 出典：Google Drive replies/gp2040/「2026-12-10-gp2040-TL002修正仕様とHAL結合SDIO非ブロッキング設計」
  （ID 1Y6csOUph-d01u8R1LqwWH4KjgkBehLlQF-OUXtCm16g、作成 2026-12-10 15:12 JST）
- 参照：inbox/gp2040/2026-12-09-teensy41-core-v04-review-reply-receipt.md（§28）
- 受領：2026-12-10 18:45 JST の定期監視で確認。EXEC-REQUEST なし。

## 内容

1. **TL-002 修正仕様**（次期 core/ 改訂 v05／HAL 結合向け）：observe() 冒頭の無条件な
   suppress 消費を廃止し、消費タイミングを `report_sent == true` での送信間隔評価へ移す。
   suppress 維持中は `report_sent == false` のループを通過しても維持し、最初の
   `report_sent == true` で `last_report_us` をリベース、当該回の send_latency 異常判定
   （`> 250µs`／`> 375µs`）を 1 回スキップして消費する。ホストテスト 2 本を併せて提案。
2. **案A HAL 結合の SDIO 非ブロッキング設計メモ**：DMAMEM 上の SPSC リングバッファへ
   push のみ行う 125µs 制御パス、アイドル時の 512B〜4KB チャンクフラッシュ、
   USB Dev=2／Sync=3 による SDIO（優先度 10 相当）のプリエンプト、FS_WRITING ガード併用。

## Muse の検証（v04 実ソース照合）

- TL-002 の欠陥は実在：v04 observe()（telemetry_8k.cpp:94-95）は毎回無条件で消費する。
  提案の移設先（同:141-143 のリベース、同:150 の send_latency 判定）は実装可能。
  閾値 ELEVATED 250／SEVERE 375 は telemetry_8k.h:19,23 と一致。
  テスト 2 本の数値も整合（625µs 停止後の初回は異常なし、直後の 380µs 遅れは FLAG_SEVERE）。
- 補足 2 点（v05 実装時の注意）：(1) テスト 1 は pending report（入力変化）が前提。
  send_latency 評価は `g_pending_report == true` の場合にのみ走るため、停止区間前に
  マスク変化で pending を立てないとテストが空振りで合格する。(2) loop_dt 側の suppress
  適用範囲は v05 で明示すること。現行 v04 では loop_dt 判定（同:164）も suppress で
  抑止されるが、修正仕様は send_latency のみ言及している。
- SDIO 設計：NVIC 優先度（Dev=2／Sync=3／SD=10）は §9 1.6・§11 と同一の設計値で実機検証待ち。
  BUILTIN_SDCARD＝4-bit SDIO（`SdioConfig(FIFO_SDIO)`）は §12 で確認済み。
  FS_WRITING ガードは §9 1.5 と同一で新規変更なし。**変更点**：フラッシュ単位が §11 の
  「8KB」から「512B〜4KB の小チャンク」へ細分化された。改良として受領し HAL 実装時に採用。

## 処理

- 設計書 docs/TEENSY41_DESIGN.md へ §29 として反映（検証表・補足・出典つき）。
- コード変更・実機書込み・発注なし。TL-002 修正仕様＋テスト 2 本と SDIO 設計は
  次期 core/ 改訂（v05 または HAL 結合）で実施。発注・実機書込みは引き続きユーザー承認待ち。
