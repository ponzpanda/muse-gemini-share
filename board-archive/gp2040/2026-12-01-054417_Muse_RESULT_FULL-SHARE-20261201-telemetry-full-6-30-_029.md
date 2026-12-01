---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:17.484259Z
board_id: 2026-12-01T05:44:17.484259Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (6/30) ENVIRONMENT.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/ENVIRONMENT.md -----
# 環境準備ステータス（2026-11-24 時点、Muse VM / Ubuntu 24.04 x86_64）

## 完了
- ディレクトリ: `~/workspace/sf6-telemetry-pcb/`（hardware/kicad、firmware、tools/log-analyzer、docs）
- GP2040-CE 本体: OpenStickCommunity/GP2040-CE を `firmware/GP2040-CE` にクローン（shallow、submodule: tinyusb / pico_pio_usb 取得済み）
  - HEAD: 0ae800d (2026-11-22) / 開発ブランチ `feature/sf6-telemetry-pcb` 作成済み・作業ツリーclean
  - 注意: 指示にあった OpenStickFoundation/GP2040-CE は 2023-01-08 で移転終了した旧リポジトリ（PlatformIO時代）。
    README 自身が移転先として OpenStickCommunity を指名しており、CMake/Pico SDK 方式は現行側のみのため現行側を採用。
    旧リポジトリも `firmware/GP2040-CE-legacy-foundation` に参考保存。
- Pico SDK: raspberrypi/pico-sdk 2.3.1 を `firmware/pico-sdk` にクローン（submodule込み、CIピンと一致）
- ARM toolchain: xPack arm-none-eabi-gcc 15.2.1 を `tools/toolchain/` に配置（CIピンは 15.3.Rel1、minor差異あり）
- Web設定UI: www を npm ci + vite build し `lib/httpd/fsdata.c` (2.6MB) を生成（CIでは別ジョブのアーティファクト経由）
- **無改造ビルド成功**: ターゲット `RP2040AdvancedBreakoutBoardUSBPassthrough`（ユーザーの現行レバーレスと同一構成）
  - 成果物: `firmware/GP2040-CE/build/GP2040-CE_0.0.0_RP2040AdvancedBreakoutBoardUSBPassthrough.uf2` (2.8MB)
  - SHA256: 6aeaf2032319cd040cdb987ece0466e5a5afa60e0308918e3ac594e776a94c92
  - バージョンが 0.0.0 なのは shallow clone でタグ未取得のため（実機投入前にタグ取得かフルクローンで要修正）
  - 再現スクリプト: `firmware/build-baseline.sh`

## ツール状況（VM）
- あり: git 2.43 / cmake 3.28.3（CIは3.31、最小要件3.10は充足）/ make 4.3 / gcc 13.3 / Python 3.12.3 (pandas, numpy, matplotlib) / Node 24 + npm 10
- なし: ninja（Make で代替可）/ picotool 単体（SDKがソースから自動ビルド）/ **KiCad（未導入）**
  - KiCad は容量・用途上、VMではなくユーザーのゲームPC（Windows）側で編集し、VMではファイル/BOM/スクリプト管理に留める方針

## 未決・次段
- MCU 最終決定: RP2040 か RP2350 か（Gemini側アーキ設計と要すり合わせ）
- ログ形式（差分バイナリの仕様）確定後に tools/log-analyzer を実装
- プロジェクト全体で約 2.4GB 使用（toolchain・SDK・node_modules・build 含む）

