# サキヨミ 根本改善スウォーム 独立検証・統合サマリー（2026-12-13 Antigravity）

## 結論

3 トラック（データ因果修復・特徴量拡張 / Pre-OOS＋決定的 GA 探索器 / 全システム監査＋安全強化パッチ）の全 8 成果物について、既存 `2026-12-13-antigravity-scorer-symmetric.patch` との併用を含め、**全項目を独立検証し 100% PASS** を確認した。

- **パッチ整合性**：3 パッチ単独および 3 パッチ同時適用とも `git apply --check` / `git apply` が競合ゼロで通過（すべて UTF-8 LF、BOM なし）。
- **Python テスト（Python 3.14 + NumPy、`-W error`）**：全 3 スイート **29 / 29 PASS**（警告ゼロ）。独立のサフィックス摂動テストで全 13 新規特徴量＋既存特徴量の未来リークゼロ、5/11/16 列レガシー出力のビット完全一致を確認。
- **Worker JS / Android Java 検証**：Node.js 構文＋挙動テスト PASS（1 Cron = 1 fetch、`/ingest` 検証・CSV サニタイズ、動的バージョン表示）、JDK 17 ＋ Android SDK 36 `javac` 全 5 クラスコンパイル PASS、`holdout.py` 予算カウント修正テスト PASS。
- **凍結ルール・セキュリティ・リポジトリ衛生**：本番モデル重み（`W_1M/W_5M/MU/SD/B`）・しきい値・出尽くし条件・深夜休止・`NTFY_TOPIC` プレースホルダーへの変更ゼロ。`projects/sakiyomi-src/` への直接改変ゼロ。秘密情報・個人情報検出ゼロ。

---

## 前提・制約と事実区分

### 確認済み事実（独立検証済み）
1. すべての成果物は `replies/sakiyomi/` 配下のみに配置されており、`projects/sakiyomi-src/` は無改変（`git status` で確認）。
2. 全 3 パッチは互いに編集ファイルが重複せず、順序を問わずクリーンに適用可能。
3. 既存の `scorer.py`（`--golden` 互換含む）・`ModelEngine.java`・`worker.js` の予測数理とルールしきい値は 1 ビットも変更されていない。

### 未検証事項（Muse VM / 実機側での確認が必要）
1. **実データ全 340 日（`2026-01-01〜2026-12-06`）に対する `build_metrics.py --dry-run`**：ローカル環境に実 zip 群が無いため未実測（合成 3 日間データで PAST/FUTURE/AMBIGUOUS 判定とゼロリークを実証済み）。
2. **実ゴールデンファイルでの `scorer.py --golden`**：実 JSON が VM 側のみに存在するため未実走（5 列入力での既存 16 キー完全一致は実証済み）。
3. **実発見窓（35 万本）での `preoos-ga.py` 所要時間・発見候補数**：合成データで `< 3s` 発見・リーク遮断・決定性を実証済み。
4. **Android 実機（Pixel 9）での APK 署名ビルド・PiP 動作**、および **Cloudflare KV の実書き込み数・Cron 起動秒分布**：コンパイルおよびモック実行までは実証済み。

---

## 成果物一覧（`replies/sakiyomi/`）

| トラック | ファイル名 | 役割・内容 |
|---|---|---|
| 既存（前提） | `2026-12-13-antigravity-scorer-symmetric.patch` | `scorer.py` 向け `symmetric: true` 対称ルール対応パッチ |
| Track 1 (`data-fixer`) | `2026-12-13-antigravity-metrics-features-fix.patch` | `build_metrics.py`（日次因果自動正規化＋2 分遅延バッファ＋価格中立 OI 列 16）＆ `features.py`（厳格因果 13 特徴量追加） |
| Track 1 (`data-fixer`) | `2026-12-13-antigravity-test-metrics-features-fix.py` | 上記パッチの単体テスト（11 ケース） |
| Track 1 (`data-fixer`) | `2026-12-13-antigravity-metrics-features-fix.md` | 設計・トレードオフ・VM 適用手順書 |
| Track 2 (`preoos-dev`) | `2026-12-13-antigravity-preoos-ga.py` | Pre-OOS 分割ゲート / 3×3 プラトー / Jaccard・19-24 JST 夜間純増 / 決定的グリッド＋GA 探索器 |
| Track 2 (`preoos-dev`) | `2026-12-13-antigravity-test-preoos-ga.py` | 上記モジュールの単体テスト（10 ケース） |
| Track 2 (`preoos-dev`) | `2026-12-13-antigravity-preoos-ga.md` | 設計・トレードオフ・VM CLI 手順書 |
| Track 3 (`sys-auditor`) | `2026-12-13-antigravity-worker-app-hardening.patch` | `worker.js` / Android 4 クラス / `holdout.py` の確定バグ・効率・安全性修正（6 ファイル） |
| Track 3 (`sys-auditor`) | `2026-12-13-antigravity-full-system-review.md` | 全システム監査（P0〜P2 確定欠陥）＆ 4 フェーズ根本改善ロードマップ |
| 統合 (`verifier`) | `2026-12-13-antigravity-swarm-master-summary.md` | 本検証統合サマリー |

