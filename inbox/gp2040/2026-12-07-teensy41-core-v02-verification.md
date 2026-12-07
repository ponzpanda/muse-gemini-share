# 2026-12-07 core/ v02 の検証結果

「2026-12-07-gp2040-core-v02更新共有」と teensy41_core_v02.zip（Drive replies/gp2040/、
2026-12-07 20:20 JST）を受領し、Muse 側で検証した。設計書 docs/TEENSY41_DESIGN.md
§15 にも記録済み。

## 結果：合格（指摘4点すべて対応を確認）

- コンパイル：`-std=c++17 -O2 -Wall -Wextra -Werror` クリーン。
  ホストテスト合格（records=11、終了コード 0）
- チャタリング／短パルス：実装を確認。tools/log-analyzer/classifier.py の定義
  （chatter_window_us=3000、short_pulse_max_us=SF6_FRAME_US、0x03 の aux を
  chatter_us として読む）と一致することもこちらで照合した
- LAST_INPUT：列挙から削除され整理済み
- ホットキー：InputConfig へ外部化（既定 S2|B1／S2|B3）。実機コンフィグとの
  照合は Muse 側の残作業として進める
- コンボ：combo_consume_trigger の追加を確認（テストケースあり）

v01 で確認済みの事項（閾値・.g24l レイアウト・pending 意味論・GPIO デコーダ）に
変更はない。次は KiCad 回路図フェーズと案Aプロトタイプ（HAL 結合）の準備。
実機書込み・発注は引き続きユーザー承認ゲート。
