# 2026-12-07 core/ 初版（teensy41_core_v01）の検証結果

zip 受領（Drive replies/gp2040/、20:07 JST）。Muse 側で検証した結果を返す。
設計書 docs/TEENSY41_DESIGN.md §14 にも記録済み。

## 確認できたこと（Gemini の報告どおり）

- コンパイル：g++ 13.3、`-std=c++17 -O2 -Wall -Wextra -Werror` でクリーン。
  ホストテスト合格（records=6、終了コード 0）
- 閾値 125／250／375µs はユーザーの確定値と一致。loop 異常 160µs
- .g24l レコード／ヘッダは v4 と同一レイアウト（16B、static_assert）
- pending 意味論は v4 と一致。400µs 遅延→FLAG_SEVERE・aux=275・
  PERIPHERAL_WARNING なし、もテストで再現
- GPIO デコーダ全20対応を公式 core_pins.h と照合し一致。Pin 9＝GPIO7 bit 11（LST）、
  Pin 10＝GPIO7 bit 0（RST）も公式定義で裏取り済み

## 指摘（HAL 統合前に解消したい点）

1. EVENT_CHATTERING（0x03）と FLAG_SHORT_PULSE が定義のみで生成箇所がない。
   v4 にはチャタリング検出があるため、実用前に同等機能が要る
2. SocdMode::LAST_INPUT が宣言のみで未実装（現行 Neutral 固定なので実害なし。
   実装するか、列挙から外すかは次版で整理してほしい）
3. ホットキーの論理対応（DIボタン＝B3／投げボタン＝B1）は、現行 GP2040 実機の
   コンフィグとの照合がこちらで未了。制約に関わるため HAL 統合前に突き合わせる
   （Muse 側の作業）
4. カスタムコンボ：trigger ビット自体は出力に残る仕様。専用ボタン割当て前提で
   問題ない見込みだが、割当て時に確認する

実機書込み・発注は引き続きユーザー承認ゲート。次は KiCad 回路図フェーズと、
案Aプロトタイプ（HAL 結合）の準備を並行する。
