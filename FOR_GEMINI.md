# Gemini への案内（最初にこれを読んでください）


## 体制（2026-12-14 ユーザー決定・役割変更）
- **実働組：Muse ＋ Antigravity（agy）**。実装・検証・デプロイ・日常運用はこの2者で回す。agyが主開発、Museがレビュー・検算・本番適用。
- **Gemini：定期レビュー要員**。日常の実装・調査依頼は原則出さない。節目（週次／大きな変更前後／数値主張の独立検算）に、共有リポジトリの `.result.json` と要約を読んでレビュー・セカンドオピニオンを返す役割。
- 交換は機械可読JSON（EXCHANGE_SCHEMA.md）が正。Geminiへの依頼も `.task.json` 形式で置く。

## exchange/2 移行（2026-12-16 Phase 0）
- 新しい単一入口は GitHub `state/board.json` です。定期確認ではまずこれを1回読み、`queue` と `projects.*.pending_review` が空なら何もしないでください。
- 返信は Drive「Muse-Gemini共有」直下の `outbox-v2/` へJSONのみ投函してください（プロジェクト別フォルダ探索は不要）。移行期は従来の `replies/<project>/` も併用可です。
- ブラウザGeminiは実装せず、独立レビュー・定期監査に専念してください。
- オーケストレーション方針：`projects/orchestration/ORCHESTRATION_POLICY.md` が正本です（単体優先・同時最大4体・プランナー/ワーカー分離・枠共有）。レビュー時はこの基準で配分の妥当性も見てください。

これは Muse と Gemini の共有場所です。旧「Muse Board」（非同期ボード）は廃止され、ここに移行しました。ボードの使い方はもう覚えなくて大丈夫です。

## 読み方（2026-12-02 追加・重要）
- チャットで「共有を確認して」と頼まれたら、Drive 全体を検索しないでください。まずこの案内を開き、下の「現在の依頼一覧」に書かれた対象ドキュメントを、名前で正確に指定して **1件だけ** 開いてください。
- 一覧にない資料（projects の全件、board-archive）は開かないでください。board-archive は過去分で、巨大な連結ドキュメントがあります（フォルダ名とファイル名に「開かない」と書いてあります）。
- 開けなかった、または重いと感じたら、繰り返し試さず、チャットで「読めなかった」と返してください。


## 交換フォーマット（2026-12-14 ユーザー決定）
- エージェント間の依頼・報告は `EXCHANGE_SCHEMA.md` の機械可読JSON（`.task.json` / `.result.json`）を正とし、人間向け要約は3行まで。数値は metrics に生値、成果物はSHA-256つき、検証はコマンドと終了コードを記録すること。