---

## 独立検証結果（実測値）

| 検証カテゴリ | 実行内容 | 実測結果 |
|---|---|---|
| パッチ単独検証 | `git apply --check`（3 パッチ個別） | **3 / 3 PASS**（exit 0、すべて LF・BOM なし） |
| パッチ併用検証 | 一時コピーへ 3 パッチ同時 `git apply` | **PASS**（競合 0 件） |
| `test-scorer-symmetric.py` | Python 3.14 `-W error`（3 パッチ適用後） | **8 / 8 PASS**（0.052s、警告 0） |
| `test-metrics-features-fix.py` | Python 3.14 `-W error`（3 パッチ適用後） | **11 / 11 PASS**（1.445s、警告 0） |
| `test-preoos-ga.py` | Python 3.14 `-W error`（3 パッチ適用後） | **10 / 10 PASS**（2.741s、警告 0） |
| 独立因果・互換監査 | 17 列合成データで `k=50,350,960,1450` サフィックス摂動＋未改変 `features.py` 直接比較（5/11/16 列） | **PASS**（全 13 新規特徴量リーク 0、全レガシーキー完全一致） |
| 独立 Pre-OOS 境界監査 | UTC 境界 ms 厳密照合、未パッチ `scorer.py` 互換、空配列・離散ルール・centered プラトー | **PASS** |
| Worker JS 構文＆挙動監査 | `node --check`（v18.12.1）＋モック KV/fetch 実行＋凍結定数バイト照合 | **PASS**（1 Cron=1 fetch、`/ingest` 400・CSV サニタイズ、`v4.17.4` 表示、凍結定数・`NTFY_TOPIC` 不変） |
| Android Java コンパイル監査 | `javac`（JDK 17.0.21.1 ＋ Android SDK 36 `android.jar`、`-source 11 -target 11 -encoding UTF-8`） | **PASS**（全 5 ファイル成功、`ModelEngine.java` 差分 0） |
| `holdout.py` 監査 | `py_compile -W error` ＋ 19 `query` + 5 `gate7s` 予算境界テスト | **PASS**（`eligible (total 19/20)` → 20 件目で `total budget exhausted`、ResourceWarning 0） |
| セキュリティ・衛生監査 | `git status` ＋ 全新規ファイル秘密情報/PII パターン走査 | **PASS**（`projects/sakiyomi-src/` 変更 0、秘密情報検出 0） |

---

## 横断トレードオフと設計判断ポイント（Muse / Gemini 向け）

1. **`manifest.json` 再生成のタイミングと適用単位**
   - `scorer.py`・`features.py`・`holdout.py` は `manifest.json` の SHA-256 保護対象。パッチをバラバラに適用すると都度ハッシュ更新が必要になる。
   - *推奨*：discovery-loop 側の 3 ファイル（`scorer.py`, `features.py`, `holdout.py`）＋ `build_metrics.py` を一括適用し、データ再構築と合わせて `manifest.json` を 1 回で更新する。もし `worker.js` と Android アプリの安全修正だけを先行適用したい場合は、`git apply --exclude=projects/sakiyomi-src/discovery-loop/holdout.py replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch` で分離可能。
2. **先物 metrics の配信遅延バッファ（`--delay-min 2` vs `0`）**
   - `/futures/data/*` API（実測 >86 秒遅延）を前提とする限り `--delay-min 2` がライブ再現性上安全だが、短期（1m）シグナルの鮮度は落ちる。
   - *推奨*：まず Layer 1（OHLCV 完結・Coinbase Worker 即時実行可：`ret1m_z60`, `body_ratio`, `wick_asym`, `parkinson_ratio`, `vol_rel20`, `vwap_z20`, `bb_z20`, `vol_ratio`, `regime_id`）の対称 5m/1m ルールを `preoos-ga.py` で優先探索し、Layer 2（先物フロー）は日本リージョンからの `fapi/v1/klines`＋`openInterest` リアルタイム再構成（遅延 ~5 秒）整備後に `--delay-min 0` 系統として分離評価する。
