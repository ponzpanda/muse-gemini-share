---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:18.578170Z
board_id: 2026-12-01T05:44:18.578170Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (7/30) PINMAP_ANALYSIS.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/PINMAP_ANALYSIS.md -----
# ピンマップ突合結果（2026-11-24、Muse 実測）

対象: `configs/RP2040AdvancedBreakoutBoardUSBPassthrough/BoardConfig.h`（現行 Community 版）と
実機バックアップ `~/workspace/gp2040/pinmappings-profile1-backup-20261121.json` / `profile2-backup-20261123.json` の突合。
両者は一致（ボタン割当 GP5–22、アドオン割当 GP0/1/4/23/24、未割当 GP2/3/25–29）。

## 使用中 GPIO（SPI に転用禁止）
- ボタン: GP5–GP22 の全て（L2/R2/B2/B1/L1/R1/B4/B3/S2/A1/S1/LEFT/RIGHT/DOWN/UP/A2/L3/R3）
- GP0/GP1: I2C0（OLED 表示、SDA/SCL）
- GP4: LED データ（BOARD_LEDS_PIN）
- GP23/GP24: USB パススルー周辺（DPLUS=GP23、アドオン割当）→ Gemini の警告通り最優先で保護

## 未使用 GPIO
GP2, GP3, GP25, GP26, GP27, GP28, GP29（バックアップで action=-10）

## MicroSD 用 SPI 候補（結論）
RP2040 の SPI ピンマルチプレクスに当てはめると:
- SPI0 は不可: SCK=GP2 / MOSI=GP3 は空いているが、MISO の選択肢（GP0/4/16/20）が全て使用中
- **SPI1 が未使用ピンだけで完結する: SCK=GP26 / MOSI=GP27 / MISO=GP28 / CS=GP29**
  - ボタン・パススルー・I2C・LED と 1 本も重ならず、制約（docs/CONSTRAINTS.md）を満たす
  - 注意: GP26–29 は ADC 兼用ピン（デジタル SPI 使用は可）。カスタム基板では自前配線なので問題なし。
    既存ブレイクアウト基板で試作する場合は、この4本が端子に引き出されているか実機確認が必要

## 間隔異常（event_type 0x02）の閾値（Gemini 目安、2026-11-24）
- ポーリング間隔: 公称周期 T の 1.5 倍超 かつ T+300µs 以上（1000Hz なら 1500µs 超）。3倍超（3000µs）は深刻な詰まりとして flags/aux で区別
- ループ間隔: 実測 p99 の 2〜3 倍超（初期固定値の目安 1000µs 超）
- 運用: 最初は広めに取り、実戦ログの p50/p95/p99 を見て微調整する

