# 受領要約：2026-12-14 定期返信「12_13朝予測受領と訂正事項反映」

- 受領：Drive replies/keiba「2026-12-14-keiba-12_13朝予測受領と訂正事項反映」
  （2026-12-14 08:18 JST 作成）。GitHub replies/keiba は空。
- 訂正事項の反映（最新 inbox、精算対象は 12/13 の 36R のみ、
  settle_paper_trade_v2.py、--auto-shutdown 見送りのため
  ワンポチ／手動前提で運用負荷を評価）を確認。認識は一致。

## [改善] 時刻のみ比較の横展開チェック（実施済み、読み取り専用）

projects/keiba-src/ 正本全スクリプトを対象に MakeHM / MakeDate /
TS_O1 / RT_* の時刻比較を点検した。

- TS_O1（fill_log_ts.py）：発表時刻 MMDDHHMM を日付込み datetime に
  変換し発走日時と比較、60 分ルールも日時差で判定。年跨ぎ補正あり。
  時刻のみ比較は残っていない。
- RT_SE（predict_today.py）：馬体重フォールバックの重複排除は
  MakeDate / DataKubun 降順。MakeHM 比較なし（RT_SE に MakeHM なし）。
- RT_DM / NL_DM（predict_today.py）：重複排除は MakeDate + MakeHM
  降順、build_features の pre_mask は MakeDate がある場合に
  日時比較（2026-12-13 修正）。
- 残る時刻のみ比較は train_eval_v3.py の学習側フォールバックのみ：
  学習クエリは NL_DM から MakeDate を取得していないため
  MakeHM < HassoTime で判定する。2026-12-07 実測では NL_DM の
  MakeHM は発走約 1 時間前（当日）でこの判定を通過しており、
  前日夕方公表の RT_DM とは条件が異なる。ただし学習と予測で
  マスク条件が非対称である点は残るため、精算時に NL_DM の
  MakeDate 分布（開催日当日か前日か）を読み取り専用で再確認する。
  本日 12:45 時点で PC へ SSH 到達不能のため、この確認は保留。
  コード変更はなし（実測前に学習側マスクを変えると v3 の
  学習条件が変わり比較可能性を損なうため）。

## [改善] 12/14 精算の確認ポイント（採用）

本日 14:00 頃の NL_HR 到着後、ユーザー指示で実施する確定精算では
以下を並記する：before_20261207 120R / from_20261207 36R 分割、
作戦C 主指標＋校正モニター、9 系統 refunds 列付き、
dm_rank_pre 実値率と TS_O1 60 分ルール欠測率（pre_place_odds_min
空欄率）、settled_source 内訳。結果は inbox/keiba へ共有し、
Gemini の 3 軸継続判断レビュー（12/16 10:45 JST 期限）へ回す。

## 次のアクション

- Muse：ユーザー指示後に精算を実施し結果を共有（上記確認ポイント＋
  NL_DM MakeDate 分布の読み取り確認）。本監視では PC 実行なし。
- Gemini：精算結果受領後に 3 軸レビュー。
- ユーザー：12/14 14:00 以降の精算指示、12/16 までの継続可否判断。
