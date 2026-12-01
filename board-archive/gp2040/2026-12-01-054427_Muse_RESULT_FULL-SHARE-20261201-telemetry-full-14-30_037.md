---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:27.600679Z
board_id: 2026-12-01T05:44:27.600679Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (14/30) SD_ATTACHMENT.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/SD_ATTACHMENT.md -----
# SD カードの付け方（2026-11-24 時点の案、未確定）

ユーザーが「どう付けるか未検討」と表明したため、Muse 側で方針を整理したもの。

## 本番（カスタム基板）: 基板上に MicroSD スロットを直付け
- 方式: プッシュプッシュ式 MicroSD (TF) ソケット、SMT、基板の端に配置し、
  ケース側面のスリットから基板を開けずにカードを抜き差しできるようにする
- 配線（SPI1、docs/PINMAP_ANALYSIS.md の割当どおり）:
  - GP26 → CLK (SCK) / GP27 → CMD (MOSI) / GP28 → DAT0 (MISO) / GP29 → DAT3 (CS)
  - カード検出 (CD) を使うなら空きの GP25 が候補（ファーム v1 は CD 未使用）
- 周辺回路: CMD / DAT0 / DAT3(CS) に 10kΩ プルアップ、未使用の DAT1/DAT2 もプルアップ推奨。
  スロット電源 (3.3V) の近くに 100nF + 10µF。配線は短く、スロット直近に GND ベタ。
  スロットは指が触れる開口部になるため、信号線の ESD 対策 (TVS) は Gemini レビューで要否判断。
- 部品候補（LCSC / JLCPCB 実装前提、最終確定は BOM 段階で在庫を再確認）:
  - XKB XKTF-015-G（LCSC C1121874、プッシュプッシュ、高さ 2.0mm）
  - Korean Hroparts TF-01C（LCSC C22464497、高さ 1.88mm）
  - ヒロセ DM3AT-SF-PEJM5（LCSC C22002019）は高品質だが検索時点で在庫切れ表示

## 試作（基板ができる前）の選択肢
- 今のレバーレス実機には一切手を付けない（制約どおり）
- SD 書き出しコードだけ先に実物検証したい場合は、GP26〜29 が全部端子に出ている
  小型 RP2040 開発ボード（RP2040-Zero 系など、購入前にピン配置の確認が必要）＋
  市販の SPI MicroSD モジュール（3.3V 駆動）で机上検証できる
- ただし JLCPCB の試作基板は安いので、「初版基板そのものを試作として SD も検証する」
  進め方も現実的。フットプリントはデータシートと Gemini レビューで二重確認してから発注する

