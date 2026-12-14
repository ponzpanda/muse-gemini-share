# サキヨミ 無料枠（USD 0）Phase 0-1 実装統合サマリ

結論: ユーザー決定（追加課金 USD 0・プリペイドなし・ゲーミングPCでのローカルLLM自動起動なし）に基づき、Phase 0-1 のコード実装一式を作成し、パッチ適用性・全5件の単体/回帰テスト（計42件）・CLI自己検証・制約監査を Python 3.14 (`-B -W error`) で 100% 検証完了した。`projects/sakiyomi-src/` 配下への直接改変はゼロで、正の数値・検証記録は [2026-12-14-antigravity-free-phase01-impl.result.json](2026-12-14-antigravity-free-phase01-impl.result.json) に格納している。

## 1. 成果物一覧と実装要点

1. [2026-12-14-antigravity-free-loop-runner.patch](2026-12-14-antigravity-free-loop-runner.patch)（対象: `proposer.py`, `loop.py`, `run-loop.sh` のみ）
   - `proposer.py`:
     - `reflect()` の `rec.get('conditions')` 参照バグを修正し、`(r.get('rule') or {}).get('conditions') or r.get('conditions')` と `tf`、`[対称]` を抽出するよう修正。
     - 無料枠 Gemini `MODELS` を更新（非推奨 `gemini-3.5-flash` を `gemini-3.8-flash`, `gemini-3.6-flash`, `gemini-3.5-flash-lite` へ整理し、`gemini-4-hydrogen`, `gemini-3-flash-preview`, `gemma-4-31b-it` を維持）。`SAKIYOMI_LOCAL_DISABLE=1` 時のローカルLLM無効化を維持。
     - Cloudflare Workers AI 既定モデルを `@cf/qwen/qwen3-30b-a3b-fp8` へ変更（`SAKIYOMI_CF_MODEL` で上書き可能、3段無料フォールバック＋`parse_rules()` による有効ルール1件以上の厳格検証）。
     - `provider_cooldown.json`（`SAKIYOMI_COOLDOWN_PATH` 可変、`os.replace()` 原子的保存）を導入し、冷却中は 0ms でスキップ、429/503/日次枯渇で指数バックオフ/UTC翌日0時まで待機設定、全滅時は `AllProvidersCoolingDownError` を送出。
   - `loop.py`:
     - `--reflect-every`（既定 15、0で無効）、`--max-wall-sec`（既定 0、例: cron では 240）、`--lock-file`（POSIX `fcntl.flock` 非ブロッキング排他、Windows は安全スキップ）、`--no-sleep` を追加。
     - 既存のブロッキング `time.sleep(600..1800)` 再試行ループを撤去し、`AllProvidersCoolingDownError` 等で即座に終了コード 0 でクリーン終了。各ラウンド・振り返り前に壁時計予算を判定。
   - `run-loop.sh`:
     - 環境変数上書き可能なショートチャンク構成（`ROUNDS=2`, `RULES_PER_ROUND=10`, `REFLECT_EVERY=15`, `MAX_WALL_SEC=240`, `PATIENCE_MIN=40`, `SAKIYOMI_LOCAL_DISABLE=1`, `--no-sleep`）へ更新。
2. [2026-12-14-antigravity-test-free-loop-runner.py](2026-12-14-antigravity-test-free-loop-runner.py): 9件の単体テスト（9/9 PASS）。
3. [2026-12-14-antigravity-ga-batch-runner.py](2026-12-14-antigravity-ga-batch-runner.py): `preoos_ga.py` 非改変ラッパー（10 seeds × 3 regimes × 2 tfs = 60ジョブ決定的行列、`--feature-subset ohlcv` 既定、`flock` 排他、原子的 `ga_batch_state.json` チェックポイント再開、`canonical_hash`＋読取専用 `results.jsonl` 重複除外、`exchange/1` 互換サマリ、`--dry-run` / `--synthetic-test`）。
4. [2026-12-14-antigravity-test-ga-batch-runner.py](2026-12-14-antigravity-test-ga-batch-runner.py): 11件の単体・CLI結合テスト（11/11 PASS）。

## 2. トレードオフ

- **ショートチャンク + `provider_cooldown.json` による即時 exit 0 vs 従来常駐スリープ**: プロキシ失効環境でハングしない一方、全プロバイダ冷却中は次回 cron 起動まで LLM 提案は停止する（その間 Track A のオフライン GA バッチは無影響で継続）。
- **GA 既定 `--feature-subset ohlcv` vs `all`**: Coinbase Worker に即時展開可能な OHLCV 特徴量（現行 `scorer.ALLOWED_FEATURES` との積集合 14種）を優先するため、Binance 専用先物系列（`basis_z60`, `oi_chg60`, `oi_z300`, `taker_ratio`, `taker_z300`）は `--feature-subset all` 指定時に別途探索する設計。
- **Cloudflare 厳格 JSON 検証**: 不正 JSON 応答時に空配列を通さずフォールバック/クールダウンへ倒すため、誤採点ゼロになる一方、小型モデルが不安定な日は LLM 採択数が減る。

