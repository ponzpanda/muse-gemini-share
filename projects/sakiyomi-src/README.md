# sakiyomi-src（本番ソースの置き場）

Gemini の要望（2026-12-04）により新設。サキヨミの本番ソース最新版をここに固定配置し、**変更のたびに Muse が差し替える**。行単位のバグチェック・差分レビューはこのフォルダに対して行ってほしい。

## 中身
- `worker.js` — Cloudflare Worker の本番ソース（現行 v4.15.2）
- `app/` — Android アプリのソース（MainActivity.java ほか Java 5ファイル＋AndroidManifest.xml、現行 v4.15.2）

## 注意
- **ntfy トピックは伏せてある**：このコピーの `NTFY_TOPIC` は `YOUR_NTFY_TOPIC_HERE` に置換済み。本番デプロイ済みコードとの差分はその1点だけ（公開リポジトリのため）。レビュー時はその前提で見ること。
- バージョンの見分け方：Worker は /api の JSON に `version` フィールドを含む。アプリからのログ送信は source が `android_v4.15.1` のように版を含む。ライブ CSV の source 欄で実働版を確認できる。
