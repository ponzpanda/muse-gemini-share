# `build_metrics.py` 因果修正・価格中立 OI 拡張 ＆ `features.py` 独立特徴量アップグレード設計書（2026-12-13）

## 結論
- Binance Data Vision 先物 `metrics` 日次 CSV の 5分未来リーク（`2026-07-01〜2026-11-15` の `create_time` 仕様反転）を、日付ハードコードなしで構造的に封じる **日次自動因果検証＋配信遅延バッファ (`build_metrics.py`)** と、価格混入・8h ステップ崩壊・L/S 非対称を修正しつつ Coinbase Worker 互換の OHLCV 独立特徴量を追加する **特徴量拡張 (`features.py`)** をパッチ化した。
- 本番モデル重み・しきい値・合格基準・既存 29 特徴量の出力は **1ビットも変更しておらず**、`scorer.py --golden`（5列 OHLC 入力）および `2026-12-13-antigravity-scorer-symmetric.patch` と完全互換。
- 全 11 件の単体テスト（`python -W error`）および `git apply --check` が全件通過した。

### 成果物一覧（`replies/sakiyomi/`）
1. `2026-12-13-antigravity-metrics-features-fix.patch` — `projects/sakiyomi-src/discovery-loop/build_metrics.py`・`features.py` 向け UTF-8 LF unified diff
2. `2026-12-13-antigravity-test-metrics-features-fix.py` — Python 3 + numpy 単体テスト（11 ケース、`-W error` 対応）
3. `2026-12-13-antigravity-metrics-features-fix.md` — 本設計書

---

## 前提・制約
- **対象範囲**: `projects/sakiyomi-src/discovery-loop/build_metrics.py` と `features.py` のパッチのみ。`scorer.py` の `ALLOWED_FEATURES` 開放や `manifest.json` 更新、実データ JSON の再構築は Muse VM 側で明示的に実施する前提。
- **不変条件**: 本番 1m/5m モデル（`W1/W5/MU1/MU5/SD1/SD5/B1/B5`）、レジーム境界（`REGIME_Q1/REGIME_Q2`）、合格基準、既存 29 特徴量の厳密出力、および `scorer.py --golden` 互換を一切壊さない。
- **時間規律（bar-open）**: 現行 `build_metrics.py` と同一の「バー `e` の開始時刻 `t[e]` 時点で公開済みの値のみ採用（`available_time + pub_delay_ms <= t[e]`）」を厳守する。

---

## 1. `build_metrics.py` 修正内容とトレードオフ

### 1.1 日次自動因果判定（`detect_day_alignment` / `load_futures_klines`）
- **仕組み**: 日次 `metrics` zip ごとに `data/raw/futures` および `holdout-data/raw/futures` から読み込んだ先物 1分足 klines（`open_time`, `volume`, `taker_buy_volume`）と照合し、`sum_taker_long_short_vol_ratio` と以下 2 窓の Pearson 相関を算出する。
  - 過去窓 `[T-5m, T)`（`r_past`）: `r_past >= 0.85` かつ `r_past - r_future >= 0.30` → **`PAST`（`shift = +0m`）**
  - 未来窓 `[T, T+5m)`（`r_future`）: `r_future >= 0.85` かつ `r_future - r_past >= 0.30` → **`FUTURE`（`shift = +5m`）**
  - いずれも満たさない場合 → **`AMBIGUOUS`**
- **判定不能時の挙動（`--on-ambiguous`）**:
  - `raise`（既定・fail-closed）: 例外送出して無音リーク混入を防止。
  - `warn`: `RuntimeWarning` を出し、保守側（`+5m`）へ倒す。
  - `skip`: `RuntimeWarning` を出し、当該日を除外（as-of 結合では NaN 扱い）。
- **トレードオフ**:
  - 利点: Binance 側が将来またサイレントに `create_time` 定義を変えても自動で検知・正規化できる。
  - 欠点: 実行時に先物 1m klines の読み込み（数秒）が必要になり、metrics 単独ディレクトリだけでは `raise` モードが通らない。

### 1.2 ライブ API 配信遅延バッファ（`--delay-min`、既定 `2.0` 分）
- **根拠（確定事実）**: `2026-12-13-antigravity-champion-review.md` の実測で、Binance `/futures/data/takerlongshortRatio`・`/futures/data/openInterestHist` は 5分足確定から **>86 秒** の配信遅延が確認済み。
- **仕様**: `effective_time = create_time + shift_ms + pub_delay_ms` に対し、bar-open 規律 `effective_time <= t[e]` で結合する。既定 `2.0` 分（120秒）により、バー開始時点で最低 120秒、エントリー判定時刻（バー終値 `t[e]+60s`）時点で最低 180秒の安全余裕を確保。
- **トレードオフ**:
  - 利点: `/futures/data/*` 系のライブ遅延を過大評価（空想の即時取得）するリスクを封じられる。
  - 欠点: もし将来 `fapi/v1/klines`＋`fapi/v1/openInterest` のリアルタイム再構成（遅延 0〜5秒）へ切り替える場合は `--delay-min 0` で再構築が必要（CLI 引数で切替可能とした）。