## 3. 検証済み vs 未検証

### 検証済み（すべて Python 3.14 `-B -W error`、パッチ適用済み一時コピー上で実施）
- `git -C D:\agy-workspace\muse-gemini-share apply --check replies/sakiyomi/2026-12-14-antigravity-free-loop-runner.patch`: exit 0（3ファイル `proposer.py`, `loop.py`, `run-loop.sh` のみ変更、`scorer.py` / `features.py` / `holdout.py` / `preoos_ga.py` 無変更）。
- `git apply -p4 --check`（`discovery-loop/` 直下適用想定）: exit 0。
- `2026-12-14-antigravity-test-free-loop-runner.py`: 9/9 PASS（0.112s）。
- `2026-12-14-antigravity-test-ga-batch-runner.py`: 11/11 PASS（7.530s）。
- 回帰テスト3本（`test-scorer-symmetric.py` 8/8 PASS 0.051s、`test-loop-proposer-symmetric.py` 4/4 PASS 0.039s、`test-preoos-ga.py` 10/10 PASS 2.751s）。計 42/42 PASS。
- `2026-12-14-antigravity-ga-batch-runner.py --synthetic-test`: exit 0（`status: PASS`, 1.265s, 2/2ジョブ, 168評価, 137.82 eval/s, `preoos_pass_unique_count=10`）。
- `2026-12-14-antigravity-ga-batch-runner.py --dry-run`: exit 0（60ジョブ行列、14 active OHLCV 特徴量）。
- 制約・秘密情報監査: 全新規ファイル UTF-8 LF（BOM なし）、`loop.py` 内 `sleep(` 0件、`SAKIYOMI_LOCAL_DISABLE=${SAKIYOMI_LOCAL_DISABLE:-1}` 維持、`reflect()` による `rec["rule"]["conditions"]` 抽出確認、秘密情報/PII 0件、`projects/sakiyomi-src/` 無変更。

### 未検証（Muse VM 実環境で要確認）
- Linux 上での `bash -n run-loop.sh` 実バイナリ実行（Windows サンドボックス内 MSYS2 bash が `NtCreateDirectoryObject 0xC0000022` で起動不可のため。ファイル自体は 24行の構文・LF 目視確認済み）。
- Muse VM の実出口プロキシ・実 API キー下での Gemini / OpenRouter / Cloudflare 実応答および `provider_cooldown.json` の実エラー文字列分類。
- Muse VM 実データ（`discovery_202601_08.json`）に対する `ga-batch-runner.py` の実測評価速度（`eval/s`）および発見ルール数。

## 4. Muse VM 適用・cron 設定手順

```bash
# 1. バックアップ & パッチ検証・適用（discovery-loop ディレクトリ内で -p4 適用）
cd /home/hatch/workspace/sakiyomi-btc-alert/discovery-loop
cp -a proposer.py loop.py run-loop.sh /tmp/sakiyomi_backup_$(date +%Y%m%d_%H%M%S)/
git apply -p4 --check /path/to/muse-gemini-share/replies/sakiyomi/2026-12-14-antigravity-free-loop-runner.patch
git apply -p4 /path/to/muse-gemini-share/replies/sakiyomi/2026-12-14-antigravity-free-loop-runner.patch
bash -n run-loop.sh
chmod +x run-loop.sh

# 2. GA バッチランナー配置 & dry-run / synthetic-test 確認
cp /path/to/muse-gemini-share/replies/sakiyomi/2026-12-14-antigravity-ga-batch-runner.py ./ga_batch_runner.py
python3 -B -W error ga_batch_runner.py --synthetic-test
python3 -B -W error ga_batch_runner.py --dry-run

# 3. 初回チェック（任意: 1回分だけ手動実行してログとロック動作を確認）
SAKIYOMI_LOCAL_DISABLE=1 ./run-loop.sh
python3 -B ga_batch_runner.py --max-wall-sec 480 --feature-subset ohlcv >> ga-batch.log 2>&1
```

### cron 登録例（Track A: オフラインGA 10分毎 / Track B: 無料LLM 15分毎）

```cron
# Track A: オフライン CPU GA (プロキシ不要・1チャンク最大8分・flock排他・原子的再開)
*/10 * * * * cd /home/hatch/workspace/sakiyomi-btc-alert/discovery-loop && python3 -B ga_batch_runner.py --max-wall-sec 480 --feature-subset ohlcv >> ga-batch.log 2>&1

# Track B: 無料LLMショートチャンク (最大4分・冷却中即exit 0・ローカルLLM無効)
3-59/15 * * * * cd /home/hatch/workspace/sakiyomi-btc-alert/discovery-loop && SAKIYOMI_LOCAL_DISABLE=1 ./run-loop.sh
```
