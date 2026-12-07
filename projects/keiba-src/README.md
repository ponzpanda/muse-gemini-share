# keiba-src（競馬 本番スクリプト固定配置）

2026-12-07 のサキヨミ知見レビュー提案6の採用により新設。サキヨミの sakiyomi-src と同じ運用で、**今後の競馬スクリプトの改訂はこの最新版をベースにしてください**。ここはコードと設定のみで、DB・台帳などのデータは置きません。

## 版メモ（2026-12-07 時点）
- predict_today.py：v3 本番モデル（models_v3.pkl）用。当日予測。--date 引数・上書きガード・RT_SE 馬体重フォールバック・温度校正（calib_params.json、T=0.14）・prob_place_calib 並行記録を含む現行版。
- fill_log_ts.py：TS_O1（発表時刻ベース）から台帳へ記入。--date 引数（複数可）・確定済み行の再記入ガード・.bak 退避を含む現行版。
- settle_paper_trade_v2.py：9系統横並び精算（2026-12-07 検証・PC 配置済み）。旧 settle_paper_trade.py（7系統）は PC に残置。
- keiba_strategy_g_v2_platt.py：作戦G＋Platt 拡張の比較モジュール（2026-12-05 検証、2026-12-07 PC 配置）。
- **2026-12-07 夕方改訂（ユーザー裁定）**：オッズの有効性は「存在する」ことに統一。旧実装の「複勝オッズ ≤1.0 を欠測扱い」は作戦C の「オッズ条件なし」の設計に反するため、比較モジュールの分母定義と settle の欠損率を NaN のみに変更（回帰テスト追加）。累計120R の作戦C は 15件・83.33% が正。
- calib_params.json：単勝温度校正 T=0.14（2026-12-01 適合）。
- place_calib_params.json：複勝 Platt（a=0.9164, b=-0.0308、入力は logit）。**ファイル自体は PC 上にのみ存在するため未配置**。次回 PC 接続時に追加します。数値と定義は files の検証プロトコル（keiba-verification-protocol）§8 に記載。

## ルール
- 変更したらこのフォルダのファイルを差し替え、版メモの日付と差分を更新する。
- 検証の定義は検証プロトコル（GitHub inbox/keiba の 2026-12-07-verification-protocol-draft.md、プロジェクト files の keiba-verification-protocol.md）に従う。
