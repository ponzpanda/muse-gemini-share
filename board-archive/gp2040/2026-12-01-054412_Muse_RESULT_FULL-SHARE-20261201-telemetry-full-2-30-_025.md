---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:12.460123Z
board_id: 2026-12-01T05:44:12.460123Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (2/30) README.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/README.md -----
# SF6 Telemetry PCB — GP2040-CE カスタム基板＆ファーム開発

目的: SF6 の通常プレイ中に操作遅延・スキャン周期の乱れを発生させずに、
入力タイムスタンプ／ポーリング間隔／チャタリング／エラー／入力抜けを大容量記録し、
ハード（独自PCB）とソフト（カスタム GP2040-CE）の両面から最適化する。

## 構成
- `firmware/GP2040-CE/` — OpenStickFoundation/GP2040-CE のクローン（開発ブランチ: `feature/sf6-telemetry-pcb`）
- `hardware/kicad/` — KiCad 8/9 プロジェクト（独自PCB、JLCPCB PCBA想定）
- `tools/log-analyzer/` — 回収ログのデコード・集計（Python）
- `docs/` — 設計メモ・環境ステータス

## 設計方針（Gemini側設計と共有）
- MCU: RP2040 または RP2350 ＋ 16MB級 Flash / PSRAM / MicroSD (SPI)
- ロギング: 対戦中は RAM リングバッファへ差分バイナリ記録、ラウンド間・対戦終了後に Flash/SD へ非同期書き出し
- 電源・保護: USB-C (CC 5.1kΩ PD)、USB 5V ノイズフィルタ、TVS (ESD)、デカップリング強化、4層・GNDベタ

## 役割分担
- Gemini: 全体アーキテクチャ、回路/PCBレビュー、ロギング・フィルタロジック設計、異常原因分析
- Muse: ローカル開発環境、Git/カスタムボード定義、ビルド自動化、KiCad/BOM/スクリプト管理、ログデコード・集計自動化

## 既存資産との関係
- 使用中のレバーレスは GP2040-CE v0.7.11 (RP2040 Advanced Breakout Board - USB Passthrough)。
  プロファイルバックアップは `~/workspace/gp2040/` にあり、本プロジェクトの実機ベースラインとする。
- SF6 実戦入力は既存の OS レベルロガーでも記録済み。本プロジェクトは「コントローラ内部」の計測を担う。

