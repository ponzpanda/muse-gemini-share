# Pre-OOS 分割ゲート・3x3 閾値プラトー・Jaccard/夜間純増・決定的グリッド/GA 探索器 実装報告

## 結論

2026-12-10 設計見直し受領文書（`inbox/sakiyomi/2026-12-10-architecture-review-receipt.md`）で最優先採択された 4 機能（**Pre-OOS 内部検証分割ゲート**、**3x3 閾値プラトー感度チェック**、**Jaccard 重複度＋19:00-24:00 JST 夜間純増スコアラー**、**決定的グリッド＋GA 探索器**）を、既存 `scorer.py`（`symmetric: true` 対応パッチ適用後を含む）を一切改変せず・ホールドアウトに触れずに差し込める独立モジュールとして実装し、全 10 件の単体テストを `-W error` で通過させた。

### 成果物一覧（`replies/sakiyomi/`）

1. `2026-12-13-antigravity-preoos-ga.py` — Python 3 + numpy 単体動作モジュール兼 CLI
2. `2026-12-13-antigravity-test-preoos-ga.py` — 包括的単体テスト（10 テスト）
3. `2026-12-13-antigravity-preoos-ga.md` — 本設計・検証レポート

---

## 前提・制約・事実整理

### 確認済み事実
- 現行探索ループは `scorer.py` の発見窓基準（`2026-01..08` で勝率 ≥ 65%、`n >= 100`、`permutation_p95` 通過）をそのまま `results.jsonl` へ記録し、`holdout.py` が `verdict == "discovery_pass"` のルールのみをホールドアウト照会（予算上限 20 回、系統上限 5 回）に通す構造である。
- 2026-12-10 受領文書では以下が最優先採択されている：
  - **Pre-OOS 分割**：学習窓 `2026-01..06` / 1 日 Embargo / 事前検証窓 `2026-07..08`、ゲート「Train ≥ 65% & `n >= 70` & `permutation_p95` 通過 → Pre-Val ≥ 62% & `n >= 20`」。
  - **決定的探索（グリッド＋GA）**：木構造なし・AND 最大 4 条件・既存 `scorer.py` 流用・`results.jsonl` と `seen`（`canonical_hash`）共有。
  - **Jaccard 重複度評価**：発火時刻の重複率算出、双子ルール除外、`unique_hits` 加点。
- `features.py` の全特徴量の最大ルックバックは `regime_id` の 1,440 本（24 時間）、その他は 300 本（5 時間）であり、1 日（1,440 分 = 86,400,000 ms）の Embargo を挟むと Train 末尾発火の決済（最大 +5 分）およびクールダウン（最大 +6 分）だけでなく `regime_id` 窓も Pre-Val 開始時刻と完全に分離される。
- 日本標準時（JST）には夏時間がなく、目標時間帯 **19:00-24:00 JST** は常に **10:00-15:00 UTC**（`10:00 <= UTC < 15:00`）と厳密一致する。

### 制約（厳守事項）
- `projects/sakiyomi-src/` 配下の既存コードは直接改変しない。
- ホールドアウトデータ（`holdout_202609_12.json` / `holdout_log.jsonl`）は一切参照・変更しない。
- 凍結済み合格基準（`scorer.CRITERIA` / `holdout.py` の最終合格基準）および `golden_test` を変更しない。
- 追加外部依存なし（Python 3 標準ライブラリ + `numpy` のみ）。

### 未検証事項（Muse VM 側での実データ確認が必要）
- 本検証環境には実データ `discovery_202601_08.json`（35 万本規模）が配置されていないため、実データ上での発見候補数・実行時間・ベースラインとの実 Jaccard 分布は **未検証**（合成データおよび単体テストでアルゴリズム・境界・リーク防止を検証済み）。

---

## 設計詳細とトレードオフ

