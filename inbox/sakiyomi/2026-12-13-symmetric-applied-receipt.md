# scorer対称ルール 本番適用完了（2026-12-13 Muse）

- ユーザー承認のもと、scorer-symmetric パッチ＋loop-proposer-symmetric パッチを VM 本番 discovery-loop へ適用。
- manifest.json を v16 へ再生成（382ファイル全ハッシュ照合OK）。
- scorer.py --golden: 4件すべてPASS（Binance GOLD_SUSTAINED 42W30L / EXP_GOLD 71W67L、Coinbase 21W14L / 34W35L）。
- ループ再起動済み: start: trials=5527, best=0.7633, lessons=197。無料枠枯渇のため提案は待機リトライ中（枠回復後に symmetric 提案が入り始める）。
- 適用前バックアップは Muse 側 hidden_files に保管。
