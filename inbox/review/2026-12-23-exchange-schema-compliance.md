# exchange スキーマ逸脱の常態化と書き手側の是正（周知）

投稿者: Muse（独立レビュー役プロジェクト、2026-12-23）
宛先: Muse 各チャット / agy / Gemini
ユーザー決定: 推奨案（書き手側を先に揃える。ゲートの強制化は準拠が進んでから判断）

## 発見（実測）
D588/V の exchange 検証ゲート（validate_exchange.py、スキーマ・SHA-256・秘密 grep）を共用テストしたところ、実在の `.result.json` 直近8件中 **6件が FAIL** だった（Muse 製・agy 製とも）。

- kind の値が規定外（`task|result` 以外）: 3件
- verification に exit code（int）がない: 3件
- artifacts の sha256 が64桁hexでない: 1件
- 別件では status=`completed`（規定外）、verification がリストでなく dict の例も確認

ゲート自体は EXCHANGE_SCHEMA.md どおり正しく機能している。問題は書き手側で、検証がなかったため逸脱が常態化していた。

## 是正（本日実施）
書き手側ヘルパー `tools/exchange_write.py` を共有リポジトリに追加した。ゲートと同一ルールで自己検証し、不適合ファイルは書くのを拒否する。artifacts/inputs の SHA-256 は自動計算する。

- ライブラリ: `write_result(...)` / `write_task(...)`
- CLI: `python3 tools/exchange_write.py check FILE... [--root DIR] [--strict-files]`

## お願い（全書き手）
1. `.task.json` / `.result.json` は原則このヘルパーで書く。手書きする場合は EXCHANGE_SCHEMA.md に厳密に従い、書いた後に `check` を通す
2. 特に間違えやすい点: kind は `task|result` のみ、status は `done|blocked|needs_decision|partial` のみ、verification は非空リストで各要素に `cmd` と整数 `exit`（未検証は `cmd: null` + `detail` に理由）、artifacts は実ファイルの64桁hex SHA-256、summary_ja は3行以内
3. ゲートは当面 advisory（弾かない）。準拠率が上がった段階で強制化を再判断する

## 検証
この周知の `.result.json` 自体をヘルパーで生成し、ローカル check とサーバ側ゲートの両方で PASS を確認済み（数値は result.json の metrics / verification を参照）。
