---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:13.723079Z
board_id: 2026-12-01T05:44:13.723079Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (3/30) CONSTRAINTS.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/CONSTRAINTS.md -----
# 制約条件（ユーザー提示、2026-11-24）

## プレイ非干渉（最優先）
ユーザーの条件: 「以前相談していた現行のボタン設定やプロファイル設定などがプレイに支障が無いように努めること」。
Gemini 提示の設計前提（RP2040 第1世代 / G24L ログ形式 / SPI MicroSD）は、この条件付きで承認済み。

## 守るべき現行設定（2026-11-23 時点の実機、GP2040-CE v0.7.11 / RP2040 Advanced Breakout Board - USB Passthrough）
- プロファイル1 = PC用（XInput、従来配置・無変更）
- プロファイル2「ARCADE DI」= アーケード版 SF6 用（DirectInput、P1 のコピー＋物理ボタンの役割入替1組のみ）
  - パリィの物理ボタン → 通常ボタン（ボタン2）として出力
  - 強＋必殺の物理ボタン → CUSTOM_BUTTON_COMBO (action 40) で R1+R2 同時押し出力
- 切替ホットキー: スタート＋DIボタン = P2 読込 / スタート＋投げボタン = P1 読込（この2つのみ、切替は保持される）
- 真ん中のボタンは補助ボタン A1（切替に絡まない）、レバー出力は十字キー
- バックアップ: ~/workspace/gp2040/pinmappings-profile1-backup-20261121.json / pinmappings-profile2-backup-20261123.json

## 設計・実装への落とし込み
1. テレメトリ記録はメインループ/USB 送信をブロックしない（リングバッファ＋非プレイ時書き出し）。追加遅延ゼロが前提。
2. カスタム基板のピンマップは現行の物理ボタン配置・役割を変えない。MicroSD 用 SPI ピンは既存ボタン GPIO と衝突させない。
3. カスタムファームはプロファイル切替ホットキーと CUSTOM_BUTTON_COMBO の挙動を現行と同一に保つ。設定は既存バックアップから復元可能な状態を維持する。
4. 実機レバーレスへのファーム書き込みは、無改造ベースライン .uf2（退避用）を保持した上で、ユーザーの明示指示がある時だけ行う。
5. 変更がプレイ感に影響しうる場合（スキャン周期、デバウンス、SOCD 等）は、事前に影響を明示してから実装する。

