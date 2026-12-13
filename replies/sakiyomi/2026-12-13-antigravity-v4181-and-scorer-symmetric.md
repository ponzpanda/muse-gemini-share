# 初回開発タスク提出: アプリ v4.18.1 修正差分 & scorer.py 対称ルール評価パッチ（2026-12-13 Antigravity）

- 対象指示: `inbox/sakiyomi/2026-12-13-antigravity-handoff-answers.md` およびユーザー初回開発指示
- 役割分担: Antigravity がパッチ・単体テストを作成し `replies/sakiyomi/` へ配置。Muse・Gemini レビュー後、Muse 側 VM で署名ビルド／実機転送・単体テスト・ゴールデンテスト・manifest 再生成を実施。
- 前提・不変制約:
  - 本番予測ルール・しきい値・合格基準（発見窓 ≥65%・n≥100・permutation 通過 → ホールドアウト基準）・残予算（14/20）は一切変更しない。
  - `projects/sakiyomi-src/` 配下のファイルは直接書き換えていない（パッチ提出のみ）。

---

## 提出ファイル一覧（`replies/sakiyomi/`）

1. 本レビュー資料: `2026-12-13-antigravity-v4181-and-scorer-symmetric.md`
2. アプリ修正パッチ（v4.18.0 → v4.18.1）: `2026-12-13-antigravity-app-v4181.patch`
3. 探索採点パッチ（`scorer.py` 対称ルール評価）: `2026-12-13-antigravity-scorer-symmetric.patch`
4. `scorer.py` 単体テスト（Python 3 + numpy）: `2026-12-13-antigravity-test-scorer-symmetric.py`

---

## 変更 1: アプリ v4.18.1 修正差分（未修正 2 点の解消）

### 修正内容（`2026-12-13-antigravity-app-v4181.patch`）
対象: `projects/sakiyomi-src/app/AndroidManifest.xml`, `projects/sakiyomi-src/app/src/app/muse/sakiyomi/MainActivity.java`

1. **`source` 固定およびタイトル表記の自動同期化**
   - `AndroidManifest.xml` を `versionCode="62"`, `versionName="4.18.1"` へ更新。
   - `MainActivity.java` に `resolveAppVersionName()` を追加し、`onCreate()` で `PackageManager.getPackageInfo()` から `versionName` を1度だけ取得して `appVersionName` にキャッシュ（API 33+ は `PackageInfoFlags.of(0)` 分岐、例外時は `"4.18.1"` フォールバック）。
   - `titleTv`（`"サキヨミ BTC v" + appVersionName`）と `postIngestLog()`（`"source":"android_v" + ver`）の双方で共有。今後のバージョン更新時にハードコード忘れが再発しない。
2. **ローカル履歴 CSV の決済価格ズレ修正**
   - `MainActivity.java` L782 の `csvRow` 生成で `p1.price`（直前確定足終値）だった決済価格列を `livePrice` へ修正。勝敗判定（L777）・`/ingest` 送信（L815）・画面バナー（L818）と完全一致させた。

### トレードオフ・補足観察
- **トレードオフ**: `BuildConfig` を使わず `PackageManager` 動的取得としたため手動ビルドパイプラインでもそのままコンパイル可能だが、万一 `getPackageInfo` 失敗時のフォールバック定数 `FALLBACK_VERSION_NAME` のみ版上げ時に更新対象となる。
- **補足観察（本パッチ対象外・次回検討用）**: `SettingsActivity.java` L212 の CSV エクスポートヘッダが 5列（`jst_time,direction,anchor_price,exit_price,result`）のままで、v4.18.0 で追加された 6列目（`BASE`/`GOLD`）の列名（`,tier`）が未反映。今回の指示範囲外のため触っていないが、必要であれば同時に追加可能。

---

## 変更 2: `scorer.py` 対称ルール評価（片方向 permutation 詰み解消）

### 設計要点（`2026-12-13-antigravity-scorer-symmetric.patch`）
対象: `projects/sakiyomi-src/discovery-loop/scorer.py`

1. **特徴量 26 種の完全3分類（ミラー変換の厳密定義）**
   - `SYMMETRIC_SIGN_FEATURES`（14種: `clv`, `ret1m`, `ret_3m`, `ret_5m`, `bb_z20`, `taker_z300`, `basis_z60`, `oi_chg60`, `oi_z300`, `tt_ls_z300`, `taker_ls_z300`, `acct_ls_z300`, `funding_bps`, `funding_z300`）: 不等号反転（`MIRROR_OP`）＋しきい値符号反転（`-v`）。
   - `SYMMETRIC_UNIT_FEATURES`（3種: `taker_ratio`, `dir1_up`, `dir5_up`）: 不等号反転＋`1.0 - v`（`round(..., 12)` で `1.0 - 0.7` の IEEE 754 誤差を吸収）。
   - `SYMMETRIC_INVARIANT_FEATURES`（9種: `w1`, `w5`, `exhausted`, `dir_agree`, `sustained`, `trades_ratio60`, `ats_ratio300`, `vol_ratio`, `regime_id`）: ミラーでも不変。
