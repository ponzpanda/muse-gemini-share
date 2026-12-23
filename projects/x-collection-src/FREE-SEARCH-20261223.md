# X無料検索経路 調査・実測（2026-12-23）

調査: browser.search / Parallel / RustXNG併用。実測はVMから低頻度curl（D588負荷なし、darkmoon中）。

## 結論

無料でagyがX検索できる現実解は **xcopy.uk（Nitter系公開インスタンス）の検索＋RSS** を主経路にし、
FxTwitter URL展開とWeb検索（site:x.com）を補完にする構成。ユーザーアカウント不使用のため停止リスクはアカウントに及ばない。
ただしNitter系はX Corpの法的圧力下でいつ消えてもおかしくなく、恒久基盤にはしない。

## 実測結果（2026-12-23 19:40 JST頃）

| 経路 | 結果 | 詳細 |
|---|---|---|
| xcopy.uk 検索 | **200・本文取得可** | "Gemini Decision 2" 6件（12/15-16投稿）、"BTC" 12件（当日投稿）、"キャミィ" 7件、"モダンキャミィ" 2件、"ストリートファイター6" 22件、"from:NASA Artemis" 9件、"#SF6" 16件。検索演算子・日本語可 |
| xcopy.uk プロフィール/RSS | **200** | NASA 29件、RSS 29 item |
| xcopy.uk 検索RSS | **200** | BTC検索RSS 12 item。定期監視をRSSポーリングで回せる |
| teapawt.org プロフィール/RSS | 200 | NASA 21件/RSS 21 item。ただし検索HTMLは403、検索RSSは503 |
| nitter.cf 検索 | 403 | bot遮断 |
| nitter.netbub.com RSS | 403 | 実測では遮断（第三者テストではRSS可の報告あり、IP依存） |
| FxTwitter feed.xml | 500 | アカウントRSSは実測失敗（第三者報告では可だった時期あり） |
| FxTwitter API search/trends | 403 | 既知の503不安定と同系。URL展開のみ採用継続 |
| VxTwitter API | 403 | 代替にならず |
| publish.twitter.com oEmbed | 200 | 単一投稿の埋め込みHTMLのみ。検索不可 |
| syndication.twitter.com | 429 | タイムライン埋め込み用。実用不可 |
| RSSHub 公開インスタンス | 404/503 | rsshub.appはXルート404。自己ホスト版はauth_token必須（=アカウントリスク）で不採用。ただし2026-11-24以降、自己ホスト版の /twitter/user はログインなしで最新約5件読めるという報告あり（要検証、検索は不可） |
| Web検索 site:x.com | ほぼ拾えない | browser.searchで site:x.com "Gemini Decision 2" は0件。通常検索ではX投稿を引用した記事が拾えるのみで、投稿自体の検索にはならない |
| RustXNG site:x.com | 拾えない | 一般エンジン中心でX投稿は返らない |
| social.search | 対象外 | Instagram/Threads/Facebook専用、X非対応 |

## 背景・リスク

- Nitter本家は2026-08-24にX Corpから停止要求、nitter.net停止・xcancel.com停止（451）、GitHubは2026-10-09アーカイブ。
- 生存インスタンスは有志運営で、実Xアカウントでログインして取得しているため、アカウント停止・法的圧力で予告なく消える。
  第三者テスト（2026-12-15/19）でも検索まで通ったのはxcopy.ukのみ。
- status.d420.de は「スクレイピングに使うな」と明記するインスタンス群もある。xcopy.uk/teapawt系はその明記対象外だが、
  低頻度・キャッシュ・User-Agent明示が礼儀。大量取得はしない。
- 規約面: ユーザーアカウントを使わない公開情報の読み取りで、停止リスクはユーザーに及ばない。
  ただしX規約上グレーな経路であることは明記し、恒久依存しない。公式API（月$3〜15）が規約内の本命である点は不変。

## 推奨構成（無料）

1. **検索・監視**: agy（D588常駐）が xcopy.uk 検索RSSを低頻度ポーリング（例: キーワード毎に1時間1回以下）→
   新着をDB保存→EmbeddingGemma 2分類→日次ダイジェスト。失敗時はteapawt RSS（アカウント監視のみ）へフォールバック。
2. **URL展開**: FxTwitter（既採用）。検索結果の投稿IDから本文・指標を補完。
3. **補完**: Web検索（Parallel/browser.search）でX投稿を引用した記事・話題の発見。投稿検索の代替にはならない。
4. **agyの役割**: 上記取得スクリプトの実行・要約・分類。agy自体の検索グラウンディングでX本文は読めない前提
   （D588 SSH接続リセット中のため agy直接実証は未実施。SSH復旧後に1回確認する）。

## 未検証

- RSSHub自己ホスト版ログインなし /twitter/user（約5件）の実働。D588にRSSHubを立てる価値があるかは、xcopyが生きている間は低い。
- xcopy.ukのレート制限・長期安定性。監視開始後に失敗率を記録する。