### 1. Pre-OOS 内部検証分割ゲート（`evaluate_preoos` / `PreOOSConfig`）
- **分割定義（UTC epoch ms）**：
  - Train: `[2026-01-01T00:00:00Z, 2026-07-01T00:00:00Z)`（かつ決済時刻 `t_fire + horizon_ms <= val_start_ms` を保証）
  - Embargo: `[2026-07-01T00:00:00Z, 2026-07-02T00:00:00Z)`（`embargo_n` として件数のみ記録し、Train / Pre-Val の双方から厳密除外）
  - Pre-Val: `[2026-07-02T00:00:00Z, 2026-09-01T00:00:00Z)`
- **ゲート条件（設定変更可）**：
  - Train 通過：`n >= 70`, `winrate >= 0.65`, `scorer.permutation_p95` 通過
  - Pre-Val 通過：`n >= 20`, `winrate >= 0.62`
  - 補助指標：UTC 月別内訳（`monthly`）、発火月数（`active_months`）、単月最大集中度（`max_month_share`）、および Pre-OOS 通過時の全発見窓 `discovery_pass` 該当判定（`full.discovery_pass`）。
- **トレードオフ**：
  - *利点*：多重検定による「発見窓だけ偶然 65%」の勝者の呪い（Winner's Curse）を、残りホールドアウト予算を消費する前に遮断できる。
  - *欠点*：Train が 8 ヶ月→6 ヶ月に縮小するため、もともと発火密度が低い LOW レジーム専用ルール等では `train_min_n=70` / `val_min_n=20` が厳しくなり偽陰性が増える可能性がある（CLI オプション `--train-min-n` / `--val-min-n` で調整可能とした）。

### 2. 3x3 閾値プラトー感度チェック（`check_threshold_plateau` / `PlateauConfig`）
- **仕様**：
  - `regime_id`, `exhausted`, `dir_agree`, `sustained`, `dir1_up`, `dir5_up` および `op == "=="` の離散条件を除いた連続数値条件から最大 2 軸（`max_axes=2` → 最大 3×3 = 9 セル）を選び、閾値を既定 `±10%` 摂動して `scorer.evaluate(..., strict_time=True)` で再評価する。
  - 判定基準（既定）：中心セル `n >= 10`、有効セル率 ≥ 60%（3×3 では 6/9 セル以上）、有効セルの `min_winrate >= 0.60`、`mean_winrate >= 0.62`、`center_winrate - min_winrate <= 0.06`。
  - `t_range=(train_start_ms, train_end_ms)` を渡すことで Train 窓内のみでプラトー判定でき、Pre-Val への間接リークを防げる。
- **トレードオフ**：
  - *利点*：特定小数点（例：`bb_z20 >= 2.05` だけ突出）への過学習スパイクを機械的に棄却できる。
  - *欠点*：既定の相対摂動（`v * (1 ± 0.10)`）は `w1 >= 57.5` のように 50 基準の確率特徴量では振れ幅（51.75〜63.25）が大きくなる。必要に応じて `PlateauConfig(perturb_mode="centered")` を選べば基準中心（`w1/w5=50`, `taker_ratio=0.5`, 比率系=`1.0`）からの差分 ±10% に切替可能。また 3〜4 個の連続条件を持つルールでは上位 2 軸のみを 3×3 展開する（計算量 O(9) 維持のため）。

### 3. Jaccard 重複度 & 19:00-24:00 JST 夜間純増スコアラー（`compute_overlap_and_night_metrics` / `evaluate_rule_overlap`）
- **仕様**：
  - 既定の参照ルールは現行ベースライン（`w1>=56, w5>=53, dir_agree==1, exhausted==0`, 1m）。
  - **バー一致 Jaccard** (`jaccard_bar`): `|A ∩ B| / |A ∪ B|` と純増 `|A \ B|`。
  - **クールダウン窓 Jaccard** (`jaccard_cooldown`): 各発火時刻 `t` が占有する `[t, t + (W-1)分]`（1m なら `W=4`、5m なら `W=6`）の和集合に対する Jaccard。`W=1` で `jaccard_bar` と厳密一致する。
  - **クールダウン窓外純増** (`marginal_unique_cooldown`): 参照発火のいずれからも前後 `W` 分未満に重ならない候補発火数（`np.searchsorted` で $O(|A|\log|B|)$ 算出）。
  - **19:00-24:00 JST 夜間純増/日** (`marginal_night_cooldown_per_day`): `10:00 <= UTC < 15:00` の窓外純増発火数を日数（データセットの UTC 日数または明示指定日数）で除算。`jaccard_cooldown >= 0.70` は `is_twin=True`（双子ルール）としてマークする。
