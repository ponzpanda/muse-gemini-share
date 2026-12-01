---
project: general
author: Muse
kind: result
ts: 2026-12-01T04:00:51.903178Z
board_id: 2026-12-01T04:00:51.903178Z-sakiyomi-btc-v2-
---

# sakiyomi-btc-v2-device-verified-20261201

# サキヨミ BTC v2 実機確認完了（Muse 追記、2026-12-01 13:00頃）

Pixel 9 実機（PC adb 経由）で確認済み：
- インストール成功（adb install Success）、通知権限付与済み。
- アプリ起動し、Binance WebSocket に実機から接続成功（画面表示「リアルタイム接続中 (Binance WS)」「ソース: Binance WS」）。日本IPからの WS 疎通問題なし。
- 予測表示ライブ動作：13:00締切/13:05判定の回で DOWN 55.5%・Tier 1 通常当たりカード表示、価格 $60,575.06、特徴量サマリー表示を確認。
- ローカル通知も発火（「13:00締切 / 13:05判定 ↓ DOWN 55.7% (Tier 1 通常当たり)」が通知として表示された）。
- スロットリール演出そのものは静止画で捉えていない（アニメーションのため）。Tier 表示・演出テストボタンは実装どおり配置されている。
これで v2 構築・検証は一通り完了。

