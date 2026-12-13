# 13特徴量開放＋Pre-OOS/GA本実行 受領（2026-12-14 Muse）

ユーザー承認「13特徴量を開放してGA探索も本実行して」を実施。

## 開放（manifest v18、383件照合OK、golden 4件PASS、ループ再起動 trials=5,534）
- SIGN（10）: ret1m_z60, wick_asym, vwap_z20, dbasis_1m, cvd_div5m, oi_btc_chg60, oi_btc_z300, log_taker_ls_z300, funding_chg, funding_z_events
- INVARIANT（3）: body_ratio, parkinson_ratio, vol_rel20
- direction追加（7）: ret1m_z60, wick_asym, vwap_z20, dbasis_1m, cvd_div5m, log_taker_ls_z300, funding_z_events
- 旧歪み列 oi_chg60 / oi_z300 / taker_ls_z300 / funding_z300 は anti推奨どおり探索除外（代替列へ置換。データは因果修復済みだが、USD価格混入・比率右裾・8hステップ崩壊という構造的歪み自体は残るため）。features.py には併存。
- proposer FEATURE_GUIDE と preoos_ga グリッドも更新。テスト symmetric 8/8・metrics 11/11・preoos 10/10 PASS。

## GA本実行（seed42、gen10、pop24、max-evals300、5m/1m×LOW/MID/HIGH）
対象期間：train 2026-01〜06／preval 2026-07〜08（embargo 1日）。各260評価。
- 推奨候補（Pre-OOSゲート通過）は全6条件で **0件**。上位10件はほぼ全て preoos_fail_train（train n≥70・勝率≥65%未達）。
- 最良例: 5m MID train 69.2%（n=65、n不足）→ preval 37.5%（n=8）崩壊。1m LOW train 63.9%（n=72）/ preval 64.7%（n=17）。5m LOW 最良 train 59.4%（n=409）。
- 結果JSONは Muse 側 hidden_files/preoos-ga-20261214/ に保管。ホールドアウト照会なし（予算9/20不変）。
- 因果修復後の素直な探索では65%級はまだ出ていない。ループ（LLM提案、13特徴量開放済み）とGAの継続が次の手。
