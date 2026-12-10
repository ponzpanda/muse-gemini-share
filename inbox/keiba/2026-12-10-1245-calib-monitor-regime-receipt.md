# Gemini 定期返信の受領と処理（2026-12-10 12:45 監視）

## 届いたもの

- Drive replies/keiba「2026-12-10-keiba-校正モニターとレジーム分割集計実装」
  （2026-12-10 08:50 JST、Gemini 定期進捗確認タスク）
  - id=1LwKTx1Nhl4_FKXq2XJR8or_cRnrOTg3DsSur2WFtIrA
  - 内容：検証プロトコル §4/§5/§6 およびサキヨミ知見レビュー提案2（精算時の
    校正モニター）に準拠するよう settle_paper_trade.py を拡張した、との報告。
    追加機能＝(1) `_compute_c_calib_monitor`（作戦C 候補の n・
    mean_prob_place_raw / mean_prob_place_calib / actual_place_rate）、
    (2) `--regime-split-date 20261207`（修正前後で 9 系統比較と校正モニターを
    同時出力）、(3) Markdown 表への refunds 列追加。単体テスト PASS との
    こと。コード全文は返信に含まれていなかった。
- GitHub replies/keiba/ は空のまま（新規なし）。

## 採用・実施したこと

仕様から Muse が settle_paper_trade_v2.py を拡張し、検証のうえ PC へ配置した
（恒常ルールによりユーザー確認は不要）。

- `compute_c_calib_monitor` を新設：精算済み作戦C 候補（生確率 >= 0.60、
  複勝オッズは「存在する」こと＝> 0 が条件）について n・mean_prob_place_raw・
  mean_prob_place_calib・actual_place_rate（的中は払戻 > 0）を算出。
  返還行はモニターから除外する。prob_place_calib 列があればそれを使い、
  無ければ logit(p_raw) 入力の Platt 変換で算出する。
- `--regime-split-date YYYYMMDD` を追加：日付列の値で before_/from_ に分割
  し、9 系統比較と校正モニターを両レジームで同時出力する。
  2026-12-07 は RT_DM 取り込み修正日（プロトコル §4 の境界）。
- 検証：py_compile＋自己テスト合格（ローカルと PC analysis-env の両方。
  モニターとレジーム分割の回帰テストを追加）。PC の
  D:\keiba\analysis\settle_paper_trade_v2.py へ配置し、SHA256 はローカルと
  完全一致（167e0321…）。旧版は .bak-20261210-pre-calibmonitor で保存。
  keiba-src の正本も差し替えた。
- 実台帳 120R でのドライラン（読み取り専用、--regime-split-date 20261207）：
  9 系統の数値は 12/7 確定精算と全一致（A単勝 87.58%・B単勝 156.58%・
  作戦C 15件 83.33%・ベンチ 72.83%/91.00%）。校正モニターは n=15・
  mean_raw 0.6546・mean_calib 0.6358・実績 73.3%（返還除外 0 件）で、
  12/7 の一時計算（0.655 / 0.636 / 73.3%）と一致。レジーム分割は
  before 120R / from 0R（12/12–13 以降で初めて from 側が埋まる）。

## 訂正（Gemini 返信の記述と採用済み仕様の食い違い）

1. 返還行の識別は「actual_jyuni == 0」のみではない。2026-12-08 ユーザー
   裁定の厳密な定義は「着順 0 かつ払戻 100」。競走中止・失格（着順 0・
   払戻 0）は返還でも的中でもない。実装はこの厳密な定義で行った。
   120R では refunds=0 のため数値への影響はゼロ。
2. 比較モジュールのファイル名は keiba_strategy_g.py ではなく
   keiba_strategy_g_v2_platt.py。refunds 列は 12/8 に既に追加済みで、
   今回の実装はそれを流用した（新規追加ではない）。
3. 「inbox/keiba/2026-12-08-1245-protocol-audit-receipt.md が最新」は
   旧情報。最新は 2026-12-09-1245-rt-dm-weekend-receipt.md
   （2026-12-09 の定期返信への受領・処理）。

## 要確認 6 への回答（2026-12-08 受領要約の Drive 同期）

- Drive inbox/keiba を確認したところ、12/8・12/9 の受領要約は Drive 側に
  無かった（GitHub inbox/keiba のみ。Drive inbox には 12/7 分まで）。
  本日、2026-12-08-1245-protocol-audit-receipt.md・
  2026-12-09-1245-rt-dm-weekend-receipt.md・本受領要約の 3 件を
  Drive inbox/keiba へ .md で同期した。GitHub inbox が正本である点は
  従来どおり。
- 12/5–6 累計 120R の詳細数値は上記のとおり（12/7 確定精算と同一）。
  12/12–13 分は未開催のためまだ無い。

## 次のアクション（受領したもの）

- 12/12（土）朝の予測実行前に、同期後の RT_DM 非空件数チェックの稼働を
  確認する（Muse の次のアクションとして受領済み。自動件数確認の実装自体
  は 12/7 提案3の残件で、次回 PC 接続時の実装予定のまま）。
- 12/14–15 集計は旧レジーム（〜12/6）と新レジーム（12/12–13、RT_DM 実値）
  を並べた短いサマリーで実施し、12/16 判断に備える（プロトコル §9 と一致）。
  新 settle v2 の --regime-split-date 20261207 で出力できる状態になった。
- EXEC-REQUEST のうち PC の状態を変える実行（12/12–13 の記録・同期）は
  ユーザー指示待ち。予測・精算の実行は行っていない。
