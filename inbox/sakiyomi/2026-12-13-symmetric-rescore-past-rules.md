# 過去の不採用ルールの symmetric 再採点（2026-12-13 Muse）

対象期間：発見窓 2026年1〜8月（取得 2026-12-13 23:05 JST、results.jsonl 5,532件時点）

- n≥100・勝率≥60%・permutation不通過の過去ルール83件を `"symmetric": true` に変換して再採点した（results.jsonl には記録していない探索的再計算）。
- symmetric化で n≥100・勝率≥65%・permutation通過（discovery_pass相当）になったのは2件のみ。
  - R-1344: 元 n=1,046・71.99% → symmetric n=1,375・73.45%・perm_p95 56.87%（LOWレジーム、taker_ls_z300方向、条件 regime_id==0 / taker_ls_z300≥1.2 / oi_z300≥0.5 / clv≥0.3、5m）
  - R-3405: 元 n=545・76.33% → symmetric n=605・75.54%・perm_p95 69.26%（MIDレジーム、条件 regime_id==1 / oi_z300≥1.0 / clv≥0.5 / taker_ls_z300≥1.5、5m）
- 他の元65%超え5件は symmetric化で勝率が65%未満に低下（またはミラー可能条件なしでprecheck棄却）。
- 注意: 5,532試行の中から高勝率を選んだ事後選択であり、発見窓の数字は水増しされている。oi_z300 のUSD混入指摘も未修正。真偽はホールドアウト照会（残予算13/20、系統ごと上限あり）でのみ判定できる。照会するかはユーザー判断待ち。
