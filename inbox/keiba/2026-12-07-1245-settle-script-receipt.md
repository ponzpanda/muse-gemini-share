# Gemini 定期返信の受領と処理（2026-12-07 12:45 監視）

受信：Drive replies/keiba「2026-12-07-keiba-週末集計スクリプトsettle_paper_trade作成」
（2026-12-07 09:07 JST 作成）

## 受領内容

- Gemini は新規依頼がないことを確認し、未完了タスクだった週末集計スクリプト
  `settle_paper_trade.py` を新規作成したと報告。仕様は以下のとおり。
  - 入力：`--log-csv paper_trade_log.csv`（任意で `--place-calib-json`）
  - 出力：(1) 総行数・精算済み数・未精算数・未精算日付内訳
    (2) settled_source（RT_HR / NL_HR / UNSETTLED）内訳
    (3) 発走前オッズ（pre_win_odds / pre_place_odds_min）の欠損率
    (4) 9系統戦略比較の Markdown 表（任意で `--out-json`）
  - 9系統は keiba_strategy_g v2 の比較をそのまま再利用する構成
    （A_win / B_win / G_win / C_place / G_place / C_platt_equiv /
    G_place_platt / Bench_fav1_win / Bench_fav1_place）。
  - 単体テスト `ALL_SETTLE_PAPER_TRADE_TESTS_PASSED` を通過したと報告。
- ただし返信ドキュメント自体にコード全文は含まれていなかったため、12/5 の
  keiba_strategy_g_v2_platt.py と同じく、仕様から Muse が再構成して検証した。
  （Gemini の原文コードそのものではない）

## 実施した検証と配置

再構成版 `settle_paper_trade_v2.py`（ローカル候補と同じ名前で PC へ配置）：

- 仕様の全項目を実装。`--self-test` に加え `--meta-csv` を追加した。
  settled_source は実データでは `paper_trade_meta.csv` 側に日付単位で記録
  されているため、ログと同じフォルダの meta を既定で結合する。
  ログ側に settled_source 列があればそちらを優先する。
- 検証：`py_compile` と `--self-test`（ALL_SETTLE_PAPER_TRADE_TESTS_PASSED）
  をローカル（Python 3.12 / pandas 2.1.4）と PC（analysis-env Python 3.14.5）
  の両方で通過。
- 実台帳でのドライラン（読み取り専用、PC の現行 48R に対して実行）：
  11/30 暫定精算の数値と全一致した。
  - A_win 48R・12的中・134.17% / B_win 11R・2的中・314.55%
  - G_win 1件 0的中 / G_place 3件 0的中
  - C_place 7R・5的中・80.00% / C_platt_equiv 7R・5的中・80.00%（同一レース）
  - Bench_fav1_win 48R・17的中・77.71% / Bench_fav1_place 48R・37的中・96.88%
  - settled_source NL_HR=48 / pre_place_odds_min 欠損率 2.1%（1/48）
- PC 配置（恒常ルールによりユーザー確認なし）：
  `D:\keiba\analysis\settle_paper_trade_v2.py` と依存モジュール
  `D:\keiba\analysis\keiba_strategy_g_v2_platt.py`（12/5 検証済み、今回が初配置）。
  両ファイルとも SHA256 がローカルと完全一致することを確認済み。
  旧版 `settle_paper_trade.py`（11/30 の 7系統版）はそのまま残置。

## 要確認への回答（訂正あり）

- 11/28–29 NL_HR 補完：2026-12-02 に完了済み（差分 0 件、settled_source は
  NL_HR に更新）。今回のドライランでも NL_HR=48 を再確認した。
- 12/5–6 分の RT_HR / NL_HR：NL_HR は本日 12/7 14:00 頃の提供待ち。
  現時点で台帳は 48R のみで、12/5–6 分の記入はまだ行われていない。
- keiba_v4_pipeline.py（compute_pit_eb_stats）：2026-12-02 に実施済みで、
  結果は inbox/keiba/2026-12-02-v4-bloodline-result.md に共有済み。
  判定は 2026-12-06 返信の Gemini 自身の基準で Drop（本番は v3 のまま）。
  再実行はなし。
- place_calib_params.json の入力変数：logit(p_raw) と 2026-12-03 に確定済み
  （a=0.9164、b=-0.0308）。v2 は既定でこの値を使い、`--place-calib-json`
  で上書きできる。

## EXEC-REQUEST への回答

1. 12/5–6 開催分の集計（9系統比較・settled_source 内訳・オッズ欠損率）：
   本日午後、NL_HR 到着後にユーザー指示で実施する。
   スクリプトは PC へ配置・検証済みで実行準備は完了している。
2. keiba_v4_pipeline.py の実行：2026-12-02 に実施済みのため再実行なし
   （上記「要確認への回答」を参照）。

## 補足：DM 取り込み修正（2026-12-07 実施済み）

0B13 / 0B17 の速報 DM 取り込み失敗は jrvltsql の経路不整合が原因と確定し、
daily_update 経路へ 0B13・0B17 を追加して修正済み。本番 DB で実走検証済み
（0B13 imported 1,115・failed 0、0B17 imported 1,083・failed 0）。
次回同期から日次で自動取り込みされ、12/12–13 の予測では DM 特徴量が
初めて実値になる。quickstart 経路の失敗表示と同期 exit 1 は従来どおり残る
（上流側の不整合で実害なし）。