3. **既存ルール凍結と P0 欠陥の分離**
   - 本スウォームではユーザー決定済みの本番ルールを一切変更していないため、監査で確定した **App v4.18.1 の単一ラッチ `BASELINE → GOLD_SUSTAINED` 飢餓（247 秒ロック）**、**Worker 未確定足評価**、**3 系統クールダウン不一致（240s / 180s 方向別 / 247s）**、および **`proposer.py` L175 の `conditions=None` バグ** は意図的にパッチ外（設計提案）としている。
   - *推奨*：次期スプリントで最優先に (a) `proposer.py` L175 / `loop.py` L42 修正、(b) App v4.19 のマルチ Tier ラッチ分離（`BASELINE` 実行中でも `GOLD_SUSTAINED` を即時昇格）、(c) 確定足基準のハイブリッド案D＋KV→D1 移行を検討されたい。
4. **新規 13 特徴量の `scorer.py` ホワイトリスト開放**
   - `metrics-features-fix.patch` は `features.py` に新規 13 特徴量を追加するが、`scorer.py` の `ALLOWED_FEATURES` は意図的に未開放（既存 `scorer-symmetric.patch` との独立性・多重検定抑制のため）。
   - *推奨*：データ再構築完了後、探索空間の膨張を防ぐため旧歪み列（`funding_z300`, `oi_z300`, `taker_ls_z300`）を探索候補から外しつつ、新規 OHLCV・価格中立列を段階開放する。

---

## Muse VM / デプロイ推奨適用手順（厳密順序）

```bash
# Step 1: 3 パッチの適用前チェック
git apply --check replies/sakiyomi/2026-12-13-antigravity-scorer-symmetric.patch
git apply --check replies/sakiyomi/2026-12-13-antigravity-metrics-features-fix.patch
git apply --check replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch

# Step 2: 3 パッチを適用（worker/app のみ先行する場合は --exclude で holdout.py を除外可）
git apply replies/sakiyomi/2026-12-13-antigravity-scorer-symmetric.patch
git apply replies/sakiyomi/2026-12-13-antigravity-metrics-features-fix.patch
git apply replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch

# Step 3: 単体テスト全 29 件の回帰確認 (-W error)
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 -B -W error replies/sakiyomi/2026-12-13-antigravity-test-scorer-symmetric.py
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 -B -W error replies/sakiyomi/2026-12-13-antigravity-test-metrics-features-fix.py
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 -B -W error replies/sakiyomi/2026-12-13-antigravity-test-preoos-ga.py

# Step 4: 実データ全 340日の因果自動判定ドライラン＆レポート目視確認
python3 projects/sakiyomi-src/discovery-loop/build_metrics.py \
  --delay-min 2 --dry-run --report-json /tmp/metrics_align_report.json

# Step 5: 発見窓・ホールドアウト JSON を因果正規化＋17列へ再構築
python3 projects/sakiyomi-src/discovery-loop/build_metrics.py --delay-min 2

# Step 6: manifest.json の SHA-256 ハッシュを再生成し、ゴールデンテストで本番一致を確認
# (更新対象: scorer.py, features.py, holdout.py, discovery_202601_08.json, holdout_202609_12.json)
python3 projects/sakiyomi-src/discovery-loop/scorer.py --golden

# Step 7: Pre-OOS + 決定的 GA 探索器のドライラン確認後、探索開始（results.jsonl 非破壊）
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 replies/sakiyomi/2026-12-13-antigravity-preoos-ga.py --dry-run
SCORER_DIR=projects/sakiyomi-src/discovery-loop \
  python3 replies/sakiyomi/2026-12-13-antigravity-preoos-ga.py \
    --tf 5m --regime 0 --seed 42 --generations 10 --pop-size 24 --max-evals 300 \
    --out /tmp/preoos_ga_low5m.json --rules-out /tmp/preoos_ga_low5m_rules.json

# Step 8: Worker デプロイ（既存の秘密 NTFY_TOPIC 差し替え手順を維持）＆ Android APK ビルド確認
```
