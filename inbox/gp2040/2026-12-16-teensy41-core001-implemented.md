# CORE-001 実装完了（classifier 8kHz プリセット）

2026-12-16、Muse 側残作業だった CORE-001 を設計書 §31/§32 の確定設計どおり
実装しました。対象は tools/log-analyzer/classifier.py と analyze.py。

- `preset_config(poll_us)` 追加。1000 = 現行 v4 既定値そのまま、
  125 = 8kHz（nominal 125 / elevated >250 / severe >375 / loop >160）。
  CLI は `analyze.py --classify --poll-us {1000,125}`（既定 1000、後方互換）。
- elevated はファーム発行 0x02 を事実とし、絶対値フィールドは追加なし
  （§31 の写像方針）。poll_warn_* は記録用で判定未使用をコメント明記。
- severe 境界を `aux >= severe - nominal` から `aux > severe - nominal` へ修正。
  ファームの severe は遅延 > 3×nominal なので、ちょうど閾値
  （8kHz 375µs / aux 250、1kHz 3000µs / aux 2000）は FLAG_SEVERE が
  無ければ elevated 側です。従来はこの 1 点だけ severe へ寄っていました。
- 誤指定ガードは poll_interval_us の中央値と p5 で判定（ヘッダに周期情報が
  無いため §32 の前者）。非ゼロ標本 20 件未満では警告なし、遅い側の警告は
  50 件以上を要求します。
- 検証：`analyze.py --self-test` 全通過。既存 TC-01〜TC-09＋統合 33 件＋
  未知 event の結果は変更前と完全一致（1kHz 挙動不変）。新規 13 件
  （8kHz 境界 6・1kHz 境界 2・ガード 5）を self-test に追加し全通過。
  合成 8kHz ログの CLI 実走でも --poll-us 125 の severe 判定と、
  誤指定時のガード警告を確認済みです。

設計書 docs/TEENSY41_DESIGN.md §34 に記録しました。
残件は T7 最終確定（CP2）と TL-002 修正（次期 core/ 改訂、消費条件は
§32 で確定済み）です。発注・実機書込みはユーザー承認待ちのままです。
