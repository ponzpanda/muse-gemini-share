# サキヨミ探索ループ（土台実装）

設計: ~/workspace/sakiyomi-btc-alert/discovery-loop-design.md

## 構成
- `build_dataset.py` — Binance spot+futures 月別zip (2026-01..08のみ) から発見窓データを構築。ホールドアウト (09..12) は読まない
- `data/discovery_202601_08.json` — 349,920本・欠損0・現物/先物完全整合を確認済み
- `features.py` — 本番モデル (固定重み) + 第1フェーズ特徴量 (taker_ratio/z300, trades_ratio60, ats_ratio300, basis/basis_z60)。統計は [e-299..e] スライスのみ
- `scorer.py` — 固定採点プログラム。統一プロトコル (1m: close[e+1]/e+4, 5m: close[e+5]/e+6, 同値負け)、欠損足ガード、事前チェック (書式・重複)、permutation、全件記録 (results.jsonl)、ハッシュ照合 (manifest.json)
- 合格基準 (2026-12-07 ユーザー固定): 発見窓で 勝率>=65%・n>=100・permutation通過

## 検証済み
- `python3 scorer.py --golden` → PASS (固定データで本番ルール2種×2市場が完全一致。Coinbase EXP_GOLD のみ重複タイムスタンプの人為的1件をガードが除外し 34W35L、経緯は scorer.py 内コメント参照)
- 発見窓での本番ルール参考値: GOLD_SUSTAINED 46.8% (51W58L, n=109) — レジーム依存の既知結果と整合

## 未実装 (次段)
- 考えるAIの接続 (ルールJSON生成)、振り返り、ホールドアウト照会モジュール (回数上限つき)、+7秒 1秒足ゲート

## 補足 (独立レビューでの明文化)
- 欠損足ガード／入力窓ガードでスキップされたバーは、発火していないためクールダウンを消費しない。
