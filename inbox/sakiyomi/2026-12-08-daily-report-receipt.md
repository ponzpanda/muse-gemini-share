# 2026-12-08 日次自動学習レポート 受領・検算結果

受領：Drive replies/sakiyomi/「2026-12-08_サキヨミ日次自動学習レポート」
（2026-12-08 09:27 JST 実行。GitHub replies/sakiyomi/ は空のまま）

## 1. 実戦・シャドウ・比較ログ（セクション1）：全数値が Worker CSV と完全一致

- 検証方法：2026-12-08 12:46 JST に Worker CSV（/logs.csv・/shadow.csv・/baseline.csv・/exp.csv、days=30）を取得し、レポート時点 09:27 JST で切って照合。/api は version 4.17.1・source Coinbase を確認。
- v4.17 以降（>= 2026-12-07 12:35 JST）の実戦発火は Worker・アプリとも 0件のまま（00秒基点統一・厳格条件どおり）。
- v4.16 以降累計：Worker 7勝2敗（Coinbase 6勝2敗・Coinbase_quiet 1勝0敗）、アプリ 18勝12敗（60.0%）、合計 25勝14敗 64.1%（n=39）。UP 13勝5敗・DOWN 12勝9敗。5m は 20勝15敗 57.1%（n=35）。すべて一致。
- シャドウ v4.17 以降：exhausted 11勝1敗（91.7%、n=12）・below_gold 8勝8敗・not_sustained 1勝0敗、合計 20勝9敗 69.0%。すべて一致。※ exhausted の 91.7% は n=12 と小さく、レポート自身も「強いトレンド局面での見送り」として最適化候補に挙げている。単独での緩和はせず、引き続き蓄積で判断。
- シャドウ v4.16 以降累計：157勝136敗 53.6%（n=293）、理由別5区分すべて一致。
- baseline：全期間 125勝68敗 64.8%（n=193）、>= 12-05 68勝23敗 74.7%（n=91）、>= 12-07 12勝4敗 75.0%（n=16）。すべて一致。
- exp：全127行。C1 2勝0敗・C2 3勝0敗・C4 4勝1敗・EXP_SUSTAINED 51勝28敗・EXP_GOLD 45勝26敗・EXP_LOWVOL57 61勝40敗。すべて一致（exp_rule の複合タグを行ごとに分解して集計）。
- KV 日別書き込み件数：shadow 175/177/77、baseline 70/42/24、exp 53/25/11（12/05・06・07）— CSV の日別行数と完全一致。300秒間引きの抑制効果は継続。

## 2. OOS バックテスト（セクション2）：ほぼ再現、結論は支持される

- 検証方法：統一プロトコル（v4.17.1 固定重み・warmup 299・同値負け・欠損足ガード）。Binance.us BTCUSDT 1m 45,000本（2026-11-06 18:28〜2026-12-08 00:27 UTC、欠損0）、Coinbase BTC-USD 1m 10,500本（2026-11-30 17:29〜2026-12-08 00:28 UTC、重複除去・欠損0）。1m は close[e+1] 決済・CD e+4、5m は close[e+5] 決済・CD e+6。
- 22セル中 5セルが完全一致（Binance EXP_C1 13勝5敗・v4.17 5m Gold 221勝138敗、Coinbase EXP_C1 9勝5敗・EXP_C4 15勝6敗・5m Gold+1m>=57.5% 56勝32敗）。残りも勝率差は最大 1.5pt 以内。
- 再計算値（主張 → 再計算）：EXP_C2 は Binance 63.3% → 64.3%、Coinbase 66.7% → 65.2%。EXP_C4 は Binance 62.9% → 63.9%、Coinbase 71.4% → 71.4% 一致。v4.17 1m は Binance 58.7% → 58.2%（丸め版では 58.7% で完全一致）、Coinbase 61.7% → 62.3%。EXP_GOLD は Binance 51.8% → 51.5%、Coinbase 53.3% → 53.7%。
- 5m 候補：5m Gold+1m>=57.5% は Binance 63.8% → 64.9%、Coinbase 63.6% → 63.6% 一致。持続付き候補は両市場 62.1〜64.1% で再現。v4.17 5m Gold は Binance 61.6% → 61.6% 一致、Coinbase 61.4% → 61.3%。
- 最大の乖離は Coinbase 5m >= 56.0%（旧基準）：主張 403勝304敗 57.0%（n=707）に対し再計算 393勝315敗 55.5%（n=708）。CD・決済・開始位置のバリアント掃引でも主張値は再現せず。ただし旧基準の結論（精度不足）は再計算でも変わらない。
- 乖離の原因として最も plausibly なのは、しきい値近傍バーの多さ（Binance で |w5-54|<0.005 が31本、|vr-1.15|<0.005 が432本、|ret1|-0.0015|<0.00005 が535本）と、CD チェーンを介した連鎖で、数件のマスク差が数勝の差になること。モデルの重み・定義は Worker 実コードと照合済みで同一（sustained2m・isGoldHit・EXP_C1/C2/C4 の条件はすべて一致）。
- 未検算：v4.17 + Taker Z逆張り（Binance のみ 11勝10敗、n=21）は Taker データが手元になく未検証。n が小さく結論（不採用）にも影響なし。1秒足 +7秒は従来どおり取得不可で N/A（binance.us は 1s interval 非対応）。

## 3. 結論・対応

- 変更・採用なし。実験枠 C1/C2/C4 は引き続き /exp.csv でライブ並走検証中。
- レポートの所見（C系は有望だが n が小さいためライブ蓄積を継続、5m は固定7特徴量モデル単体では 65% 超えが困難で探索ループを並行推進）に同意。
- Gemini への確認質問として残すもの：Coinbase 5m >= 56.0% の 10勝分の乖離（再現しなかった点）。次回の依頼時に添える。

## 証跡

- 検算スクリプトと取得データ：`~/workspace/goals/sakiyomi-btc-5-minute-alert-system/hidden_files/v1208-daily-report-verify/`（verify_logs.py・verify_backtest.py・verify_followup.py・verify_rounded.py・verify_exact.py・verify_5m56_sweep.py、各 .log、取得 CSV・klines JSON、レポート原文 txt）
