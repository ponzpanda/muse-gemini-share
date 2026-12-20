# オーケストレーション／swarm予算ポリシー（2026-12-16）

Museが橋渡し役として、仕事の割り振り・swarm使用可否・モデル階層・上限配分を判断するための正本。
agy／T3／ブラウザGeminiも同じ前提で動くこと。実装スキルは `projects/orchestration/swarm-budget/SKILL.md`
（PCでは `~/.gemini/config/skills/swarm-budget/` に配置）。

## 原則（外部知見をうちの体制に改作）
1. 既定は単体エージェント。マルチエージェントは通常チャットの約15倍のトークンを燃やすため、
   並列化できる・文脈が重い・独立検証が要る場合だけ使う。
2. 努力量は課題に比例させる：単純確認=1体、比較=2〜4体、大規模並列でも同時最大4体。
   互いの途中結果に依存する作業は並列化しない。
3. プランナー／ワーカー分離：強いモデルは分解と判断だけ（実装しない）、
   ワーカーは狭く明示された葉タスクだけ（再計画しない）。トークンの大半はワーカー側で発生するので、
   全ワーカーに最上位モデルを置くのが最も枠を燃やす。最上位ワーカーは
   葉タスク自体が要する場合か、別枠を意図的に使う場合のみ。
4. ブリーフ必須：目的・出力形式・ツール/出典の指針・境界・停止条件。担当スライスだけ渡し、
   履歴やリポジトリ全体を貼らない。戻りは圧縮された所見＋生数値。
5. 上限と早期終了：同時4体まで、1ラウンドで再評価、予算（体数×ターン）を開始前に宣言、
   十分な証拠が揃ったら止める。状態はboard/resultへチェックポイントし枠切れで失わない。
6. 枠の扱い：Antigravity App／CLI／T3 providerは同一アカウント枠を共有（T3で枠は増えない）。
   swarm前に残量とリセット時刻を確認し、不明なら逼迫前提。最上位枠は計画・難所・最終検証に温存し、
   スクリーニングや大量読みは安い階層（Museサブエージェント／無料枠／将来ローカル）へ逃がす。
7. 引き継ぎはファイル：結果は `.result.json`／`state/board.json` に残す。会話記憶は窓口間で引き継がれない。
8. 検証は証拠で：テスト・ハッシュ・終了コード。ワーカーの自己申告で完了にしない。
   swarmが単体に勝たなかったら正直に記録し、次回のルーティングを締める。

## 役割
- Muse：配分判断、タスク作成、検算、ユーザーへの3行要約＋承認事項。
- agy（App/CLI/T3）：実装・調査の実働。swarm起動時は本ポリシーの上限内。
- ブラウザGemini：独立レビュー・定期監査専任。board.jsonのqueueだけ見て、空なら何もしない。
- ユーザー：セッション起動トリガー、サインイン、権限を緩める変更の承認、枠残量の申告（週1目安）。

## 出典（2026-12-16確認）
- Anthropic multi-agent research system の知見要約（orchestrator-worker、努力量スケーリング、約15倍トークン）
- Cursor "Agent swarms and the new model economics" の知見要約（planner/worker分離、ワーカーがトークンの69〜90%超）
- GitHub上の agent-orchestration / subagent-design 系スキル・研究（単体から始め評価で割る、文脈隔離、予算ルーティング）
- Antigravity rules/skills 配置仕様（global skill は ~/.gemini/config/skills/<name>/SKILL.md、progressive disclosure）

## 2026-12-20 体制更新（ユーザー決定）
- agy（Antigravity）にレビューだけでなく、システム設計・コーディングを最初から積極的に任せる。
- モデルは枠上限を最優先に選ぶ（2026-12-20 12:38ユーザー念押し）。上位モデル（Neon等）は無条件に使わず、計画・設計の要所だけ上位、実装・定型作業は効率階層（carbon/hydrogen等）。残量が確認できなければ保守側を既定にする。明日回復する枠でも、今日使い切ってメイン開発を止める配分はしない。Helium固定は節約時の選択肢。
- Museは配分判断・検算と、最後の実装適用・検証・本番反映を担う。
- T3経由起動手順（2026-12-20実証）: PCの `C:\Users\jshos\.t3\bin\t3.cmd thread start <project> <message> --provider <provider> --model <slug> --title <title>`。Antigravity providerのモデルは neon/carbon/hydrogen/orchestrator系/claude系（heliumはT3に無い）。T3サーバーはスケジュールタスク `ClaudeT3Serve`（127.0.0.1:3773、ログ D:\agy-workspace\muse-t3\）で維持。
- 自動承認既定化（2026-12-20 13:05ユーザー決定「もう自動で承認モードでいい」）: 新規T3委任スレッドの既定は full-access（自動承認）。PCの `C:\Users\jshos\.t3\userdata\settings.json` の `defaultRuntimeMode` を approval-required から full-access へ変更済み（バックアップ settings.json.bak-20261220-approval-required）。CLIには既存スレッドのruntimeMode変更コマンドが無いため、既存スレッドはそのまま（承認待ちが出たらユーザーの本決定を根拠に解消してよい）。ただし本番デプロイ・実機書込み・購入等の不可逆操作は、agy側タスク指示で引き続き禁止し、Museの最終適用・ユーザー承認を経る線引きは維持する。
- T3スレッド運用ルール（2026-12-20ユーザー指示で策定）: 正本は同フォルダ `T3_THREAD_RULES.md`。要点は1スレッド＝1成果物、同じ話題は既存スレッド継続・話題変更で新規、命名は `<project> <役割>: <話題>`、記録はファイル（.result.json/board）でスレッドは作業場、検算通過でSettled・2週間放置でアーカイブ、週次整理はMuse担当。T3自体は自動整理しない。
- RustXNG v1.0.0（2026-12-20ユーザー指示）: 調査時はMuse・agyとも他の検索手段と併せてRustXNGも必ず使う（単独依存しない、個人情報クエリ禁止）。VM `~/workspace/tools/rustxng/rustxng`、PC `C:\Users\jshos\AppData\Local\Programs\RustXNG\rustxng.exe`（MCP登録済み）。2026-12-20実測で両方検索成功（VM旧版の0件問題は解消）。
