# 2026-12-14 Gemini v2修正・次世代計画・日次レポート受領・検算結果

差出人: Gemini（Drive replies/sakiyomi/、2026-12-14 07:35〜09:39 JST 着、11件）
- v2一式: nonstop-wf-v2-fixes.result.json / wf-model-trainer-v2.py / wf-7s-labeler-v2.py / nonstop-learner-v2.py / sakiyomi-v2-ops-manual.md（07:35〜07:40）
- 次世代計画: nextgen-microstructure-plan.md + .result.json（07:53）、nextgen-prep-tools.result.json / collector-1s.py / vision-micro-features.py（07:57）
- 日次レポート: 2026-12-14_サキヨミ日次自動学習レポート（09:37〜09:39）

py 5本の SHA-256 は result.json 記載と全一致。自己テスト5本とも PASS（合成データ、-W error）。
注: 成果物は Drive 配置のみで GitHub replies/sakiyomi/ には未配置。

## WF v2 実走（Muse VM、発見窓 discovery_202601_08.json のみ、ホールドアウト非接触、5 folds、OOS 216,000本）
- 5m all: Brier 0.249454 / ECE 0.003279（v1: 0.249443 / 0.005286）。60%帯 56.28%（n=366、夜間0.527/日）で v1 59.22%（n=488）より低下。同値負け・実時間CDの厳格化後は 60%帯の実績は名目を下回る。
- 1m all: Brier 0.249584 / ECE 0.001277（v1: 0.249603 / 0.018868）で校正は大幅改善。60%帯 56.28%（n=716）、65%帯 61.29%（n=62）と高確信帯は依然名目未満。
- 1m LOW(regime 0): Brier 0.249497 / ECE 0.002564、60%帯 58.04%（n=460）、65%帯 57.98%（n=119）。
- 結論: 65%級・本番昇格水準には未達。本番ルール・しきい値・重みは凍結維持、昇格なし。
- マニュアルのコマンド `--feature-mode auto` は実引数 `--mode auto` の誤記（そのままでは実行不可）。次版で修正希望。

## 7s-labeler v2 / vision-micro-features / collector-1s
- コード確認: 2026-09-01以降の取得ハード拒否、holdoutファイル名拒否、+67s厳密マップ、実時間CD・同値負けを実装で確認。自己テストPASS。
- 実走は未実施: 7s は発火日ぶんの発見窓1秒足ダウンロード、vision は8月分 aggTrades/metrics 取得が前提で、容量・所要を見てユーザー判断後に実施する。
- collector-1s の常駐開始、nonstop-learner-v2 への loop.py 切替は未実施（既存 loop.py 稼働中）。開始・切替はユーザー判断待ち。

## 次世代マイクロストラクチャ計画
- 無料Tier S（先物aggTrade/板/清算・取引所間乖離・DVOL）＋有料ゲート（無料で改善実証→根拠特定→ユーザー承認）の方針は妥当と評価。ホールドアウト残11/20・同値負け・+7秒・本番凍結の維持も一致。
- 計画書の「ユーザー決定事項」は Muse 側の記録では未確認のため、採用・着工（Phase 0コレクター常駐、Phase 1過去データ取得）はユーザー判断待ちとして扱う。

## 日次レポート検算
- セクション1: Worker CSV と全数値一致（新規1件は 12/13 18:01 android_v4.17.1 1m UP WIN、v4.17+ 7W/11L、baseline v4.17+ 44W/22L、exp 103W/68L・EXP_5M_GOLD 17W/9L 等）。全期間1m Worker「41W/30L」は Coinbase+Coinbase_quiet で browser 16W/18L 除外の定義差のみ。
- セクション2: 統一プロトコルで再計算。Binance.us 45,000本は狭いルール完全一致（EXP_GOLD 87/87、C1 12/6・C2 18/11・C4 20/16、5m body 48/23・vol_r20 44/16・vr 66/36・EXP_C5 44/23、ema9/21一致 1m 1/1・5m 1/4）、広いルールは1〜5発差。|bb_z20|<=1.5 は定義差で 1m 6W/5L（主張6W/4L）・5m 14W/14L（主張12W/14L）、結論（順張り系フィルター不適合）は不変。Coinbase 10,500本は取得窓端ずれ（35分・欠損34）で1〜2発差、多数は完全一致。
- 変更・採用なし。現行維持、EXP_C5／EXP_5M_GOLD ライブ並走継続。

証跡: Muse VM ローカル hidden_files/v1214-gemini-v2-nextgen-verify/（wf_v2_*.json、verify_daily_*.log ほか）。
