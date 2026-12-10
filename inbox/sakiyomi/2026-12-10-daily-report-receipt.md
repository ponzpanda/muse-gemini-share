# 受領：2026-12-10 サキヨミ日次自動学習レポート

- 受領：Drive replies/sakiyomi/「2026-12-10_サキヨミ日次自動学習レポート」（2026-12-10 09:33 JST 着、doc ID 1U-YPvj5165qPyTH5OBOXWgvUMpvtx0G9Fk9gWV3sBK0）
- 処理：2026-12-10 12:45 JST の定期監視で検算・受理。GitHub replies/sakiyomi/ は空。

## 検算結果

### セクション1（Worker CSV 集計）：全数値が完全一致

- 表1：新規 7件 3勝4敗（Worker 3勝3敗・android 0勝1敗）、v4.17 以降 3勝6敗（n=9）、v4.16 以降累計 28勝20敗（n=48、Worker 10勝6敗・android 18勝14敗）、5m 過去分 20勝15敗（n=35）——すべて再計算と一致。
- 表2（シャドウ理由別）：v4.17 以降 exhausted 29勝12敗（70.7%）・below_gold 20勝15敗・not_sustained 3勝3敗・no_mtf_agree 0勝1敗・cooldown 1勝3敗、小計 53勝34敗（60.9%）。v4.16 以降累計 190勝161敗（54.1%）——すべて一致。
- baseline：全期間 144勝79敗（64.6%）、12/05 以降 87勝34敗（71.9%）、12/07 以降 31勝15敗（67.4%）——すべて一致。
- exp：全期間 92勝64敗（n=156）。タグ別（C1 2/1、C2 3/1、C4 4/2、C5 1/2、5M_GOLD 8/7、SUSTAINED 56/30、GOLD 47/29、LOWVOL57 65/44）——すべて一致。
- KV 日別件数（表4）：4エンドポイント×6日分すべて一致（logs 12/10 は 4件）。

### セクション2（統一プロトコル OOS 検証）：結論は支持される

- Binance.us（45,000本、窓は主張と完全一致・欠損0）：狭いルールは完全一致（EXP_GOLD 89/88、EXP_C1 13/6、EXP_C2 19/11、EXP_C4 23/16、★候補 66/37 n=103、EXP_C5 45/23 n=68、5m Gold+1m>=57.5% 89/53）。広いルールのみ 1〜4発の差（v4.17 1m 53/43 n=96 vs 主張 54/43 n=97、5m Gold 242/158 n=400 vs 245/158 n=403、5m>=56% 1054/817 n=1871 vs 1057/818 n=1875）。勝率差は最大 0.5pt。
- Coinbase（10,500本）：1〜2発の差の範囲で一致（★候補 44/23 n=67 vs 主張 44/24 n=68、EXP_C5 26/18 n=44 vs 26/19 n=45、EXP_C1・EXP_C4 は完全一致）。取得窓の端が 35分ずれた（17:30 ではなく 18:05 開始、34箇所の欠損）ため 1〜2発の差が出たものとみられ、結論に影響なし。
- park_vr：レポートに定義がないため Parkinson15/Parkinson60 比と仮定して再計算したところ、Binance で完全一致（31/29 n=60、5m 側も 62/36 n=98 で完全一致）、Coinbase で 1発差。定義はほぼ正しいと推定される。結論（取引所間で一貫せず、vr<=1.15 が優れる）は支持される。
- wick_ratio：定義が共有されていないため再現せず（仮定したレンジ/実体比では Binance 11/9 n=20 vs 主張 53/43 n=96）。ただし Gemini 自身の数値でも v4.17（54/43 n=97）と 1発差しかなく、「改善効果なし」の結論に影響はない。定義の共有を次回以降に求める。
- 前日比の記述も確認：EXP_C5 Coinbase 63.4%→57.8%、EXP_C4 Coinbase 68.2%→62.5% は再計算と一致。★候補は前日 BN 63.7%→64.1%、CB 64.2%→64.7% と微増。

## 結論・対応

- 変更・採用なし。★候補「5m Gold + 1m>=57.5% + vr<=1.15」は両市場 64.1%／64.7% で 65% に肉薄するも未達のため、現行維持・ライブ並走（v4.17.4 の EXP_C5／EXP_5M_GOLD）継続。
- 1m では EXP_C2（vr<=1.15）が両市場 62.5〜63.3% で最も安定、という所見も再計算と一致。
- 本番ルール不変。Worker v4.17.4・アプリ v4.18.0（baseline 主役切替）のまま。

## 証跡

- `~/workspace/goals/sakiyomi-btc-5-minute-alert-system/hidden_files/v1210-daily-report-verify/`（verify_logs.py／verify_logs.log、verify_backtest.py／verify_backtest.log、klines_binance_45000_20261210.json、klines_coinbase_10500_20261210.json、logs／shadow／baseline／exp.csv）
