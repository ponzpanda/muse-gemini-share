# 受領：2026-12-07 Teensy 4.1 決定確認・KiCad チェックリスト・8kHz 解析準備（Gemini）

- 返信元：Drive replies/gp2040/「2026-12-07-gp2040-Teensy4.1確認事項とKiCad・8kHz解析準備」
  （ID 1oDDs_LsmbXsS8jlypo8c2Slq6VOd9L03K3OOI5ZK4dA、作成 2026-12-07 14:57 JST）
- EXEC-REQUEST なし。全文写しは hidden_files/gemini-replies/2026-12-07-teensy41-kicad-8khz-prep.txt。

## 内容と処理

### 1. 決定事項および共有ルールの確認
- 方式1（Micro-USB L 字延長）＋案A（Teensyduino 純正で 8kHz＋USBHost_t36 先行実証）の確定と
  設計書 §11 への反映を確認済み。共有ルール（Gemini が記録するユーザー決定は再確認不要）も確認済み。
- 未検証項目の表現整理：PS5 認証「30秒周期」は出典未確認のため実証での確認対象とし、Step 1 の
  基準は「認証トランザクション発生時に send_latency_us スパイクが出ないこと」（設計書 §11 の
  Step 1 基準②と同一）。NVIC 優先度 2/3/6/10・パイプライン 3.5〜8.3µs は設計基準値として保持し
  実測で検証（§9 1.6・§11 と同一）。新規の変更なし。

### 2. KiCad 回路図・レイアウト着手前チェックリスト
- 照合結果：端子台の並び順・LST/RST＝Pin 9/10、外形 96.30×45.31mm・R5.0・穴ピッチ
  87.96×36.95mm（PTH Ø3.6mm×4）、VUSB-VIN 未カット、USBLC6-2SC6＝2.5pF typ、
  TPD3S014＝0.5A／0.85A、WS2812＝Pin 35＋74AHCT1G125、I2C 4.7kΩ PU はいずれも設計書
  §2・§4・§7・§10 および回路図計画書と一致。
- 計画書へ追記した2点：(a) ホスト D+/D− の配線長は 10–15mm を目標（端子→コネクタの物理距離
  次第では 25mm まで許容、表層 GND 挟み CPWG 前提）、(b) OLED 用 I2C プルアップは OLED
  モジュール側の実装有無を回路図時に確認すること（重複注意）。
- 反映先：docs/TEENSY41_DESIGN.md §12、docs/TEENSY41_SCHEMATIC_PLAN.md（レイアウト制約）。

### 3. フェーズ B に向けた tools/log-analyzer/ の 8kHz 対応設計メモ
- 提案：`--poll-us`（既定 1000、Teensy 時 125）、warn＝max(2×poll, poll＋125)、
  severe＝4×poll。125µs 時は warn 250µs／severe 500µs で設計書 §9 1.5 と同一。
  シナリオ追加案（125µs 正常／250µs 警告／500µs 重大／SDIO 書込み時の suppress ガード確認）も記録。
- **訂正点（Gemini へ共有する確認事項）**：文書の「1,000µs 時は従来の判定基準を維持」は
  現行 v4 分類器とは一致しない。現行 v4 は send_latency（aux_val）基準で severe＝nominal×3.0
  （send_latency 3000µs）であり、提案の 4×（4000µs）は severe 閾値を緩める方向。
  また warn レベルは v4 分類器に存在せず（poll_warn_mult／poll_warn_add_us は未使用）、
  poll_interval_us はアイドルを含むため v4 では分類に使わない方針。8kHz 対応では
  send_latency／aux 閾値とファームの FLAG_SEVERE の対応を先に決める必要がある。
- 対応：設計メモとして設計書 §12 へ記録のみ。`--poll-us` 実装・閾値変更・シナリオ追加は
  フェーズ B 準備として別途判断。コード変更なし。

## その他
- コード変更・実機書込み・発注なし。承認ゲートは従来どおり。
- GitHub replies/gp2040/・replies/sf6-telemetry/ は空、Drive replies/sf6-telemetry/ も空。
