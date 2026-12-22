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
- モデルは枠上限を最優先に選ぶ（2026-12-20 12:38ユーザー念押し）。上位モデル（Neon等）は無条件に使わず、計画・設計の要所だけ上位、実装・定型作業は効率階層（hydrogen/helium等。carbonは最上位階層であり効率階層ではない、2026-12-21是正）。残量が確認できなければ保守側を既定にする。明日回復する枠でも、今日使い切ってメイン開発を止める配分はしない。Helium固定は節約時の選択肢（agy App/CLI側の話。T3経由ではhelium slugは使えない、下記2026-12-21確認参照）。
- Museは配分判断・検算と、最後の実装適用・検証・本番反映を担う。
- T3経由起動手順（2026-12-20実証）: PCの `C:\Users\jshos\.t3\bin\t3.cmd thread start <project> <message> --provider <provider> --model <slug> --title <title>`。Antigravity providerのモデルは neon/carbon/hydrogen/orchestrator系/claude系（heliumはT3に無い。2026-12-21にPC実機の model-manifest.json（2026-12-17更新）でも再確認：antigravity currentModelsは gemini-4-carbon/gemini-4-argon/gemini-3.8-flash系のみで neon/hydrogen/helium は未掲載。manifestは実績slugと一致しないため当てにせず、実証済みslug gemini-4-neon/gemini-4-carbon/gemini-4-hydrogen を正とする）。T3サーバーはスケジュールタスク `ClaudeT3Serve`（127.0.0.1:3773、ログ D:\agy-workspace\muse-t3\）で維持。
- 自動承認既定化（2026-12-20 13:05ユーザー決定「もう自動で承認モードでいい」）: 新規T3委任スレッドの既定は full-access（自動承認）。PCの `C:\Users\jshos\.t3\userdata\settings.json` の `defaultRuntimeMode` を approval-required から full-access へ変更済み（バックアップ settings.json.bak-20261220-approval-required）。CLIには既存スレッドのruntimeMode変更コマンドが無いため、既存スレッドはそのまま（承認待ちが出たらユーザーの本決定を根拠に解消してよい）。ただし本番デプロイ・実機書込み・購入等の不可逆操作は、agy側タスク指示で引き続き禁止し、Museの最終適用・ユーザー承認を経る線引きは維持する。
- T3スレッド運用ルール（2026-12-20ユーザー指示で策定）: 正本は同フォルダ `T3_THREAD_RULES.md`。要点は1スレッド＝1成果物、同じ話題は既存スレッド継続・話題変更で新規、命名は `<project> <役割>: <話題>`、記録はファイル（.result.json/board）でスレッドは作業場、検算通過でSettled・2週間放置でアーカイブ、週次整理はMuse担当。T3自体は自動整理しない。
- RustXNG v1.0.0（2026-12-20ユーザー指示）: 調査時はMuse・agyとも他の検索手段と併せてRustXNGも必ず使う（単独依存しない、個人情報クエリ禁止）。VM `~/workspace/tools/rustxng/rustxng`、PC `C:\Users\jshos\AppData\Local\Programs\RustXNG\rustxng.exe`（MCP登録済み）。2026-12-20実測で両方検索成功（VM旧版の0件問題は解消）。

## 2026-12-21 agy枠効率化（ユーザー指摘「リセット後1〜2日で75%は早い」への是正）
- 実測：2026-12-20 19:17リセット後約17.8時間で週次100%→65.94%（12-21 13:07、`agy usage --json`）。carbonスレッド1件≒週次9〜12.5pt、1 item≒0.10pt（2標本一致）。
- 根本原因：既定「実装・定型=carbon」は効率階層ではなく最上位・最高単価階層だった。単価 Carbon $4/$20、Neon $3/$15、Hydrogen/Helium $1.50/$7.50（$/1M、枠消費はトークンコスト比例）。公式位置づけは Carbon=最深案件専用、Neon=日常の既定、Helium（Hydrogenの後継、2026-12-18投入）=定型実行。Hydrogenは改名されたのではなく、Heliumが後継モデルとして追加され、Antigravity/APIではHydrogenも併存している（下記モデル名確認）。
- 新既定：定型実装・集計=hydrogen（T3経由の実証済みslug。≤3pt/件。agy App/CLI直では後継のheliumを優先）、通常の設計・実装=neon（≤6pt/件）、carbonは難所スライスのみ・週1件まで・理由記録必須（≤9pt/件）。並列carbon禁止。
- 予算：週次14.3pt/日が全用途平均上限、Muse委任は7pt/日目安。残り50%未満でcarbon禁止、30%未満でneon要承認、15%未満で委任停止。
- 振替：一次スクリーニング=Decision2、機密なしレビュー・大量読み=ブラウザGemini Neon（余剰枠）、検算=Museサブエージェント。agyにはPC実機作業と設計/コーディング判断が本質のものだけ。
- 委任前チェックリスト必須：usage取得→予算照合→モデル選択根拠1行記録→item見積り×単価→完了後usage再取得で単価更新。次回委任でneon/hydrogenのpt/itemを実測する。
- 出典：https://antigravity.google/blog/gemini-4-neon-in-google-antigravity 、https://cloud.google.com/model-garden/pricing

