---
project: gp2040
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:16.242229Z
board_id: 2026-12-01T05:44:16.242229Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] telemetry-full (5/30) IMPLEMENTATION.md


----- FILE: /home/hatch/workspace/sf6-telemetry-pcb/docs/IMPLEMENTATION.md -----
# ファーム側ロギング実装 v1（2026-11-24、Muse）

ブランチ: feature/sf6-telemetry-pcb（GP2040-CE 側）

## 追加・変更ファイル
- `headers/telemetry/telemetry.h` / `src/telemetry/telemetry.cpp` — G24L コア（プラットフォーム非依存）
  - 静的リングバッファ 4,096 レコード（64KB SRAM）、O(1)・無割当・非ブロッキング
  - イベント: 入力変化 / 間隔異常（ポーリング = 公称1.5倍超かつ+300µs以上、3倍超は SEVERE フラグ。ループ = 1000µs 超）/ チャタリング（A→B→A が 3ms 以内）/ マーカー
  - dt 飽和（0xFFFFFFFF）処理、バッファ 90% で NEAR_FULL フラグ
  - ホットパス（observe/push/mark）は `.time_critical` セクションに配置し SRAM 実行
    （実測: observe のアドレス 0x2000081c = SRAM。メインループ自体が RAM 実行のため、Flash 実行にすると計測側がジッタ源になる）
- `headers/telemetry/sd_spi.h` / `src/telemetry/sd_spi.cpp` — MicroSD SPI モード生セクタ書き出し
  - SPI1: SCK=GP26 / MOSI=GP27 / MISO=GP28 / CS=GP29、CMD25 でブロック0から G24L ストリームを書き込む（ファイルシステムなし、回収は dd したイメージを log-analyzer で読む）
  - フラッシュ条件: 入力が完全ゼロの状態が 5 秒続いた時だけ（対戦中は絶対に書かない）
  - **ステータス: コンパイル検証のみ。実機（SDカード実物）での動作は未検証**
- `configs/SF6Telemetry/` — カスタムボード定義
  - RP2040AdvancedBreakoutBoardUSBPassthrough のコピー。ピンマップは 1 本も変更なし（制約遵守）
  - 変更はラベル、Flash 16MB 化（PICO_FLASH_SIZE_BYTES。boot2 は W25Q080 選択のまま — 実パーツ確定時に要再確認）、TELEMETRY 定義の追加のみ
- `src/gp2040.cpp` — フック 3 箇所（TELEMETRY_ENABLED でガード、他ボードでは無効）
  - ループ開始前に init、ドライバ処理後に observe（マスク = buttons | dpad<<24、report 送信有無 = processed）、SD タスク呼び出し
- `CMakeLists.txt` — ソース 2 本追加、hardware_spi リンク追加

## 検証結果
- ホストテスト: C++ エンコーダ → バイナリ → Python デコーダで完全一致
  （8 レコード = マーカー1・入力変化4・チャタリング1・間隔異常2、aux 値・経過時刻まで一致）
- ビルド成功: `GP2040-CE_0.0.0_SF6Telemetry.uf2`（2.8MB、SHA256 223dcf064eff63890e8d82cbf90329c5e4106ce396ae24c8397956932b56de3f）
  - BSS 214,016B（SRAM 264KB 中、リングバッファ 64KB を含む。残り約 50KB）
  - ベースライン .uf2（無改造）は build/ に退避用として保持したまま
- **実機には書き込んでいない**（ユーザーの明示指示があるまで書かない、docs/CONSTRAINTS.md）

## v2（2026-11-24、Gemini レビュー反映）
- SRAM 実測: BSS 214,016B のうちテレメトリの増加分は 65,588B（≒リングバッファ 64KB＋状態変数）。
  ベースライン比でヒープ余裕は約 11KB、コア別スタックは scratch_x/y に分離確保されていることを .map / nm で確認。
  余裕を増やしたくなったらリングバッファを 32KB に落とすのが第一候補。
- SD 書き出しを分割化: 1 回の sd_task で最大 8 セクタ（4KB）まで。入力が再開したら CMD25 を正常終了して中断
  （途中までのカードイメージもデコーダで読める）。失敗・中断はエラーカウンタ（telemetry_sd_error_count）に記録し、
  メインループは止めない。エラー後は入力ゼロ 30 秒継続で再試行可能に。
- チャタリング解析: デコーダの集計で、チャタリングイベントに直前レコードとの差分ビット（changed_bits）を付与。
  どのボタンがバタついたかを解析側で追える（ホストテストで 0x20 を確認）。
- Gemini レビューの残り: 生セクタ方式は妥当との評価。カードは「フォーマット禁止」ラベル管理が必須、
  抜き差しは無通電時のみ。boot2 はフラッシュ型番の確定後に合わせる（KiCad/BOM 側の宿題）。

## 残課題
- SD 書き出しの実機検証（要 SD カード＋基板 or ブレイクアウトで GP26–29 の引き出し確認）
- バージョン表記 0.0.0（shallow clone のタグ未取得）の解消
- 実戦投入時はポーリング公称値（TELEMETRY_POLL_NOMINAL_US=1000）の実設定との一致確認