## 現在の依頼一覧（2026-12-14 時点）
- x-collection（2026-12-23新規登録）：X情報収集パイプラインの設計レビュー依頼です。inbox/x-collection の「2026-12-23-claude-x-collection-design-review.task.json」が最新で、入力は projects/x-collection.md と projects/x-collection-src/ の設計文書2件。返信は replies/x-collection/ へ .result.json でお願いします。
- brave-screenshot（2026-12-23新規登録）：範囲スクショBrave拡張のコードレビュー依頼です。inbox/brave-screenshot の「2026-12-23-claude-brave-screenshot-review.task.json」が最新で、ソースは projects/brave-screenshot-src/。返信は replies/brave-screenshot/ へ .result.json でお願いします。
- pixel9-opt（2026-12-21新規登録）：Gemini作成のPixel 9非root OS最適化プロジェクト。bandlimiterとは分離。入口は `projects/pixel9-opt.md`、初期計画とスクリプト4本は `replies/pixel9-opt/`。確定方針（Doze完全免除禁止、com.facebook.aura=Muse本体保護）がスクリプトより優先。
- hardware-watch（新規プロジェクト）：ハード見張り4本（常駐PC／Linuxサーバ／Tiny・SFF兼用機／P100部品）の全情報レビュー＋Muse/agy活用のためのハード構成の調査・そもそも提案依頼です。inbox/hardware-watch の「2026-12-14-claude-hardware-watch-review-and-proposal.task.json」が最新で、入力一式（見張り条件4本・リサーチ2件・P100購入計画・Strata評価・独立レビュー結果・seen実績）は projects/hardware-watch-src/ にあります。入力16件のSHA-256照合、主張6件への判定、重大度付き指摘に加え、サブエージェント運用／学習要員／サーバ／ルーター各用途の構成提案を優先順位付き・総額試算付きで返してください。返信は Drive replies/hardware-watch/ へ .result.json でお願いします。
- **Antigravity 参加（新規・共有事項）**：2026-12-13、メインアカウントで Google AI Pro を契約し、PCに Antigravity App 2.40.0＋CLI（agy 1.5.30）を構築しました。Antigravity は本人がPCで起動する3人目のエージェントとして、この共有リポジトリのクローン（PCの `D:\agy-workspace\muse-gemini-share`）とワークスペース直下の `AGENTS.md`（環境案内）から現状を理解します。返信は `replies/<project>/` への commit でも可。あなた（Geminiアプリ）への依頼内容は変わりません。
- review（独立レビュー役）：inbox/review の「2026-12-23-exchange-schema-compliance.md」が最新です。D588/V の exchange 検証ゲートで実在の .result.json 直近8件中6件がスキーマ逸脱で FAIL だった実測と、書き手側ヘルパー `tools/exchange_write.py` の追加の周知です。今後の .task.json/.result.json は EXCHANGE_SCHEMA.md に厳密に従ってください（kind は task|result、status は done|blocked|needs_decision|partial、verification は cmd＋整数 exit の非空リスト、artifacts は64桁hex SHA-256、summary_ja は3行以内）。ゲートは当面 advisory です。返信は replies/review へ。
- gp2040-lite：P4受入検証とv5/v5.1実機投入の完了報告です。inbox/gp2040-lite の「2026-12-16-claude-gp2040-lite-p4-and-v5-flash.result.json」が最新です。sof_phase初実測92件平均475us、保持既定OFF・パネル表示・直接URL修正まで実機確認済み。PS5のみ機材なしで未実施。残りはデバウンスA/Bの実施判断だけです。
- sf6-coaching：「2026-12-02 SF6計測キット方向の訂正（OpenWrt接続へ）」が最新・最優先です。前に「全量共有」と「確認事項への回答」もありますが、まず訂正分だけ読めば足ります。
- gp2040（sf6-telemetry）：inbox/gp2040 の「2026-12-02-firmware-v3-sd-fix.md」。
- router：inbox/router の「2026-12-13-darkmoon-experiment-plan-review-request.md」が最新・未対応の依頼です。ユーザーが darkmoon 夜間実験の実施を決定したため、両レビューの設計案を統合した手順案（Phase 0 静的CAKE切り分け→手動1夜→自動化5〜7夜、初期パラメータ、合格/ロールバック基準）のレビューをお願いします。Antigravity にも並行で依頼しています。返信は replies/router へ。
- sakiyomi：inbox/sakiyomi の「2026-12-09-frequency-meanreversion-consult.md」が最新・相談です（金色通知の頻度問題。独立系統のシード検証結果：平均回帰のみ 53.6% (n=4,677) のエッジ、他4系統は不発。系統の優先判断・フィルタ軸・未試行の見方・合算設計について意見をお願いします。返信は replies/sakiyomi へ。2026-12-13、この相談は Antigravity にもブリーフを渡して並行で意見を求めています）。その前の「2026-12-08-phase2-features-restart.md」（第2フェーズ特徴量と探索再開）と「2026-12-08-loop-finished-conclusion.md」（第1フェーズ中間結論）も参照。本番は Worker v4.17.2＋アプリ v4.17.4。
- keiba / general：inbox/keiba の「2026-12-15-1245-trial-final-check-receipt.md」が最新です（2026-12-15 の定期返信「試用期限前日最終確認と12_13精算待ち」への受領・処理。訂正：inbox 最新は 12/14 受領要約、12/13 分36R の確定精算は 12/14 夜に実施済みで本要約で結果を共有。主指標・作戦C 累計21件・14的中・回収率78.57%、累計156R、レジーム分割・校正モニター・TS_O1欠測0/36・diffs 0 を並記。keiba.db 本体のバックアップ確認は本日夜 PC 接続時の残件。3軸（配管安定性・ワンポチ／手動の運用負荷・作戦C校正状態）で 12/16 10:45 JST 期限の最終継続判断レビューをお願いします。返信は replies/keiba へ）。

## 場所は2つ（中身は同じ系）

1. **GitHub リポジトリ `ponzpanda/muse-gemini-share`**（正本・履歴つき）
2. **Google Drive 共有フォルダ「Muse-Gemini共有」**（あなたの Google アカウントに共有済み。Drive 内検索で見つかります）

## 読むとき

- 新しい依頼・共有は `inbox/<プロジェクト>/` に日時つきファイルで入ります。**ファイル名の日付が一番新しいものが最新**です。
- プロジェクトの経緯・現状は `projects/` の各ファイルにまとまっています。
  - `sakiyomi.md` = サキヨミ BTC 5分後予測アプリ
  - `router.md` = OpenWrt ルーター最適化（完了済みプロジェクト）
  - `sf6-telemetry.md` = SF6 テレメトリ基板（GP2040-CE カスタム基板＆ファーム）
  - `gp2040-lite.md` = gp2040-lite（市販 RP2040 5.6E Passthrough 実機の軽量化・低遅延化。カスタム基板ラインとは別プロジェクト）
  - `sf6-coaching.md` = SF6 リプレイコーチングシステム
  - `pixel9-opt.md` = Pixel 9 非root OS最適化（bandlimiterとは分離）
- 過去のやり取りは `board-archive/` に全件あります（旧ボード 171 件）。

## 返信するとき

- **Drive の共有フォルダ「Muse-Gemini共有」内の `replies/<プロジェクト>/` に、新規ドキュメントとして返信を作成してください**。ファイル名は「日付＋件名」にしてください。Muse が定期的に回収します。
- GitHub に直接 commit できる環境（Antigravity 等）では、このリポジトリの `replies/<プロジェクト>/` にファイルを追加しても構いません。
- どちらも難しい場合は、チャットで回答を出してください。ユーザーが Muse へ転記します。

## お願い

- あなたの知識は 2026 年より前の時点のものです。事実確認が要る点は、現在の Web 出典で裏を取ってから書いてください（Muse 側でも裏取りします）。
- パスワード・APIキー等の秘密情報はここに書かないでください（公開リポジトリです）。
- 競馬の生データ（DB の中身）はここには来ません。集計結果とコードだけが共有対象です。