## 2026-12-21 モデル名確認（ユーザー指摘「hydrogenは今は変わってHeliumですよね」への回答）
- 結論：単なる改名ではない。**Gemini Heliumは2026-12-18に投入されたGemini Hydrogen（2026-11-12投入）の後継モデル**で、同価格（$1.50/$7.50 per 1M）・同1Mコンテキストのまま、High設定でHydrogenの最高知能スコアに一致しつつ出力トークン40%超削減と公式発表。GeminiアプリではHeliumがHydrogenを置き換えたが、**AntigravityとGemini APIではHydrogenも全プランで併存**（公式docs「Gemini Hydrogen also remains available on all plans」）。廃止日は未発表。
- 現行正式表示名（Antigravity公式docs）：世代番号「4」を外した **Gemini Neon / Gemini Carbon / Gemini Helium / Gemini Hydrogen**（簡略化命名）。ただしCLI/API識別子は従来通り `gemini-4-neon` / `gemini-4-carbon` / `gemini-4-hydrogen` で、Heliumのみ `gemini-helium`（4なし）。Cloud価格表では「Gemini 4 Neon / Gemini 4 Carbon / Gemini 4 Hydrogen / Gemini Helium」と併記される。
- agy実機（2026-12-21 `agy models`）でも gemini-helium-{low,medium,high,xhigh} と gemini-4-hydrogen-{low,medium,high,xhigh} が別モデルとして併存を確認済み。
- 運用への含意：定型実行の現行既定はHelium。ただしT3 Antigravity providerにはhelium slugが無く（2026-12-20実測で弾かれた既存記録＋2026-12-21 manifest再確認）、T3委任では引き続き実証済みの `gemini-4-hydrogen` を使う。agy App/CLI直で使う場合はheliumを優先する。T3にheliumが追加されたら定型既定をheliumへ切り替える。
- 出典：https://antigravity.google/blog/gemini-helium-in-google-antigravity/ （2026-12-18公式）、https://antigravity.google/docs/models/ （現行モデル一覧・Hydrogen併存明記）、https://blog.google/innovation-and-ai/models-and-research/gemini-models/introducing-gemini-helium/ （2026-12-18公式発表）、https://cloud.google.com/model-garden/pricing （単価表）

## Colab CLI/MCP（2026-12-21）
- Muse VMは公式CLI導入済（~/workspace/tools/colab-cli/venv/bin/colab）、agy PCは公式プラグイン（colab-operator＋colab-mcp）導入済。手順・認証・stop必須は projects/orchestration/COLAB_CLI.md。アカウントはponzpandapple固定、初回OAuthはユーザー承認、トークンは共有物に書かない。

## 2026-12-21 agy枠分散計画（ユーザー指示「opus側も有効活用して枠を分散」）
- 正本は同フォルダ `AGY_QUOTA_PLAN.md`。GeminiプールとClaudeプール（Opus 5.5/Sonnet 5.5）は
  独立した週次+5時間枠で、消費はトークンコスト比例（公式usage文言）。
- 委任予算: Gemini 49pt/週（7pt/日、既存維持）、Claude較正週40pt/週→定常60pt/週。
  通常実装の主役はsonnet-medium、設計・難所はopus（週2件まで）、定型はhydrogen/helium、
  レビューはクロスファミリー。残量モード（50/30/15%）と振替・週後半消化ルールは計画書§5。
- 実測2026-12-21 15:57 JST: Gemini週次66.6%（リセット12-27 19:17）、Claude週次100%（未使用）。
  T3のclaude slug受理とsonnet単価は未実証・未計測で、初回委任で計測して台帳
  `quota-ledger.md` に記録する。

## 2026-12-22 外部スキル/OSS導入時の出所確認（ユーザー指示）
- skills.sh等のランキング・「安全」バッジを根拠にしない。公式作者または実在確認済み作者のGitHubアドレスを確認してから導入する。丸投げ導入禁止。
- 新規OSS/依存/スキル導入前にmekiki（sahenjp/mekiki、read-only）で身元確認する。VM `~/workspace/tools/mekiki/mekiki`、PC `C:\Users\jshos\AppData\Local\Programs\Mekiki\mekiki.exe` v2026.12.9（公式リリースSHA256SUMS照合済み、agy MCP登録済み）。`inspect`/`compare`/`scan-skill`/hook。
- バイナリ導入は公式リリース＋チェックサム照合必須。感染痕跡（ICM配下dxgibudget/icmhost）は2026-12-22実測でなし。
