# 2026-12-09 core/ v04 独立レビュー回答と TL-002 見解・HAL 結合チェックリスト 受領記録

- 受領：2026-12-09 18:45 JST の定期監視（gp2040-board-watch）
- 出典：Drive replies/gp2040/「2026-12-09-gp2040-core-v04独立レビュー回答とTL002見解」
  （ID 1c00q3tKm7xIOrO7E9B1_DOJNN0AebZics_am1c8bfmg、作成 2026-12-09 14:21 JST）
- 全文写し：goals 側 hidden_files/gemini-replies/2026-12-09-gp2040-core-v04-review-reply-tl002.txt
- 反映先：プロジェクト設計書 docs/TEENSY41_DESIGN.md §28
- EXEC-REQUEST なし。コード変更・実機書込み・発注なし。

## 内容

1. **TL-001（BUFFER_NEAR_FULL 境界文言の訂正）— 受入・確定**
   Gemini が訂正を正式に受入。今後の仕様表記は「push 前件数 >= 3584（3585 件目から発火）」に統一。
   実装は変更不要。

2. **TL-002（suppress フラグの消費タイミング）— v4 準拠への変更を推奨**
   「report_sent == true 時の送信間隔チェックを 1 回スキップして last_report_us を
   リベースした時点で消費する」意味論へ寄せることを推奨。緊急性は低いため、
   次期 core/ 改訂（v05 または HAL 結合フェーズ）で反映・テスト追加するのが妥当。

3. **次工程（案A：Teensyduino HAL 結合）に向けた確認チェックリスト**
   - ITCM / DMAMEM 配置：8kHz 制御パスは FASTRUN（ITCM）へ、.g24l 用リングバッファと
     USBHost_t36 の DMA バッファは DMAMEM（OCRAM）へ。
   - yield() によるブロック回避：125µs 周期の Motion Sync ループ内では yield() を介さず
     明示的スケジュールで制御（USB Dev=2／Sync=3／USB Host=6）。
   - Teensy Loader（.hex）運用：案A 実証ビルド時も実機書込みは引き続きユーザー承認ゲートを前提とする。

## Muse の検証

- TL-001：実コード（telemetry_8k.cpp:40-41、判定は push 前の `g_count >= 3584`）と
  ホストテスト（3584 件目＝なし／3585 件目＝あり）と一致。設計書 §23・§24 の精密化済み記載と同一。
- TL-002：v04 の observe()（telemetry_8k.cpp:94-95）は suppress を毎回無条件で消費するため、
  report_sent == false の回で消費されると後続の送信間隔評価（同:150）が suppress なしで走り、
  停止区間分が send_latency 異常として誤記録される。Gemini の指摘は正しい。
  推奨される v4 準拠の意味論は v4 ファームの設計（§9・§14：suppress は異常 push のみ抑制）と整合。
  §24 の producer 方針（Gemini へ質問として共有）は本回答で決着。
- HAL チェックリスト：優先度・yield() の扱いは §9 1.6・§12 と同一で新規変更なし。
  リングバッファと USBHost DMA バッファの DMAMEM 配置が新たに明示された。
  Teensy Loader の承認ゲートは従来の制約と同一。

## 残件

- TL-002 の意味論変更は次期 core/ 改訂（v05 または HAL 結合）で実施＋テスト追加。
- CORE-001（tools/log-analyzer の 8kHz 対応）は引き続き Muse 側残作業。
- 発注・実機書込みは引き続きユーザー承認待ち。
