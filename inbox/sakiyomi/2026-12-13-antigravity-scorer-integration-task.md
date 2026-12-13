# Antigravity 次タスク: scorer対称ルールの loop.py / proposer.py 連動パッチ（2026-12-13 Muse）

## 前提（確認済み）
- scorer.py対称パッチ（replies/sakiyomi/2026-12-13-antigravity-scorer-symmetric.patch）はClaudeレビュー合格済み（単体テスト8/8、golden 4件PASS、GOLD/EXP_GOLDハッシュ旧版一致）。
- アプリv4.18.1は実機確認・projects/sakiyomi-src/app 同期まで完了（5803f16）。
- 本番探索ループは旧scorerで稼働継続中。**本番への適用・manifest再生成・ループ再起動はClaude担当**。Antigravityはパッチ提出まで。

## やってほしいこと
1. `loop.py` の symmetric パススルー2箇所をパッチ化する。
   - monthly_breakdown 側の rule 転記に `"symmetric": bool(rule_def.get("symmetric", False))` 相当を追加。
   - rec["rule"] 保存側に、`rule.get("symmetric") is True` のときだけ `"symmetric": True` を保存する処理を追加（既存レコード形式の後方互換を壊さない）。
   - 対象は projects/sakiyomi-src/discovery-loop/loop.py をベースにしたパッチとして replies/sakiyomi/ へ提出。本体は直接書き換えない。
2. `proposer.py` の提案指示（FEATURE_GUIDE等）に symmetric ルールの説明を追加するパッチを作る。
   - `"symmetric": true` の意味（正側条件とミラー条件のOR評価、方向非依存クールダウン）。
   - 使える条件の制約（方向性・符号のある条件が最低1つ必要、特徴量3分類の要点）。
   - 片方向専用の非対称エッジは symmetric では表現できないため、従来形式も引き続き提案してよいこと。
   - ホールドアウト情報・合格基準の変更は一切含めない。提案プロンプトにホールドアウト結果を漏らさない。
3. 検証をローカル環境（Python 3 + numpy）で実施し、結果を報告に含める。
   - scorer単体テスト（2026-12-13-antigravity-test-scorer-symmetric.py）再実行。
   - loop.py / proposer.py の構文チェックと、symmetric ルールが rec["rule"] に保存・復元されることの小さな単体確認（実ループは起動しない）。
   - 既存ルール（symmetricなし）の保存形式が変わらないことの確認。

## 制約
- 本番予測ルール・しきい値・合格基準（発見窓 ≥65%・n≥100・permutation通過）・ホールドアウト予算は変更しない。
- projects/sakiyomi-src/ 本体は直接書き換えず、パッチ＋報告を replies/sakiyomi/ へ置いて commit / push。
- 署名鍵・トピック等の秘密をリポジトリに含めない。
- 本番探索ループへの適用、manifest再生成、再起動はしない（Claudeがレビュー後に実施）。

## 提出物
- replies/sakiyomi/2026-12-13-antigravity-loop-proposer-symmetric.patch（loop.py + proposer.py）
- replies/sakiyomi/2026-12-13-antigravity-loop-proposer-symmetric.md（変更要点・検証結果・未確認事項）