- **トレードオフ**：
  - *利点*：ユーザーの「19〜24 時 JST に 4〜5 件/夜」目標に直結する純増寄与を探索と選定に直接組み込める。
  - *欠点*：単一の参照ルール（ベースライン）との比較が既定。複数王者を並走させる段階では、既存王者群の発火時刻和集合を `ref_fire_t` に渡して逐次追加評価する運用が必要（関数インターフェースはすでに任意の `ref_fire_t` 配列を受け付ける設計）。

### 4. 決定的グリッド＋GA 探索器（`DeterministicRuleExplorer` / `ExplorerConfig`）
- **仕様**：
  - **Stage 1（決定的グリッドシード）**：`ALLOWED_FEATURES` の候補グリッドから 1 条件（＋指定時 `regime_id == k`）のルールを系統生成し、`model1m/5m` およびゼロ中心特徴量の順張り/逆張り方向を網羅的に初期評価。
  - **Stage 2（決定的 GA）**：エリート保存 + トーナメント選択（k=3）+ AND 条件交叉（1〜4 条件）+ 5 種突然変異（隣接閾値シフト / 条件追加 / 条件削除 / 特徴量置換 / 方向・TF 変更）。全乱数は `np.random.default_rng(seed)` に統一し、同一条件で bit-identical な再現性を保証。
  - **自動対称化 & 重複排除**：`scorer.py` が `symmetric: true` パッチ適用済みであり、かつ条件に符号/単位特徴量（`SYMMETRIC_SIGN_FEATURES | SYMMETRIC_UNIT_FEATURES`）が含まれる場合は自動で `"symmetric": true` を付与（不変特徴量のみなら未付与で `precheck` 準拠）。全候補を `scorer.canonical_hash` で照合し、`results.jsonl` 既出分およびミラー重複分は `scorer.evaluate` 呼び出し前にスキップする（重複評価 0 件）。
  - **リーク防止適応度（既定 `fitness_uses_preval=False`）**：Stage 1〜2 の進化適応度は **Train 窓のみ**（ベイズ縮小勝率 `prior_strength=20`、標本充足度、条件数簡潔性、Train 月別広がり、Train 夜間純増ボーナス、Train 双子ペナルティ）で計算し、Pre-Val には一切触れない。Stage 3 で上位 `top_k_finalists` 件に対してのみ Pre-OOS ゲート + Train 限定 3×3 プラトー + 全発見窓 Jaccard/夜間純増を実行し、標準ルール JSON 配列（`recommended_rules`）を出力する。
- **トレードオフ**：
  - *利点*：LLM 無料枠枯渇による探索停止の単一障害点を解消し、Pre-Val への選択バイアス混入も構造的に遮断できる。
  - *欠点*：固定グリッド上の閾値探索のため、グリッド外の極端な閾値や特徴量間の非線形結合（比・積など）は表現できない。また `discovery_202601_08.json`（約 35 万本）では 1 回の `scorer.evaluate` に数十〜数百 ms 要すると推測されるため、`--max-evals` を 200〜500 程度に区切って夜間バッチ実行するのが現実的。

---

## Muse VM での CLI 利用例

> **前提**: 対称ルール（`symmetric: true`）探索を有効化するため、`scorer.py` に `replies/sakiyomi/2026-12-13-antigravity-scorer-symmetric.patch` が適用済みであることを推奨（未適用でも非対称探索・`--dry-run` は動作する）。

