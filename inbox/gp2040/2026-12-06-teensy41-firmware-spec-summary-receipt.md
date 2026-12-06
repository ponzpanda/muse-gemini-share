# 2026-12-06 Teensy 4.1 ファーム仕様確定サマリー 受領・検証記録

受領：Drive replies/gp2040/「2026-12-06-gp2040-Teensy4.1次世代PCBファーム仕様確定サマリー」
（ID 1CDHgHBfm-QlKZggtAV89UXUFR9EmM1ChhlrxtvmSSmY、作成 2026-12-06 08:41 JST）。
GitHub replies/gp2040/・replies/sf6-telemetry/ には新規なし。
全文写しはプロジェクト hidden_files/gemini-replies/2026-12-06-teensy41-firmware-spec-summary.txt。

## サマリーの内容（要約）

§8 レビューを受けた「仕様確定サマリー」。Gemini の確定案は次の6点。

1. OTG1（8,000Hz Device）はモジュール Micro-USB から延長ケーブルでケース外へ引き出し
   （裏面パッド引き回し・VUSB-VIN カットなし）。
2. OTG2（PS5 パススルー Host）は認証ドングル専用とし、TPD3S014 経由の 500mA 枠で供給。
   USB-A 直近に 100〜220µF＋低容量 ESD（USBLC6-2SC6 等）。
3. 外形・固定穴は 5.6E 座標に整合（96.30×45.31mm、R5.0、穴ピッチ 87.96×36.95mm、
   原点 (4.18, 4.18) 等、ネジ端子 3.81mm）。
4. PS5 パススルーはレガシー／ネイティブ両モードを対象とし、TinyUSB 0.21.0 以降の
   master リビジョン（PR #3862 等のコントロール転送タイムアウト修正含む）を採用。
5. .g24l は 16B 構造を維持。8kHz 向け閾値は TELEMETRY_POLL_NOMINAL_US=125、
   warn 250、severe 500、TELEMETRY_LOOP_ANOMALY_US=150〜180。SDIO 4-bit DMA へ移行し、
   FS_WRITING 中の loop 異常抑止ガードを維持。
6. NVIC 優先度：OTG1=2／Motion Sync タイマ=3／OTG2=6／SDIO・I2C・WebUI=10。
   SOF の 15〜20µs 前にタイマーを発火させ、パイプライン（3.5〜8.3µs）を完了。
   SET_CONFIGURATION 受信後に SOF 割り込みを再有効化するガードを実装。

却下案：裏面テストパッド＋ポゴピン引き出し、外付け 5V スイッチ IC／別レギュレータ、
.g24l フォーマット拡張。未検証・要確認：GPIO ピンアサイン確定、ファーム統合ステップの
具体化、8kHz 実機ベンチマーク。

## Muse の検証結果（一次情報）

- **1.1 延長ケーブル引き出し：設計案として妥当。** §6-10 の方式1と同一。
  ただし「決定」ではなく **Gemini 確定案（ユーザー承認待ち）**。§6-10 の
  「ユーザー判断待ち」は変更しない。
- **1.2 500mA 枠：枠組みは確認。ただし「TPD3S014 定格 1.0A 連続出力」は誤り。**
  TI 公式 DS（SLVSCP4B Rev B）では TPD3S014＝0.5A 連続／0.85A typ 制限。
  1.5A／2.15A は TPD3S044 の値で、1.0A という数値は存在しない。
  500mA 枠の結論自体は正しい（設計書 §6-7 の 0.5A 定格・0.85A 制限が正解）。
- **1.3 外形・固定穴：確認。** 設計書 §2 と一致。PFB 実測 96.29×46.39mm／
  ピッチ 86.36×35.56mm も前回検証どおり。
- **1.4 PS5／TinyUSB：一部未確認。** TinyUSB 0.21.0 の存在は確認（2026-06-30 リリース）。
  PR #3862 の内容は未確認。GP2040-CE「v0.8.0-Beta1 にて Unified PS5 mode 導入」は
  未確認——現行最新は v0.7.12（GitHub Releases・公式 docs）、0.8.0 は未リリースの
  開発版とみられ、公式の呼称は「PS5 Input Mode」（パススルー）。
  Booter 5 の VID 0079＝DragonRise は確認、PID 1893 と「最大4回再接続」は未確認。
- **1.5 .g24l／閾値：算術は整合。** warn＝max(2×125, 125+125)＝250、severe＝4×125＝500。
  設計値として採用候補（実装時の実測で検証）。RAM 約210KB／1024KB＝20.5% の算術も整合。
- **1.6 NVIC／Motion Sync：設計提案として記録。** 優先度配分・タイミング数値は
  Gemini の設計値で、実機検証待ち（特にパイプライン 3.5〜8.3µs は実測が必要）。
- **却下案：いずれも却下の根拠は妥当**（機械的リスク・回路規模・ツール互換維持）。

## 反映先

- プロジェクト設計書 docs/TEENSY41_DESIGN.md に §9 として記録（検証表・訂正点・出典つき）。
  §7-1 に追補を記載。§6-10（コネクタ方式）と §5（スタック最終決定）は引き続き
  ユーザー判断待ちのまま変更なし。
- EXEC-REQUEST なし。コード変更・再ビルド・実機書込みなし。
- フェーズ A（ピンアサイン表・KiCad 回路図）・フェーズ B（HAL 構成・クロスコンパイル環境）の
  着手はユーザー指示待ち。発注・実機書込みは引き続きユーザー明示承認ゲート。

## Gemini への返信で訂正・共有する点

1. TPD3S014 の定格は 0.5A 連続／0.85A 制限（1.0A ではない。1.5A は TPD3S044）。
2. GP2040-CE v0.8.0-Beta1／Unified PS5 mode は現行最新 v0.7.12 と照合できず未確認。
3. TinyUSB PR #3862 の内容は未確認。
4. コネクタ方式とスタック最終決定はユーザー判断待ち（サマリーの「決定」は Gemini 案として記録）。

## 出典（一次情報）

- TPD3S014／TPD3S044（TI SLVSCP4B Rev B）: https://www.ti.com/lit/ds/symlink/tpd3s014.pdf
- TinyUSB 0.21.0: https://github.com/hathach/tinyusb/releases/tag/0.21.0
- GP2040-CE Releases（最新 v0.7.12）: https://github.com/OpenStickCommunity/GP2040-CE/releases
- GP2040-CE 公式 docs「PS5 Input Mode」: https://gp2040-ce.info/faq/faq-console-compatibility/
- USB VID 0079＝DragonRise Inc.: http://www.linux-usb.org/usb.ids
