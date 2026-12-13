# anti推奨案 一括適用完了（2026-12-14 Muse、ユーザー承認済み）

対象期間：発見窓2026年1〜8月／ホールドアウト2026年9〜12月（適用 2026-12-14 00:08〜00:15 JST）

## 適用内容と実測
1. 探索ループ停止（稼働PIDなしを確認）→適用前バックアップ保管（Muse側 hidden_files/pre-anti-swarm-backup-20261214/、旧データJSON含む）。
2. metrics-features-fix.patch を VM discovery-loop へ適用。test-metrics-features-fix.py **11/11 PASS**。
3. `build_metrics.py --delay-min 2 --dry-run` 全340日因果判定: **PAST 92日 / FUTURE 247日（2026-03-14〜2026-11-15）/ AMBIGUOUS 1日（2026-01-19、r_past=0.611、保守側+5m）**。反転境界は 2026-03-14 開始・2026-11-16 復帰で確定（anti主張の7/1開始は誤り）。
4. データ再構築（--on-ambiguous warn）: discovery rows=349,920 cols=17、holdout rows=139,680 cols=17。`scorer.py --golden` **4件PASS**（42W30L / 71W67L / 21W14L / 34W35L）。
5. preoos_ga.py 配置、test-preoos-ga.py **10/10 PASS**、--dry-run OK（探索実行は未実施）。scorer-symmetric テスト 8/8、loop-proposer テストも再確認OK。
6. worker-app-hardening.patch 適用（worker/app は projects/sakiyomi-src、holdout.py は VM）。モデル重み・しきい値・NTFY_TOPICプレースホルダ不変をdiff/grep確認。
   - アプリ **v4.18.2（versionCode 63）** VMビルド＋署名＋実機上書きインストール Success、dumpsys照合済み（firstInstallTime維持）。
   - Worker **v4.17.5** デプロイ（実トピック差し替え＋プレースホルダ不在確認）、Cloudflare APIで実スクリプト VERSION=4.17.5・EXP_5M_GOLD実装を確認。
7. manifest **v17**（383ファイル、全件ハッシュ照合OK）→ループ再起動（start: trials=5534, best=0.7633, lessons=197。無料枠待ち）。

## 注意
- results.jsonl の過去試行（5,534件）は削除せず保持。metrics特徴量を使う試行と王者2件（R-1344-SYM / R-3405-SYM）はリーク汚染として無効区分。
- ホールドアウト再照会はしていない（予算9/20のまま）。
- 新規13特徴量の scorer ホワイトリスト開放は未実施（anti推奨どおり段階開放、次判断）。
- Pre-OOS/GA探索の本実行は未実施（dry-runまで）。
