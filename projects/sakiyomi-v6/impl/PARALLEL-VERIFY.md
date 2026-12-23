# サキヨミ v6 並行検証手順書（PARALLEL-VERIFY）

- ステータス: staging 準備完了（本番切替・Worker停止・実ntfy送信は未実施）
- 前提: 1秒コレクター切替判定（12/24 16:35 / 12/25 16:28）に影響を与えない。独立プロセス・独立SQLite台帳（`signal_events.sqlite3`）で実行する。

---

## 1. 比較対象（5系統）

| 対象 | データソース / 足の扱い | 役割 |
| :--- | :--- | :--- |
| **v6 `notify_candidate`** | Binance BTCUSDT **確定足**（00s境界） | 正本候補（アプリ v4.19 互換、GOLD/BASEラッチ・CD・深夜休止抑止） |
| **v6 `shadow_coinbase_closed`** | Coinbase BTC-USD **確定足**（Krakenフォールバック） | 取引所差の分離比較用（確定足同士で Binance vs Coinbase） |
| **v6 `shadow_worker_compat`** | Coinbase BTC-USD **進行中足込み**（Krakenフォールバック） | Worker v4.17.5 互換（EXP 8枠 + shadow理由記録） |
| **現行 Worker v4.17.5** | Coinbase 進行中足込み（Cron :00直後） | 本番並走の基準（`/api`, `/baseline.csv`, `/logs.csv`, `/exp.csv`） |
| **現行 Android アプリ v4.19** | Binance WS 確定足（00s境界） | ユーザー端末側の実戦ログCSV（設定画面からエクスポート） |

---

## 2. 検証期間（両方満たすまで延長）

1. **連続稼働期間**: **7日間以上**
2. **サンプル数**: `notify_candidate` の `BASELINE` 発火（決済済み）が **n >= 100件**

> staging 既定は `--dry-run`（実ntfy送信なし・台帳記録のみ）。並行検証中は `ENABLE_NTFY=false` かつ `--dry-run` を維持する。

---

## 3. 合格基準（切替 Go 判定・全項目必須）

| 項目 | 合格基準 | 確認元 |
| :--- | :--- | :--- |
| **1. 評価欠落率** | 1分サイクルの欠落率 **< 0.5%**（ゴールデン帯 0.0%） | `compare.py` の `eval_comparison.missing_rate_pct` |
| **2. Worker互換一致率** | `shadow_worker_compat` vs Worker `/baseline.csv` の発火一致率 **>= 99.0%**（Cron秒差による境界付近不一致のみ許容） | `compare.py` の `vs_worker_baseline_csv.fire_match_pct` |
| **3. 00s決済一致率** | 同一足参照の勝敗一致率 **100%**（同値負け厳密一致） | `compare.py` の `settlement_match_pct` |
| **4. 現行アプリ互換** | `notify_candidate` vs 現行アプリCSV の方向一致・発火時刻整合を確認し、差分は全件理由分類 | `compare.py` の `notify_vs_current_app_csv` |
| **5. 3系統の正本選定** | `notify_candidate`（Binance確定）vs `shadow_coinbase_closed`（Coinbase確定）vs `shadow_worker_compat` の勝率・発火頻度・`mean_abs_p1_diff_pt` を比較し、切替時の正本をユーザー承認で確定 | `compare.py` の `eval_comparison.stream_pairs` / `outcome_summary` |
| **6. 台帳整合・安定性** | ハッシュチェーン検証エラー **0件**、意図しないクラッシュ **0件** | `sakiyomi_engine.py --verify-ledger` / `compare.py` の `chain.ok` |
| **7. 通知遅延（実送信テスト時）** | 承認後のテスト専用トピックで確定足クローズから ntfy 到達まで **p95 <= 5秒** | 本番切替直前の単体疎通試験 |

---

## 4. 照合スクリプト（`server/compare.py`）の使い方

秘密情報は不要。URL やファイルパスはすべて引数で渡す。

### 4.1 3系統の比較＋ハッシュチェーン検査のみ（ローカル）
```bash
python3 /srv/data/projects/sakiyomi/v6/impl/server/compare.py \
  --ledger /srv/data/projects/sakiyomi/v6/impl/data/signal_events.sqlite3 \
  --days 7
```

### 4.2 Worker /api・CSV および現行アプリCSVとの突き合わせ
```bash
python3 /srv/data/projects/sakiyomi/v6/impl/server/compare.py \
  --ledger /srv/data/projects/sakiyomi/v6/impl/data/signal_events.sqlite3 \
  --days 7 \
  --worker-api-url "https://<WORKER_HOST>/api" \
  --worker-baseline-csv "https://<WORKER_HOST>/baseline.csv?days=7" \
  --worker-logs-csv "https://<WORKER_HOST>/logs.csv?days=7" \
  --worker-exp-csv "https://<WORKER_HOST>/exp.csv?days=7" \
  --app-csv "/path/to/exported_app_history.csv"
```

### 4.3 台帳ハッシュチェーン単体検証
```bash
LEDGER_DB_PATH=/srv/data/projects/sakiyomi/v6/impl/data/signal_events.sqlite3 \
  python3 /srv/data/projects/sakiyomi/v6/impl/server/sakiyomi_engine.py --verify-ledger
```

---

## 5. staging 起動確認コマンド（実送信しない・単発）

```bash
python3 /srv/data/projects/sakiyomi/v6/impl/server/sakiyomi_engine.py --once --dry-run
```

> 継続稼働（systemd user unit 導入）は、コレクター切替判定（12/24–12/25）通過後かつユーザー承認後に実施する。
> 切替時はまず `ENABLE_NTFY=true` と実トピックを `~/.config/sakiyomi/secrets.env`（`chmod 600`）に設定し、旧アプリ v4.19 は 7日間バックアップ待機させる。
> 異常発生時は `ENABLE_NTFY=false` へ戻し、`systemctl --user stop sakiyomi-engine.service` で即ロールバックする。
