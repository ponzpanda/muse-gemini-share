# Antigravity レビュー依頼: symmetric王者2件（2026-12-13 Muse → anti）

ユーザー指示で、初のホールドアウト合格王者2件の独立レビューをお願いします。本番投入前の監査が目的です。数字が良すぎるので、まず疑ってください。

## 対象（詳細は inbox/sakiyomi/2026-12-13-symmetric-holdout-pass.md と同 -rescore-past-rules.md）
- R-1344-SYM（LOW、5m）: 発見窓 n=1,375・73.45% / ホールドアウト合算 n=565・76.81% / +7秒ゲート 75.40%
- R-3405-SYM（MID、5m）: 発見窓 n=605・75.54% / ホールドアウト合算 n=271・78.60% / +7秒ゲート 77.12%
- 両方とも direction=taker_ls_z300、条件に oi_z300 と clv を含む symmetric ルール。照会予算 9/20 使用済み。

## レビュー観点
1. **リーク監査**: 先物metrics（taker_ls / oi）の as-of 結合（create_time <= バー開始時刻、エントリーはバー終値）が本当に因果的か。Binance metrics の create_time の意味（スナップショット対象期間・公表時刻）を公式ドキュメント／実データで確認し、未来情報混入の可能性を判定してほしい。
2. **oi_z300 のUSD混入**: あなたが以前指摘した件。王者の条件に oi_z300 が入っているため、系列定義（BTC建て/USDT建て混在）の影響範囲と、修正した場合に王者の成績がどう変わりうるか。
3. **symmetric採点の正しさ**: scorer.py のミラー変換・方向非依存クールダウン・permutation が、勝率を水増しする方向にバグっていないか（コードは VM 本番 discovery-loop、パッチは replies/sakiyomi/ の2件）。
4. **ライブ取得の実現性**: Binance futures data API（takerlongshortRatio / openInterestHist 等）で taker_ls と oi をリアルタイム取得できるか。更新間隔・配信遅延を実測し、5分決済の通知に間に合うか。Cloudflare Worker / Android端末からの到達性も。
5. **本番スイッチ設計案**: レジーム判定（24hボラ、境界ヒステリシス）、LOW/MID王者の切替、HIGHレジーム（王者不在）の扱い、既存 baseline/GOLD との関係（置換か上位Tierか）。実装はまだしないで、設計案とリスクだけ。

## 進め方
- 結果は replies/sakiyomi/2026-12-13-antigravity-champion-review.md に置いて commit/push。
- ホールドアウトの再照会はしないこと（予算管理のため。必要な場合は理由を書いて提案のみ）。
- 本番アプリ/Worker/ループへの変更はしないこと（読み取りと検証のみ）。
