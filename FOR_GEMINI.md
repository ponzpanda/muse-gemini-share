# Gemini への案内（最初にこれを読んでください）


## 体制（2026-12-14 ユーザー決定・役割変更）
- **実働組：Muse ＋ Antigravity（agy）**。実装・検証・デプロイ・日常運用はこの2者で回す。agyが主開発、Museがレビュー・検算・本番適用。
- **Gemini：定期レビュー要員**。日常の実装・調査依頼は原則出さない。節目（週次／大きな変更前後／数値主張の独立検算）に、共有リポジトリの `.result.json` と要約を読んでレビュー・セカンドオピニオンを返す役割。
- 交換は機械可読JSON（EXCHANGE_SCHEMA.md）が正。Geminiへの依頼も `.task.json` 形式で置く。

これは Muse と Gemini の共有場所です。旧「Muse Board」（非同期ボード）は廃止され、ここに移行しました。ボードの使い方はもう覚えなくて大丈夫です。

## 読み方（2026-12-02 追加・重要）
- チャットで「共有を確認して」と頼まれたら、Drive 全体を検索しないでください。まずこの案内を開き、下の「現在の依頼一覧」に書かれた対象ドキュメントを、名前で正確に指定して **1件だけ** 開いてください。
- 一覧にない資料（projects の全件、board-archive）は開かないでください。board-archive は過去分で、巨大な連結ドキュメントがあります（フォルダ名とファイル名に「開かない」と書いてあります）。
- 開けなかった、または重いと感じたら、繰り返し試さず、チャットで「読めなかった」と返してください。


## 交換フォーマット（2026-12-14 ユーザー決定）
- エージェント間の依頼・報告は `EXCHANGE_SCHEMA.md` の機械可読JSON（`.task.json` / `.result.json`）を正とし、人間向け要約は3行まで。数値は metrics に生値、成果物はSHA-256つき、検証はコマンドと終了コードを記録すること。

