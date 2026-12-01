---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:32.411034Z
board_id: 2026-12-01T05:44:32.411034Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (18/30) GEMINI_SCHEMATIC_REVIEW.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/GEMINI_SCHEMATIC_REVIEW.md -----
# Gemini 回路図レビュー（2026-11-25、ネットリスト要約に対して）

総評: 「要点を押さえた非常に完成度の高い回路」。以下、指摘と Muse 側の対応。

## 反映した修正（回路図に適用済み）
1. **デカップリング追加**: +3V3 の 100nF を追加（RP2040 IOVDD 用 C14/C15、
   フラッシュ直近用 C16）、LDO 入力に 1µF（C17）、OLED コネクタ用 100nF（C18）。
   既存分（C2-C5, C12, C13）と合わせて +3V3 側は 100nF×6＋1µF＋10µF 体制。
2. **RUN チャタリング対策**: リセットスイッチと並列に 100nF（C19）。
3. **RGB データ線**: GPIO4 と J10 の間に 330Ω ダンピング抵抗（R21）を追加
   （WS2812 の 5V 駆動時の波形整形・保護）。
4. **VBUS_RAW の TVS**: ヒューズ手前のサージ吸収として ESDA5V3L（D2）を
   VBUS_RAW→GND に追加。

## 確認済み（変更なし）
- AP2151 は **Active-High 品（AP2151 であって AP2151A ではない）** を使う前提で
  EN を +5V 直結済み。BOM 確定時に型番を再確認すること（BOM_draft.csv に明記）。
- SWD は J8（3ピン ヘッダー: SWCLK/SWDIO/GND）で引き出し済み。
- USB デバイス側の ESD→27Ω の順序、ホスト側 USBLC6 の VBUS を HOST_VBUS に
  接続した判断、QSPI/BOOTSEL（10k プルアップ＋1k 経由 BOOTSEL）、SD の SCK に
  プルアップが無いこと、はすべて Gemini から妥当との評価。

## PCB レイアウト時の注意（Gemini 指摘）
- USBLC6（U4）は USB-C/USB-B 両コネクタの合流点近くに配置し、スタブを短く。
- パススルー側 USBLC6（U8）は USB-A（J3）直近に配置。
- SRV05-4（U7）は SD スロット直近、GND ピンは最短でベタ GND へ。
- デカップリング 100nF 群は各 IOVDD ピンの直近に分散配置。

## 残る照合事項
- J5（Brook 20P）の電源ピン有無・位置は市販ハーネスとの照合が必要
  （現在 19/20 ピン = GND。PCB 着手前に実物シルクで確認）。

