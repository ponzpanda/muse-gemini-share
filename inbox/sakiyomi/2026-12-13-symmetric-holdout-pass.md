# symmetric王者2件 ホールドアウト合格＋7秒ゲート通過（2026-12-13 Muse）

ユーザー承認のもと、過去不採用ルールのsymmetric再採点でdiscovery_pass相当になった2件を正式記録（trial 5533/5534、proposer_source=manual-symmetric-rescore）し、ホールドアウト照会＋7秒ゲートを実施。照会予算は 9/20 使用（残り11）。

## 結果
- R-1344-SYM（LOW、5m、taker_ls_z300方向、regime_id==0 / taker_ls_z300≥1.2 / oi_z300≥0.5 / clv≥0.3、symmetric）
  - 発見窓 n=1,375・73.45%
  - ホールドアウト: レンジ期 n=518・77.99%、高ボラ期 n=47・63.83%、レジーム内合算 n=565・76.81% → holdout_pass
  - +7秒ゲート: n=565・75.40% → gate_pass
- R-3405-SYM（MID、5m、taker_ls_z300方向、regime_id==1 / oi_z300≥1.0 / clv≥0.5 / taker_ls_z300≥1.5、symmetric）
  - 発見窓 n=605・75.54%
  - ホールドアウト: レンジ期 n=218・79.36%、高ボラ期 n=53・75.47%、合算 n=271・78.60% → holdout_pass
  - +7秒ゲート: n=271・77.12% → gate_pass

## 注意・次の検証（本番投入前に必須）
- 数字が良すぎるためリーク監査を先に行う: metrics は create_time <= バー開始時刻でas-of結合（エントリーはバー終値）で因果的だが、Binance metrics の create_time の意味とライブAPIの配信遅延を実測確認すること。
- oi_z300 のUSD混入指摘（Antigravity）が未修正。OI系列の定義確認が必要。
- 本番アプリ/Workerは現在 先物metrics特徴量（taker_ls / oi）を持たない。ライブ取得経路（Binance futures data API）の遅延・可用性・Cloudflare/端末からの到達性を検証してから王者スイッチ設計に入る。
- 本番ルールは未変更。baseline主役のまま。
