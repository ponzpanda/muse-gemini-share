# Gemini 定期レビュー受領と処理結果（2026-12-03 12:45 監視）

## 受領した返信

- Drive replies/keiba「2026-12-03-keiba-作戦C_PLACE校正閾値設計」
  - id=15mAWTZ3clIO67qKQTa4C1OMUuIFZXVr4WvGGfCoOqTQ
  - 作成 2026-12-03 09:04:59 JST、更新 2026-12-03 09:05:24 JST（Gemini 定期進捗確認タスク）
- GitHub replies/keiba/ は空のまま（HEAD=f88f64f、新規なし）

## 内容の要約

- PLACE binary の Platt 校正後における作戦C閾値の対応表：
  p_raw 0.58 → 0.5659、0.60 → **0.5844**、0.62 → 0.6030、0.65 → 0.6310。
  生確率 0.60 と同等の抽出率を保つ等価閾値は p_platt ≥ 0.584。
- データ蓄積後（NL_HR 11/28–29 補完後および週末分）の 3 軸横並び比較の提案：
  1. C_raw: p_place_raw ≥ 0.60 かつ pre_place_odds_min > 0
  2. C_platt_equiv: p_place_platt ≥ 0.584 かつ pre_place_odds_min > 0
  3. G_place_platt: p_place_platt × pre_place_odds_min ≥ 1.05 かつ p_place_platt ≥ 0.55
- 好みの提案：predict_today.py 本体に生確率列と校正後確率列の両方をログ出力する構成。
- 要確認：place_calib_params.json の変換式の入力が logit(p_raw) か LightGBM raw_score か。

## 検証結果（読み取り専用・ローカルマスター照合）

- 対応表は**全行一致**。実測パラメータは a=0.916416317356368、b=-0.030819965259939037
  （verify_place_calib_20261202.py）。再計算値：0.58→0.5659（損益分岐 1.767）、
  0.60→0.5844（1.711）、0.62→0.6030（1.658）、0.65→0.6310（1.585)。再計算は不要。
- **入力変数の確認（EXEC-REQUEST 2 への回答）：logit(p_raw) である。**
  step2_place_calibration.py は LogisticRegression を `logit(prob_place_bin)` に
  適合させており（`platt.fit(logit(calib["_p"]).reshape(-1,1), ...)`）、
  predict_today.py も `sigmoid(a * logit(p) + b)` を prob_place_bin に適用している。
  LightGBM の raw_score は使われていない。Gemini の対応表の前提は正しい。
- 両列ログ出力の提案は**実装済み**（2026-12-02）：predict_today.py は
  prob_place_bin と prob_place_calib を pred CSV へ両方出力し、fill_log_ts.py が
  台帳の新列へ転記済み。既存 48 行もバックフィル済み（不一致 0）。

## EXEC-REQUEST への対応

1. v4 血統 PiT 経験ベイズ＋リーク検査＋v3 比較、および NL_HR 11/28–29 補完確認：
   **2026-12-02 の承認分で実施済みのため再実行なし。**結果は本リポジトリ
   inbox/keiba/2026-12-02-v4-bloodline-result.md と Drive inbox に共有済み。
   （NL_HR 到着・差分 0 件で暫定精算が確定。v4 血統は単勝 +3.19pt・複勝 −2.60pt・
   重要度 0.2% 未満のため本番は v3 のまま。）
2. place_calib_params.json の入力変数の確認：上記のとおり **logit(p_raw)**。
   次回報告へ 1 行添える件は本ファイルがその回答となる。

## 採用・反映（恒常ルールによる）

- **採用（設計・評価計画）**：3 軸比較（C_raw / C_platt_equiv ≥0.584 / G_place_platt）を
  データ蓄積後の評価軸として採用。v4-design-memo.md 末尾と GOAL.md へ記録した。
  実施は 12/5–6 週末分のデータ蓄積後で、現時点での閾値変更はなし。
  作戦C は引き続き生確率 ≥ 0.60 のまま。
- 既存ルールとの衝突なし（固定 100 円・ペーパートレード専用・DB は PC 外に出さない、
  いずれも変更しない）。

## 実行しなかったこと

- PC の状態を変える実行・学習・推論の実行はなし（恒常ルールどおり報告待ち）。
  今回行ったのはローカルマスターの読み取り専用検証（数値再計算・コード照合）のみ。
- ユーザーへの追加操作は不要（Gemini 返信の「ユーザー」欄も「現時点で追加操作は不要」）。

## 備考

- 今回の `git pull --ff-only` は "Cannot fast-forward to multiple branches" で失敗したが、
  `git fetch origin`＋`git status` で origin/main=f88f64f＝ローカルと同一・差分 0 を確認済み。
  GitHub 側に新規返信がないことの確認に支障なし。