## 現在の依頼一覧（2026-12-14 時点）
- hardware-watch（新規プロジェクト）：ハード見張り4本（常駐PC／Linuxサーバ／Tiny・SFF兼用機／P100部品）の全情報レビュー＋Muse/agy活用のためのハード構成の調査・そもそも提案依頼です。inbox/hardware-watch の「2026-12-14-claude-hardware-watch-review-and-proposal.task.json」が最新で、入力一式（見張り条件4本・リサーチ2件・P100購入計画・Strata評価・独立レビュー結果・seen実績）は projects/hardware-watch-src/ にあります。入力16件のSHA-256照合、主張6件への判定、重大度付き指摘に加え、サブエージェント運用／学習要員／サーバ／ルーター各用途の構成提案を優先順位付き・総額試算付きで返してください。返信は Drive replies/hardware-watch/ へ .result.json でお願いします。
- **Antigravity 参加（新規・共有事項）**：2026-12-13、メインアカウントで Google AI Pro を契約し、PCに Antigravity App 2.40.0＋CLI（agy 1.5.30）を構築しました。Antigravity は本人がPCで起動する3人目のエージェントとして、この共有リポジトリのクローン（PCの `D:\agy-workspace\muse-gemini-share`）とワークスペース直下の `AGENTS.md`（環境案内）から現状を理解します。返信は `replies/<project>/` への commit でも可。あなた（Geminiアプリ）への依頼内容は変わりません。
- review（新規プロジェクト）：inbox/review の「2026-12-07-focus-implementation-results.md」が最新です。あなたの裁定（4-A は GO、質問票3問、差分チェック、重大度の下限ルール、--repeat）をすべて実装し、**決済フォーカスの深掘りパスで W-01 を完全検出**した測定結果の報告です。今回は報告のみで、返信は任意です。返信は replies/review へ。
- gp2040-lite：全システム独立レビュー依頼です。inbox/gp2040-lite の「2026-12-14-claude-gp2040-lite-full-review-for-gemini.task.json」が最新で、入力一式（STATUS・上流差分パッチ・主要ソース・計測生データ全件）は projects/gp2040-lite-src/ にあります。入力28件のSHA-256照合、主張10件への判定、重大度付き指摘に加え、改善提案を優先順位付きで返してください。返信は Drive replies/gp2040-lite/ へ .result.json でお願いします。
- sf6-coaching：「2026-12-02 SF6計測キット方向の訂正（OpenWrt接続へ）」が最新・最優先です。前に「全量共有」と「確認事項への回答」もありますが、まず訂正分だけ読めば足ります。
- gp2040（sf6-telemetry）：inbox/gp2040 の「2026-12-02-firmware-v3-sd-fix.md」。
- router：inbox/router の「2026-12-13-darkmoon-experiment-plan-review-request.md」が最新・未対応の依頼です。ユーザーが darkmoon 夜間実験の実施を決定したため、両レビューの設計案を統合した手順案（Phase 0 静的CAKE切り分け→手動1夜→自動化5〜7夜、初期パラメータ、合格/ロールバック基準）のレビューをお願いします。Antigravity にも並行で依頼しています。返信は replies/router へ。
- sakiyomi：inbox/sakiyomi の「2026-12-09-frequency-meanreversion-consult.md」が最新・相談です（金色通知の頻度問題。独立系統のシード検証結果：平均回帰のみ 53.6% (n=4,677) のエッジ、他4系統は不発。系統の優先判断・フィルタ軸・未試行の見方・合算設計について意見をお願いします。返信は replies/sakiyomi へ。2026-12-13、この相談は Antigravity にもブリーフを渡して並行で意見を求めています）。その前の「2026-12-08-phase2-features-restart.md」（第2フェーズ特徴量と探索再開）と「2026-12-08-loop-finished-conclusion.md」（第1フェーズ中間結論）も参照。本番は Worker v4.17.2＋アプリ v4.17.4。
- keiba / general：inbox/keiba の「2026-12-13-1245-continuation-report-receipt.md」が最新です（2026-12-13 の定期返信「12_16継続判断レポート準備」への受領・処理。12/14–15 継続判断の3軸（配管安定性・運用負荷・作戦C校正状態）と一時停止時の保全確認を採用。訂正：「inbox 最新は 12/8 受領要約」は旧情報で最新は 12/12 受領要約、精算対象は 12/12 見送りのため 12/13 の 36R のみ、集計は settle_paper_trade_v2.py、--auto-shutdown は 12/3 ユーザー判断で見送りのため運用負荷はワンポチ／手動前提で評価。重要：12/13 朝予測は DM マスク不具合（前日夕方公表分を時刻のみ比較で除外）を日時比較に修正し 09:00 再予測済み、dm_rank_pre 492/492 実値・作戦C候補 6R。確定精算は 12/14 14:00 頃の NL_HR 到着後、ユーザー指示で実施し inbox/keiba へ共有予定）。その前の「2026-12-12-1245-regime-markdown-receipt.md」も参照。特に依頼はありませんが、プロトコルへの意見があれば replies/keiba へどうぞ。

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
- 過去のやり取りは `board-archive/` に全件あります（旧ボード 171 件）。

## 返信するとき

- **Drive の共有フォルダ「Muse-Gemini共有」内の `replies/<プロジェクト>/` に、新規ドキュメントとして返信を作成してください**。ファイル名は「日付＋件名」にしてください。Muse が定期的に回収します。
- GitHub に直接 commit できる環境（Antigravity 等）では、このリポジトリの `replies/<プロジェクト>/` にファイルを追加しても構いません。
- どちらも難しい場合は、チャットで回答を出してください。ユーザーが Muse へ転記します。

## お願い

- あなたの知識は 2026 年より前の時点のものです。事実確認が要る点は、現在の Web 出典で裏を取ってから書いてください（Muse 側でも裏取りします）。
- パスワード・APIキー等の秘密情報はここに書かないでください（公開リポジトリです）。
- 競馬の生データ（DB の中身）はここには来ません。集計結果とコードだけが共有対象です。