### 1.3 価格中立 OI 列（列 16: `sum_open_interest`）追加と後方互換
- 既存列 `0..15` の順序・意味は一切変更せず、末尾に **列 16（`oi_btc` = 契約数建て `sum_open_interest`）** を追加（全 17 列）。
- `extend()` は 11列新規 JSON・旧16列 JSON・17列再実行 JSON のいずれにも冪等に上書き適用できる（旧 5タプル呼び出しも 16列で後方互換維持）。

---

## 2. `features.py` 特徴量アップグレード（新規 13 特徴量）

既存 29 特徴量は計算式・出力とも完全不変。新規 13 特徴量はすべて **厳格因果（先頭未観測区間を未来値でバックフィルしない `_ffill_strict` / `_rolling_z_strict`）** で実装した。

| 列要件 | 特徴量名 | 定義（厳格因果） | 目的・修正対象 | 推奨 symmetric 分類（将来 `scorer.py` 開放時） |
|---|---|---|---|---|
| `>=5` (OHLC) | `ret1m_z60` | `ret1m / rstd60`（`production_model` と同一 60本標本標準偏差） | ボラ水準に応じた 1m リターン正規化 | `SIGN`（方向ソース可） |
| `>=5` (OHLC) | `body_ratio` | `\|c - o\| / (h - l)`（値幅 0 時は `0.0`） | 12/12 日次検証と一致する実体比 | `INVARIANT` |
| `>=5` (OHLC) | `wick_asym` | `(下ヒゲ - 上ヒゲ) / (h - l)` in `[-1, 1]` | 反発・拒否ヒゲの方向付き検出 | `SIGN`（方向ソース可） |
| `>=5` (OHLC) | `parkinson_ratio` | `Parkinson(15) / Parkinson(60)`（`ln(h/l)^2` 由来） | 12/10 日次検証と一致するレンジボラ比 | `INVARIANT` |
| `>=6` (OHLCV) | `vol_rel20` | `vol / mean(vol, 20)` | 出来高クライマックス／薄商い判定 | `INVARIANT` |
| `>=6` (OHLCV) | `vwap_z20` | `(c - VWAP20_tp) / std20(c)`（`tp=(h+l+c)/3`） | 大口約定帯乖離（Coinbase 6列と完全同一定義） | `SIGN`（方向ソース可） |
| `>=11` (Phase1) | `dbasis_1m` | `basis[e] - basis[e-1]` | 先物-現物スプレッドの瞬間変化 | `SIGN`（方向ソース可） |
| `>=11` (Phase1) | `cvd_div5m` | `z60(CVD5 / Vol5) - ret5 / (sqrt(5)*rstd60)` | 成行努力と価格結果の吸収ダイバージェンス | `SIGN`（方向ソース可） |
| `>=16` (Phase2) | `oi_btc_chg60` | 60本前の契約数 OI 変化率（列16優先、無ければ `oi_value/c`） | USDT 建て OI の価格混入除去 | `SIGN` |
| `>=16` (Phase2) | `oi_btc_z300` | 契約数 OI の 300本厳格 Z スコア（同上フォールバック） | 価格中立 OI の定常水準 | `SIGN` |
| `>=16` (Phase2) | `log_taker_ls_z300` | `z300(log(taker_ls))` | `buy/sell` 比率の右裾偏り解消・完全対称化 | `SIGN`（方向ソース可） |
| `>=16` (Phase2) | `funding_chg` | 直前の 8h 確定 funding との差分（raw rate、`1e-4=1bps`） | 資金調達率の変化方向をイベント単位で抽出 | `SIGN` |
| `>=16` (Phase2) | `funding_z_events` | 直近 90 確定イベント（≒30日、最小3回から拡大）の Z スコア | `funding_z300` の 37.5% 区間ゼロ崩壊を根本解消 | `SIGN`（方向ソース可） |

### 設計上のトレードオフ
1. **`vwap_z20` で `quoteVol` ではなく典型価格 `(h+l+c)/3 × vol` を採用**:
   - 利点: `quoteVol` を持たない Coinbase Worker（6列 OHLCV）と発見窓（Binance）で 100% 同一の数式になり、本番展開時の乖離リスクがない。
   - 欠点: Binance 1m 足内部の約定偏りによる微小差（通常 < 0.2bps）は無視される。
2. **`funding_z_events` で「値変化＋5分グレース付き 8h 境界」ハイブリッド検出を採用**:
   - 利点: Binance の `0.0001` クランプ連続（同一レートが複数回連続する局面）を漏れなく 1 イベント計上しつつ、`calc_time` が数ミリ秒遅れて次分（`00:01`）に反映される場合の二重計上も防げる。また `min_events=3` の拡大窓→90回ローリングにより、96日間のホールドアウト冒頭 30日が丸ごと NaN になる欠損を回避した。
   - 欠点: 最初の 30日間（イベント数 3〜89回）は標本数が 90 未満のため分散推定がやや粗い。