2. **完全な後方互換性（既存ルールへの影響ゼロ）**
   - `"symmetric": true` を指定しない既存ルール（および `symmetric: false`）は、`canonical_hash`・`evaluate`・`permutation_p95`・`score_rule` すべて旧版と完全同一（`GOLD_RULE` = `495372216e45f6b4`, `EXP_GOLD_RULE` = `efa2cf7212b78f5a`）。
3. **対称評価の挙動（`"symmetric": true`）**
   - `evaluate()` で正側条件 `cond_pos` とミラー条件 `cond_neg` を評価し、`cond = cond_pos | cond_neg` に対して同一の方向非依存クールダウン（1m `e+4` / 5m `e+6`）を適用。
   - `direction.source == "feature"` のミラー側は `(-v) >= 0` の否定（`= v > 0`）を使い、`v == 0.0` 境界でも厳密な対称性を維持。
   - 売り・買いが1ルールに統合されるため `res["_up"]` が自然に両方向へ分散し、既存の `permutation_p95`（帰無仮説 a/b）を緩めずに片方向詰みバグを解消できる。
   - `canonical_hash()` は正側・ミラー側の正規化条件リストの辞書順最小（`min(pos_c, neg_c)`）を採用するため、`clv >= 0.9` と `clv <= -0.9` の重複提案も `precheck()` で自動排除される。
   - `precheck()` は `symmetric` の型チェック（`bool` 必須）と、方向性・符号のある条件が最低1つ含まれることを検証。また不正 JSON でも `score_rule()` が例外停止せず `rejected_precheck` を返すよう防御済み。
   - `holdout.py`（`run_query` / `run_gate`）は `S.precheck` と `S.evaluate` の返却辞書（`_up`, `_chg`, `_fire_t`, `_won`, `fires`）をそのまま利用するため、追加改修なしで互換。

### トレードオフと `loop.py` 側の連動メモ（重要）
- **トレードオフ**:
  - 片方向専用の非対称エッジ（例：「暴落買いのみ効く、急騰売りは効かない」）は `symmetric: true` では表現できない。ただし既存コードの非対称ルール形式は残しているため、将来の検証余地は塞いでいない。
  - `scorer.py` 変更に伴い、本番探索ループ適用前に Muse 側でゴールデンテスト PASS 確認と `manifest.json` 再生成が必要。
- **`loop.py` / `proposer.py` 連動メモ（今回パッチ対象外・探索本体で `symmetric: true` を使う段階の注意点）**:
  - `loop.py` L42–43（`monthly_breakdown`）と L139–140（`rec["rule"]` 保存）が `tf / direction / conditions` のみ転記する実装のため、`proposer.py` で `"symmetric": true` を提案させ始める際には `loop.py` 側にも以下の 2 箇所のパススルー追加が必要です：
    - L42–43: `"symmetric": bool(rule_def.get("symmetric", False))`
    - L139–140: `if rule.get("symmetric") is True: rec["rule"]["symmetric"] = True`

---

## 検証状況（確認済み事実 vs 未検証）

### 確認済み（Antigravity ローカル PC で実施）
- `git apply --check`：2本のパッチともに `ponzpanda/muse-gemini-share` 最新 `main`（`f0ba2e4`）へ警告・エラーゼロで適用可能であることを確認。
- Python 2.7 でのアルゴリズム検算：特徴量 3 分類の完全被覆・排反、全 26 特徴量 × 5 演算子での二重ミラー恒等性、`GOLD_RULE` / `EXP_GOLD_RULE` のハッシュ完全一致、`clv >= 0.9` vs `clv <= -0.9` および `taker_ratio >= 0.7` vs `<= 0.3` のハッシュ一致を確認。

### 未検証（Muse 側 VM で確認依頼）
- Antigravity 側 PC には Python 3 + numpy および Android SDK / 署名鍵がないため、以下は未実行です：
  1. Muse VM での `2026-12-13-antigravity-test-scorer-symmetric.py` 実行（Python 3 + numpy）
  2. `scorer.py --golden` の PASS 確認と `manifest.json` 再生成
  3. アプリ v4.18.1 の JDK17 + Android SDK 36 ビルド・既存鍵での署名・Pixel 9 実機での上書きインストール＆ `/ingest` `source` / ローカル CSV 決済価格の実確認

---

## Muse 向け適用・検証コマンド例

```bash
# 1. scorer.py パッチの適用確認と単体テスト (一時コピーまたは作業ブランチ上で)
cd /path/to/muse-gemini-share
git apply --check replies/sakiyomi/2026-12-13-antigravity-scorer-symmetric.patch
git apply --check replies/sakiyomi/2026-12-13-antigravity-app-v4181.patch

# VM の discovery-loop へ適用する場合 (-p4 で先頭 a/projects/sakiyomi-src/discovery-loop/ を除去):
# patch --dry-run -p4 < /path/to/2026-12-13-antigravity-scorer-symmetric.patch

# 2. 単体テスト実行 (manifest 未更新でもインメモリで実行可)
SCORER_DIR=/path/to/patched/discovery-loop \
  python3 /path/to/replies/sakiyomi/2026-12-13-antigravity-test-scorer-symmetric.py

# 3. ゴールデンテスト & manifest 再生成 (レビュー承認後)
python3 /path/to/patched/discovery-loop/scorer.py --golden
```