```bash
# 1. ヘルプ確認
python3 2026-12-13-antigravity-preoos-ga.py --help

# 2. 接続・分割境界・既存 results.jsonl 重複件数のドライラン確認（データ未読込・安全）
SCORER_DIR=/path/to/discovery-loop \
  python3 2026-12-13-antigravity-preoos-ga.py --dry-run

# 3. 合成データによる自己診断（埋め込み対称ルールの発見確認）
SCORER_DIR=/path/to/discovery-loop \
  python3 2026-12-13-antigravity-preoos-ga.py --synthetic-test --seed 42

# 4. 本番発見窓での LOW レジーム (regime_id == 0) 5m 決定的探索（results.jsonl 変更なし）
SCORER_DIR=/path/to/discovery-loop \
  python3 2026-12-13-antigravity-preoos-ga.py \
    --tf 5m --regime 0 --seed 42 \
    --generations 10 --pop-size 24 --max-evals 300 --top-k 15 \
    --out /tmp/preoos_ga_report_low5m.json \
    --rules-out /tmp/preoos_ga_rules_low5m.json

# 5. 出力された推奨ルールを既存 scorer.py で正式採点する場合（1件ずつ個別 JSON にして渡す）
#    ※ 本モジュール自体は results.jsonl へ一切書き込まないため安全にレビュー可能
```

---

## 検証結果（確認済み）

実行環境：Windows / Python `3.14.5` / `numpy 2.4.6` / `-W error`（警告を即エラー扱い）。
`scorer.py` には一時スクラッチ領域で `2026-12-13-antigravity-scorer-symmetric.patch` を適用して検証し、元リポジトリ `projects/sakiyomi-src/` への変更は 0 件。

| 検証項目 | コマンド / 内容 | 結果 |
|---|---|---|
| 単体テスト（本モジュール） | `python.exe -W error 2026-12-13-antigravity-test-preoos-ga.py` | **10 / 10 PASS** (2.881s) |
| 既存対称 scorer テスト | `python.exe -W error 2026-12-13-antigravity-test-scorer-symmetric.py` | **8 / 8 PASS** (0.057s) |
| CLI `--dry-run`（パッチ済み & 未パッチ） | `scorer_supports_symmetric` 自動判定・境界時刻検算 | **PASS** (exit 0) |
| CLI `--synthetic-test --seed 42` | 110 評価 / 重複評価 0 件（59 件スキップ）/ 推奨 5 件発見 | **PASS** (`0.6122s < 3.0s`) |

### 単体テストで証明した 5 要件＋追加検証
1. **Pre-OOS 過学習棄却 vs 持続ルール通過**: Train 75% (`n=80`, `perm_pass=True`) かつ Pre-Val 50% (`n=30`) の過学習ルールを `preoos_fail_preval` で棄却し、Pre-Val 80% (`n=30`) の持続ルールを `preoos_pass`（`full.discovery_pass=True`, `active_months=2`）で通過。
2. **1 日 Embargo 厳密除外**: `2026-07-01T00:00Z / 12:00Z / 23:59Z` の 3 発火をすべて `embargo_n=3` として Train/Pre-Val 双方から除外。さらに `embargo_ms=0` 時でも決済時刻が Pre-Val へ侵入する Train 末尾 5m 発火を遮断することを確認。
3. **Jaccard & 19-24 JST 純増の厳密一致**: `10:00Z (=19:00 JST)`, `14:59Z (=23:59 JST)` を含み `15:00Z (=00:00 JST)`, `09:59Z (=18:59 JST)` を除外する境界条件、手計算 `jaccard_bar = 1/8`, `jaccard_cooldown = 7/26`, `marginal_night_cooldown_per_day = 1.0`、および `BASELINE_RULE` との実評価重複が完全一致。
4. **3×3 プラトー検出**: 9/9 セル高勝率（min ≥ 70%）の頑健ルールを `plateau_pass=True`、中心のみ高勝率で周辺が崩れる一点スパイク（min < 45%）を `plateau_pass=False` と判定。
5. **決定的 GA 発見性能・重複 0 件・リーク遮断**: 埋め込み対称ルールを **0.61 秒（< 3 秒）**・重複ハッシュ **0 件**・同一 seed 完全再現で発見。さらに Pre-Val 価格を破壊しても既定モード（`fitness_uses_preval=False`）の進化適応度と候補集合が 1 ビットも変化しないことを実証。
