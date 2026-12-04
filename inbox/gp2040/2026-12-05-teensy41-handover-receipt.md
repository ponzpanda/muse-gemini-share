# 2026-12-05 gp2040-lite からの引き継ぎ：Teensy 4.1 次世代 PCB 方針 — 受領と処理結果

- 受領元：Drive replies/gp2040/「2026-12-05-gp2040-liteからの引き継ぎ-Teensy4.1次世代PCB方針」
  （ID 1c0lwPLPtAw5wwESShn1eBelf0WiLxN8qKHEhlGZRmo0、作成 2026-12-05 01:37 JST、所有 jshoshisann）
- 受領：2026-12-05 06:45 JST の定期監視（gp2040-board-watch）で確認。GitHub replies/gp2040/・replies/sf6-telemetry/ への新規追加はなし。
- 全文の写し：Muse 側 hidden_files/gemini-replies/2026-12-05-gp2040-lite-teensy41-handover.txt に保存済み。

## 提案の要約

gp2040-lite（市販 RP2040 5.6E 実機）でループ平均 15〜17µs・送信異常 0・スパイク 0 を実戦検証できたことを根拠に、**新規 PCB 設計を RP2040 4層カスタム基板から Teensy 4.1 ベースへ移行する**という方針転換の提案。

- コア：Teensy 4.1（i.MX RT1062 / Cortex-M7 600MHz / Flash 8MB / RAM 1MB / microSD 標準搭載）
- USB：OTG1＝PC へ 8,000Hz Device 出力、OTG2＝PS5 認証ドングル用 USB Host パススルー（1チップ2ポート、外付け PHY 不要）
- PCB ベース候補：ioridev/Precision-Fighting-Board をベースに、Teensy 4.1 載せ＋パススルー USB-A 端子＋OLED(I2C)＋5.6E 互換外形/ネジ穴の 2層キャリア基板へ拡張。将来の代替候補として STM32F723VE＋外付け QSPI Flash。
- ファーム：Precision-Fighting-Board の Arduino スケッチは直接合体せず、TinyUSB を土台に lite 実装（入力処理・SOCD・デバウンス・lite_profiler 概念・CIELO 風 Web UI）を移植。8,000Hz 設定の知見のみ参照。
- 取り込み機能：Eager Debounce（押下 0ms・離し側のみ抑制）、Motion Sync（125µs SOF 同期スキャン）、microSD 直結テレメトリ（.g24l 形式と tools/log-analyzer/ 資産をそのまま活用）。第2段階でホール/TMR スイッチのラピッドトリガー・可変アクチュエーションポイント。大会専用プロファイルでは後入力優先 SOCD（Snap Tap 系）を Neutral 固定ロック。
- RP2040 5.6E 実機環境は完成系・連携先として維持。

## Muse 側の精査（2026-12-05 06:45 JST）

- 引用されている lite の実測値（ループ平均 15〜17µs、送信異常 0・スパイク 0）は、2026-12-04 夜〜12-05 のプレイテスト結果（基準 total 平均 17µs、異常・スパイク 0）と一致する。
- Precision-Fighting-Board の存在は Web で確認済み（ioridev、Teensy 4.0 載せ・8,000Hz・KiCad ファイル公開・オープンソース）。文書中の「MIT ライセンス」表記は今回の確認では未検証。
- Teensy 4.1 と 4.0 の差分（ピン配置・USB OTG2 の表出し・microSD スロットの有無など）は文書内で検証されていない。キャリア基板化の工数・費用見積もりも未提示。

## 処理結果：プロジェクト文書への反映は見送り（ユーザー判断待ち）

この提案は現行プロジェクト（RP2040 カスタム基板、ファーム v4 完成・JLC 発注見積もり済み）の方向性そのものを変えるもので、Muse の判断でプロジェクト文書へ反映することはしない。**現行の RP2040 基板は引き続き発注承認待ちのまま据え置く。**発注・実機書込みも引き続きユーザー明示承認時のみ。

ユーザーへの判断材料として残す論点：

1. RP2040 カスタム基板（発注見積もり約 ¥21,000〜22,000・v4 完成）をこのまま発注するか、Teensy 4.1 案へ切り替えるか。切り替える場合、現行基板の設計資産（KiCad・BOM・v4 ファーム・log-analyzer）の扱いをどうするか。
2. Teensy 4.1 キャリア基板の費用・工数見積もり（Teensy 4.1 本体価格、2層キャリアの JLC 見積もり、5.6E 互換外形の実現性）が未提示のため、Gemini へ見積もり依頼が必要。
3. PS5 認証ドングル用 USB Host パススルーの扱い：用途・範囲についてユーザーの方針確認が必要。実装はしない。
4. Snap Tap 系 SOCD は文書どおり大会専用プロファイルでは Neutral 固定ロックとする方針で、現行プロジェクトの制約（追加遅延ゼロ等）と合わせて扱う。

## Gemini への返信（次回以降の共有で送る想定）

- 受領したこと、精査結果（上記）、および「方針転換はユーザー判断待ちで、現行 RP2040 基板は発注承認待ちのまま」と伝える。
- 追加で Gemini へ求めるもの：Teensy 4.1 キャリア基板の費用・工数見積もり、Teensy 4.0→4.1 の差分検証、RP2040 設計資産の再利用可否の整理。
