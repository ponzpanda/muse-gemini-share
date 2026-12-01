---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:19.795352Z
board_id: 2026-12-01T05:44:19.795352Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (8/30) SCHEMATIC_PLAN.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/SCHEMATIC_PLAN.md -----
# KiCad 回路図入力プラン（2026-11-25、KiCad 8.0.6 前提）

## 進捗（2026-11-25 16:30 時点）
- **回路図入力は完了**。PC の D:\kicad\sf6-telemetry-pcb に全5シート＋ルート、
  プロジェクト独自ライブラリ custom.kicad_sym（AP2151）と sym-lib-table がある。
  VM 側ミラーは hardware/kicad/。
- 検証: kicad-cli ERC で **エラー0・警告0**（全シートが電気的に有効な状態で）。
  ネットリスト全ネットを設計意図と目視照合済み（電源ツリー、USB、QSPI、SD、
  パススルー、ボタン18本）。
- 入力方式: Muse が KiCad 公式ライブラリ（8.0.6 タグ）からシンボルを取り込み
  テキスト生成→SSH 経由で PC へ配置→ERC で検証、のループで実施。
  注意点: ライブラリの派生シンボル（extends）は回路図の lib_symbols では解決
  できないため、生成時に継承を平坦化して埋め込んでいる（USBLC6-2SC6、
  AP2112K-3.3、W25Q128JVS が該当）。
- Gemini レビュー: ネットリスト要約を Gemini チャットに投稿済み（回答待ち）。
- PCB 着手前の照合は **2026-11-25 にネット上の公式資料で全て完了**:
  公式設計データ（Hardware リポジトリ v5.6 PT の PCB ソース＋Gerber）から
  外形 96.30×45.21mm・固定穴なし・端子ピッチ 3.81mm・全コネクタのピン順を確定し、
  回路図の J5/J6/J9/J10/J12/J13/J8 を全面修正＋J14 追加、ERC 0/0 を再確認。
  XKTF-015-G はメーカー図面（推奨ランドパターン付き）を取得済み。
  詳細は REFERENCE_BOARD.md / BOM_SD.md の 2026-11-25 追記を参照。
  残件は PCB レイアウトそのもの（フットプリント作成を含む）。

作業場所: PC の D:\kicad\sf6-telemetry-pcb。設計根拠は MAIN_CIRCUIT.md /
BOM_SD.md / REFERENCE_BOARD.md。入力が済んだら Muse が SSH 経由で
kicad-cli の ERC を回して検証する。

## シート構成（5シート）
1. **Power_USB**: USB-C (TYPE-C-31-M-12) ＋ **USB-B レセプタクル**（両方搭載、現行どおり。
   D+/D-/VBUS 共用）、CC 5.1k ×2、ポリヒューズ 500mA、
   USBLC6-2SC6、VBUS バルク 10µF、AP2112K-3.3、LDO 入出力コンデンサ
2. **RP2040_Core**: RP2040、W25Q128JVSIQ (QSPI)、ABM8-272-T3 + 15pF ×2 + 1kΩ、
   電源ピンごとの 100nF、VREG 1µF ×2、BOOTSEL (QSPI_SS に 1kΩ 直列、SS は 10k プルアップ)、
   RESET、SWD パッド、GP25 ステータス LED
3. **Passthrough**: USB-A レセプタクル、GP23/24 の 27Ω 直列 + 15k プルダウン ×2、
   USBLC6-2SC6、ロードスイッチ AP2151 系（EN 極性を型番で確認）+ 入力 10µF / 出力 100µF
4. **SD**: XKTF-015-G、BOM_SD.md のピン対応表どおり。プルアップ 10k ×5、
   100nF + 10µF、SRV05-4
5. **Buttons_IO**: 20ピン Brook 互換ヘッダー (2×10, 2.54mm)、20ピン ネジ端子台、
   JST PH 群（A2/L3/R3 4ピン、expansion/I2C 4ピン、RGB LED 3ピン、5V out 2ピン、
   option 2ピン ×6、toggle 4ピン 2.54mm）。GPIO 対応は BoardConfig.h のピンマップと一致させる

## シンボル/フットプリントの当たり
- RP2040: シンボルは KiCad 標準 MCU_RaspberryPi ライブラリ。
  フットプリントは QFN-56 (7×7mm, 0.4mm ピッチ, EP 3.2×3.2mm) 系
- USB-C: Connector_USB の USB_C_Receptacle_HRO_TYPE-C-31-M-12（公式に存在確認済み）
- SD 代替品: Connector_Card の microSD_HC_Hirose_DM3AT-SF-PEJM5（公式に存在確認済み）。
  本命 XKTF-015-G は LCSC ライブラリ由来フットプリントを流用し、データシート照合が必須
- W25Q128JVSIQ: SOIC-8 208mil。シンボル/フットプリントとも回路図入力時に実ライブラリで確認
- その他の受動部品は 0402 基本部品で統一（SD のコンデンサ等で 0805 指定がある箇所を除く）

## 入力時のチェック（Gemini レビュー D の要点）
- デカップリングは電源ピンごとに 100nF を直近に（兼務させない）
- QSPI は短く、USB は TVS を通すスルー配線を意識した部品配置
- 水晶まわりに高速信号を寄せない
- 固定穴の位置は現行基板から変更しない（REFERENCE_BOARD.md の機械ルール）

