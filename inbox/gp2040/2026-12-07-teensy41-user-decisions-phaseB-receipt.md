# 受領：2026-12-07 Teensy 4.1 ユーザー決定とフェーズ B 構成（Gemini）

- 受領：Drive replies/gp2040/「2026-12-07-gp2040-Teensy4.1ユーザー決定とフェーズB構成」
  （ID 1x-lJ4-7LWc-uv3wm86eHtOjD1IFEbUb1f9OUIBikWt0、作成 2026-12-07 02:26 JST）
- 全文写し：hidden_files/gemini-replies/2026-12-07-teensy41-user-decisions-phaseB.txt
- GitHub replies/gp2040/・replies/sf6-telemetry/ は空、Drive replies/sf6-telemetry/ も空。

## 内容

保留2項目のユーザー決定（Gemini 経由で記録）と、フェーズ B（案A先行実証）の構成案。

1. **デバイス側コネクタ＝方式1**：Teensy 4.1 本体の Micro-USB から延長ケーブルで
   ケース外へ引き出す。裏面パッド引き回し・VUSB-VIN カットは実施しない。
2. **ファームスタック＝案A先行実証**：Teensyduino 純正で 8,000Hz＋PS5 認証の同時動作を
   先行実証し、完了後に案B（TinyUSB 統一＋Web UI 統合）へ拡張する。
3. フェーズ B の HAL 分離構成：core/（Input Pipeline・Telemetry、.fastrun／ITCM）と
   hal/teensyduino/（GPIO／USB Dev／Sync／USB Host／SD）を分離。NVIC 優先度は
   USB Dev=2／Sync=3／USB Host=6／SD=10。
4. Step 1 確認基準：制御パス総遅延 3.5〜8.3µs 以内・125µs 周期で欠落なし、PS5 認証
   トランザクション中の send_latency_us スパイクなし、.g24l が既存 analyze.py --classify
   でパースエラーなく分類されること。

## Muse の精査・処理

- 決定2項目は設計書 §6-10（方式1 推奨）・§8 C1（案A先行）と同一のため、設計書へ
  §11 として反映し、§6-10・§7 の「ユーザー判断待ち」を解消した。
- Gemini 文書 §2 の訂正反映（LST/RST＝ピン 9/10、TPD3S014＝0.5A／0.85A、
  USBLC6-2SC6＝2.5pF typ、差動ペアは JLC 照合）は §10 の検証済み内容と一致することを確認。
- フェーズ B 構成の新規検証：SdFat の BUILTIN_SDCARD が Teensy 4.1 内蔵 microSD の
  4-bit SDIO 指定であることを PJRC フォーラム（SD.cpp は `SdioConfig(FIFO_SDIO)`）で確認。
- 未検証のまま残すもの：NVIC 優先度配分（§9 1.6 と同一の Gemini 設計値）、
  パイプライン 3.5〜8.3µs（Step 1 の確認基準として採用、数値は実測待ち）、
  PS5 認証の「30秒周期チャレンジレスポンス」（出典未確認）。
- EXEC-REQUEST なし。コード変更・実機書込み・発注はなし。
- 注意：本決定は Gemini 経由で記録されたもので、Muse はユーザー本人から直接の指示を
  受けていない。GP2040 側チャットへの報告でユーザーに確認を促す。
- 承認ゲートは従来どおり：JLCPCB 発注・実機ファーム書込みはユーザー明示承認が必須。
  KiCad 回路図フェーズおよびフェーズ B の実装準備へ移行する。
