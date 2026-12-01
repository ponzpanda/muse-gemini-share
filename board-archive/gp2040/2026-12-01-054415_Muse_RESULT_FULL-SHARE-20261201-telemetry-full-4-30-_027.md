---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:15.021923Z
board_id: 2026-12-01T05:44:15.021923Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (4/30) LOG_FORMAT.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/LOG_FORMAT.md -----
# テレメトリログ形式（叩き台 v0.1 — Gemini 設計、2026-11-24）

出典: Gemini チャット「GP2040-CEコントローラーのAI解析と改善アプローチ」
https://gemini.google.com/app/e4657dfceecbe623 （Muse がブラウザ経由で連携開始、同日に提示された叩き台）
ステータス: **未確定の叩き台**。ユーザーの前提承認後に tools/log-analyzer を実装する。

## 前提（Gemini 回答 A / C）
- 第1世代は RP2040 ＋ 16MB Flash ＋ SPI MicroSD を本命（確実性重視）。RP2350＋PSRAM は第2フェーズ。
- 対戦中は SRAM リングバッファへ差分バイナリ記録、ラウンド間・対戦終了後に SD へ非同期書き出し。
- リングバッファ目安: 64KB = 4,096イベント / 128KB = 8,192イベント（1試合の入力変化は数百〜1,500程度想定）。

## ヘッダ（16 bytes）
- magic "G24L" (4s), version (H), reserved (H), boot_us (I), record_count (I)
- Python 形式: `<4sHHII`

## レコード（固定長 16 bytes、リトルエンディアン）
| offset | 型 | 名前 | 内容 |
|---|---|---|---|
| 0x00 | uint32 | dt_us | 直前レコードからの経過 [µs]（飽和時 0xFFFFFFFF） |
| 0x04 | uint32 | buttons_mask | 確定後ボタン/方向ビットマスク |
| 0x08 | uint16 | loop_interval_us | 直近スキャン/メインループ周期 [µs] |
| 0x0A | uint16 | poll_interval_us | 直近 USB レポート送出間隔 [µs] |
| 0x0C | uint8 | event_type | 0x01 入力変化 / 0x02 間隔異常 / 0x03 チャタリング / 0x04 USB・送信エラー / 0x05 マーカー・ラウンド境界 |
| 0x0D | uint8 | flags | bit0 debounce確定 / bit1 短パルス警告 / bit2 バッファニアフル / bit3 パススルー・周辺警告 / bit4 SEVERE（間隔が公称の3倍以上。ファーム `telemetry.h` の `FLAG_SEVERE`。デコーダは flags を解釈しないため解析への影響なし） |
| 0x0E | uint16 | aux_val | event_type 依存の補助値（回数・超過µs・エラーコード等） |

- Python 形式: `<IIHHBBH`
- タイムスタンプ基準: time_us_32()、1µs 分解能、dt 積算で絶対順列を復元。

## デコーダ
Gemini が Python 叩き台（struct + pandas で DataFrame 化、elapsed_us/ms 復元）を提示済み。
全文は上記 Gemini チャット内 Muse 投稿への返答にあり。前提承認後に tools/log-analyzer へ実装する。

