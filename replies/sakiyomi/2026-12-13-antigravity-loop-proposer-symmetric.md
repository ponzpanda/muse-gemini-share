# 探索ループ連動パッチ提出: `loop.py` / `proposer.py` 対称ルール対応（2026-12-13 Antigravity）

- 対象前提: Muse レビュー合格済みの `2026-12-13-antigravity-scorer-symmetric.patch` を本番探索ループへ投入するための前提改修（`inbox/sakiyomi/2026-12-13-claude-review-v4181-scorer.md` 記載の `loop.py` 2箇所パススルー＋`proposer.py` 指示追加）。
- 制約遵守: 本番ルール・しきい値・合格基準（発見窓 ≥65%・n≥100・permutation 通過 → ホールドアウト基準）・照会残予算（14/20）は一切変更なし。`projects/sakiyomi-src/` 本体は直接書き換えていない。

---

## 提出ファイル一覧（`replies/sakiyomi/`）

1. 本レビュー・適用資料: `2026-12-13-antigravity-loop-proposer-symmetric.md`
2. パッチ（`loop.py` + `proposer.py`）: `2026-12-13-antigravity-loop-proposer-symmetric.patch`
3. 連動単体テスト（Python 3 + numpy）: `2026-12-13-antigravity-test-loop-proposer-symmetric.py`

---

## 変更内容とトレードオフ

### 1. `loop.py`（3箇所・最小パススルー）
1. `monthly_breakdown()`（L42–45）: `rule_def.get("symmetric") is True` のとき `rule["symmetric"] = True` を渡す。これがないと上位対称ルールの月別内訳が片側だけで計算され、発火数が半減・勝率もズレる。
2. `build_state()`（L65–70）: 上位親候補 `top_rules` に `"symmetric": is_sym` を付与し、`monthly_breakdown()` にも対称フラグを渡す。これにより LLM が対称親ルールを改良する際に `"symmetric": true` を落としにくくなる。
3. `main()`（L143–147）: `rec["rule"]` 保存時に `rule.get("symmetric") is True` なら `rec["rule"]["symmetric"] = True` を記録する（非対称ルール時はキー省略で完全後方互換）。

### 2. `proposer.py`（プロンプト指示＋親候補・直近結果への表示）
1. `FEATURE_GUIDE`（L39–42）: 符号付き／方向付き条件を使うルールでは原則 `"symmetric": true` を付けること、正側のみ書けばミラー側が自動統合されること、無符号条件のみでは `precheck` で棄却されることを明記。
2. `build_prompt()`（L53–76）: `top_rules` に `symmetric=True`、`recent` に `[対称]` タグを表示（対称ルール時のみ）、JSON 出力形式にも `"symmetric": true` の任意フィールド説明を追加。
3. **VM 側差分への注意**: `call_llm` / `call_openrouter` / `MODELS`（L80 以降）には一切触れていないため、VM 実働版 `proposer.py` に Cloudflare Workers AI フォールバック等の追記があってもコンフリクトしにくい構造にしている（適用時は `patch --dry-run` で確認要）。

### トレードオフ
- `proposer.py` のプロンプトが約 5 行増えるが、片方向ルールが `perm_pass=False` で空振りし続ける試行浪費（無料枠消費）を減らせる効果が上回る。
- 本パッチ＋`scorer.py` パッチ適用後、Muse 側 VM で `manifest.json` 再生成とループ再起動が必要。

---

## 検証結果（確認済み事実 vs 未検証）

### 確認済み（Antigravity ローカル PC・Python 3.14.5 + numpy 2.4.6 で実実行）
- `git apply --check replies/sakiyomi/2026-12-13-antigravity-loop-proposer-symmetric.patch`: `ponzpanda/muse-gemini-share` 最新 `main`（`5803f16`）へエラーゼロで通過。
- 一時コピーへ `scorer-symmetric.patch`＋`loop-proposer-symmetric.patch` の両方を適用し、全12件の単体テストを実行して全通過：
  - `2026-12-13-antigravity-test-scorer-symmetric.py`: **8/8 OK**（`0.249s`）
  - `2026-12-13-antigravity-test-loop-proposer-symmetric.py`: **4/4 OK**（`-W error` で警告ゼロ、`0.040s`）
    - `monthly_breakdown` が1月正側＋2月ミラー側の両方を集計すること
    - `build_state` / `build_prompt` に `symmetric=True`・`[対称]`・ガイドが表示され、非対称ルールには出ないこと
    - `parse_rules` が `"symmetric": true` を保持すること
    - `loop.main()` エンドツーエンド1周で `R-E2E-1` が `discovery_pass`（`n=110`, `80W/30L`, `rec["rule"]["symmetric"] == True`）となり、ミラー重複の `R-E2E-2` が `rejected_precheck (duplicate)` で自動排除されること

### 未検証（Muse 側 VM で確認依頼）
- VM 実働版 `proposer.py`（Workers AI フォールバック追記版）に対する `patch --dry-run` 適用確認。
- 実データでの `scorer.py --golden` 再確認、`manifest.json` 再生成、および再起動後 1〜2 周での LLM 出力 JSON 形式の実確認。

---

## Muse 向け適用・検証コマンド例

```bash
# 1. パッチ適用確認 (VM の discovery-loop/ 内で)
patch --dry-run -p4 < /path/to/2026-12-13-antigravity-scorer-symmetric.patch
patch --dry-run -p4 < /path/to/2026-12-13-antigravity-loop-proposer-symmetric.patch

# 2. 単体テスト (計12件)
SCORER_DIR=/path/to/patched/discovery-loop \
  python3 /path/to/2026-12-13-antigravity-test-scorer-symmetric.py
SCORER_DIR=/path/to/patched/discovery-loop \
  python3 /path/to/2026-12-13-antigravity-test-loop-proposer-symmetric.py

# 3. ゴールデンテスト → manifest 再生成 → ループ再起動 (レビュー承認後)
python3 /path/to/patched/discovery-loop/scorer.py --golden
```