3. **`funding_z300`・`oi_chg60`・`oi_z300`・`taker_ls_z300` を置換せず併存**:
   - 利点: 過去ログとの比較可能性・既存テスト完全互換を維持できる。
   - 欠点: 特徴量数が増えるため、次期探索で `scorer.py` のホワイトリストを開く際は旧歪み列（`funding_z300`, `oi_z300`, `taker_ls_z300`）を探索対象から外して多重検定空間を抑えるのが望ましい。

---

## 3. 検証結果（事実のみ）

実行環境: Python 3.14 + NumPy（`python.exe -W error`、警告ゼロ）。

1. **パッチ適用検証**:
   - `git -C D:\agy-workspace\muse-gemini-share apply --check replies/sakiyomi/2026-12-13-antigravity-metrics-features-fix.patch` → **exit 0（競合・警告なし）**
   - `2026-12-13-antigravity-scorer-symmetric.patch` との併用 `git apply` → **exit 0（競合ゼロ）**
2. **単体テスト（`2026-12-13-antigravity-test-metrics-features-fix.py`、11/11 PASS、1.63s）**:
   - `PAST` / `FUTURE` / `PAST` 3日間合成データで自動判定 `['PAST', 'FUTURE', 'PAST']`・`shift_min=[0, 5, 0]`・`r_past>0.999` / `r_future>0.999`、および `delay=2m` / `delay=0m` 双方でのゼロ未来リークを確認。
   - 判定不能日の `on_ambiguous="raise"`（例外送出）・`"warn"`（`RuntimeWarning`＋保守側 `+5m`）・`"skip"`（除外）および CLI `--dry-run --report-json` を確認。
   - `extend()` による 11列→17列、旧16列→17列上書き、再実行冪等性、旧5タプル互換を確認。
   - `oi_btc_chg60` / `oi_btc_z300` の価格中立性（価格 +20% で厳密 `0.0`）と 16列／col16-None フォールバックを確認。
   - `funding_z_events` が 8h 窓の 350分目でも崩壊せず手計算値と `1e-11` 以内で一致すること、同一レート連続・1分遅れ反映の非二重計上、および 90 イベント窓の古いイベント押し出しを確認。
   - `log_taker_ls_z300(1/tk) == -log_taker_ls_z300(tk)`（`atol=1e-11`）の厳密対称性と `ret1m_z60`・`body_ratio`・`wick_asym`・`parkinson_ratio`・`vol_rel20`・`vwap_z20`・`dbasis_1m`・`cvd_div5m` の手計算一致を確認。
   - 17列データに対する **サフィックス摂動テスト**（`k=350, 750, 1200` 以降の全列改変、および先頭全 NaN col16 の未来出現テスト）で全特徴量の `0..k` が **1ビットも不変** であることを確認。
   - 修正前 `features.py` との直接比較で 5列（16キー）・11列（22キー）・16列（29キー）の全既存特徴量が **ビット完全一致**、かつ `scorer.py` 併用テスト（`test-scorer-symmetric.py` 8/8 PASS）も通過。

---

## 4. 未確認事項・Muse VM での適用手順

### 未確認事項
- Muse VM 上の実データ全 340 日（`2026-01-01〜2026-12-06`）に対する `build_metrics.py --dry-run` の全数実行は、当方ローカルに実 zip 群が無いため未実測（`2026-07-01〜2026-11-15` の 138 日が `FUTURE`、それ以外が `PAST` と判定される見込みだが、実行時に `--report-json` で全数ログを確認すること）。
- 実ゴールデンファイル（`klines_binance_45000_20261205.json` / `klines_coinbase_10500_20261205.json`）での `python3 scorer.py --golden` 実走は Muse VM 側で実施要（5列入力での全既存キー完全一致は合成データで確認済み）。

### Muse VM での推奨適用手順
```bash
# 1. パッチ適用
git apply replies/sakiyomi/2026-12-13-antigravity-metrics-features-fix.patch

# 2. 単体テスト実行 (-W error)
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 -W error replies/sakiyomi/2026-12-13-antigravity-test-metrics-features-fix.py

# 3. 実データ全 340日の因果自動判定ドライラン＆レポート保存
python3 projects/sakiyomi-src/discovery-loop/build_metrics.py \
  --delay-min 2 --dry-run --report-json /tmp/metrics_align_report.json

# 4. 判定結果を確認後、発見窓・ホールドアウト JSON を 17列へ再構築
python3 projects/sakiyomi-src/discovery-loop/build_metrics.py --delay-min 2

# 5. manifest.json のハッシュ更新後、ゴールデンテスト確認
python3 projects/sakiyomi-src/discovery-loop/scorer.py --golden
```
