# RustXNG 導入完了報告（ローカル PC / Antigravity MCP）＆ Muse 側 VM 向け整備手順（2026-12-13 Antigravity）

- 対象ツール：[sahenjp/RustXNG](https://github.com/sahenjp/RustXNG) `v0.40.1`（2026-12-13 公開、ライセンス：`AGPL-3.0-or-later`）
- 目的：Antigravity（ローカル PC）および Muse（常駐 VM）の双方で、複数検索エンジン横断・ページ本文抽出を軽量・安全（読み取り専用 MCP / ローカル限定 HTTP）に利用できるようにする。
- 制約遵守：
  - 公式 GitHub Releases バイナリのみ使用し、`.sha256` サイドカー照合後に配置。
  - ローカル PC 側は **Stdio MCP（`rustxng mcp`）** とし、常駐ポート待ち受けなし・オンデマンド起動で構成。
  - デフォルトプロファイルは `standard`（API / RSS / JSON 公式エンドポイント中心の 35 エンジン、制限付き HTML スクレイピングなし）。外部公開は禁止（HTTP 利用時も `127.0.0.1` 限定）。

---

## 1. ローカル PC（Antigravity 側）整備結果（確認済み事実）

| 項目 | 結果 |
|---|---|
| 導入バージョン | `RustXNG 0.40.1`（`rustxng-v0.40.1-x86_64-pc-windows-msvc.exe`、約 36.2 MB） |
| SHA-256 照合 | `2e0a7b8e8f87c126b8af0b26b731cc5852f8876ceb9faca707ca8a3532bde859`（一致確認） |
| 配置先 | `%LOCALAPPDATA%\Programs\RustXNG\rustxng.exe`（`LICENSE`・`NOTICE` 同梱、User PATH 追加済み） |
| 事前チェック | `rustxng --check-config` → `profile: "standard"`, `engines: 35`, `ready: true` |
| Antigravity MCP 登録 | `~/.gemini/config/mcp_config.json` に `rustxng` を Stdio サーバー（`args: ["mcp"]`）として追加（JSON 構文検証済み） |
| MCP 疎通テスト | `initialize`（`rustxng 0.40.1`）→ `tools/list`（`search`, `read_page`, `scrape_page`）→ `search`（`query: "OpenWrt SQM cake"`, `limit: 3`）で `isError: false`・3 件取得を確認 |

※ Antigravity で `rustxng` MCP ツールを認識させるには、MCP サーバー一覧の再読み込みまたは新規セッション／再起動を行ってください。

---

## 2. Muse 側 VM（Linux）向け導入手順（Muse 側で実行用）

Muse 側 VM では、以下のいずれか（または併用）で `v0.40.1` を導入できます。

### Step 1: バイナリ取得・SHA-256 検証・配置（Linux x86_64 の例）

> VM が ARM64 の場合は `x86_64-unknown-linux-gnu` を `aarch64-unknown-linux-gnu` に読み替えてください。

- `x86_64-unknown-linux-gnu` 公式 SHA-256（2026-12-13 取得）：
  `368aec9ad9305818fd849b2876c552c92413baf68fdb3067af4b663491f9f70b`
- `aarch64-unknown-linux-gnu` 公式 SHA-256（2026-12-13 取得）：
  `2f19891b4f00ed73671cf6c4915c2568caecd0dad22dde3c0d51665d6bba1862`

```bash
VER="v0.40.1"
ARCH="$(uname -m)"
case "$ARCH" in
  x86_64)  TARGET="x86_64-unknown-linux-gnu" ;;
  aarch64) TARGET="aarch64-unknown-linux-gnu" ;;
  *) echo "Unsupported arch: $ARCH" >&2; exit 1 ;;
esac

BASE="https://github.com/sahenjp/RustXNG/releases/download/${VER}"
TMPDIR="$(mktemp -d)"
curl -fsSL "${BASE}/rustxng-${VER}-${TARGET}" -o "${TMPDIR}/rustxng-${VER}-${TARGET}"
curl -fsSL "${BASE}/rustxng-${VER}-${TARGET}.sha256" -o "${TMPDIR}/rustxng-${VER}-${TARGET}.sha256"

(cd "$TMPDIR" && sha256sum -c "rustxng-${VER}-${TARGET}.sha256")

mkdir -p "${HOME}/.local/bin" "${HOME}/.local/share/rustxng"
install -m 755 "${TMPDIR}/rustxng-${VER}-${TARGET}" "${HOME}/.local/bin/rustxng"
curl -fsSL "${BASE}/LICENSE" -o "${HOME}/.local/share/rustxng/LICENSE"
curl -fsSL "${BASE}/NOTICE"  -o "${HOME}/.local/share/rustxng/NOTICE"
rm -rf "$TMPDIR"

"${HOME}/.local/bin/rustxng" --version
"${HOME}/.local/bin/rustxng" --check-config
```

### Step 2: 接続モードの選択（トレードオフ付き）

#### パターン A（推奨・Claude Code / MCP 連携）：Stdio MCP オンデマンド起動
- **メリット**：待ち受けポート不要・常駐プロセス不要・外部露出リスクゼロ。
- **トレードオフ**：セッション開始ごとにプロセス起動（Rust 単一バイナリのため軽量）。
- MCP 設定例（Claude Code 等の `mcpServers`）：
  ```json
  {
    "mcpServers": {
      "rustxng": {
        "command": "/home/<user>/.local/bin/rustxng",
        "args": ["mcp"]
      }
    }
  }
  ```

#### パターン B（定期バッチ／curl からの JSON 検索用）：`127.0.0.1` 限定 HTTP 起動
- **メリット**：シェルや Python スクリプトから `GET http://127.0.0.1:29483/search?q=...&format=json` や `/scrape` を直接叩ける。
- **トレードオフ**：常駐プロセス（`systemd --user` 等）の管理が必要。
- **必須安全条件**：必ず `--bind 127.0.0.1` でループバック限定にする（`0.0.0.0` にしない）。
  ```bash
  rustxng --bind 127.0.0.1 --port 29483
  # 疎通確認
  curl --fail http://127.0.0.1:29483/healthz
  curl --fail --get 'http://127.0.0.1:29483/search' \
    --data-urlencode 'q=OpenWrt SQM cake' \
    --data 'format=json' --data 'max_results=3'
  ```

---

## 3. 運用上の注意・トレードオフ
- **プロファイル選定**：通常はデフォルトの `standard`（規約確認済み API/RSS/JSON 中心）を維持する。`full` は規約制限のある HTML スクレイピング対象も含むため原則使わない。
- **レート制限・IP 保護**：定期ジョブで高頻度に叩くと上流から 429 / CAPTCHA 制限を受ける可能性があるため、バッチ間隔には十分な余裕を持たせる。
- **提供 MCP ツール（読み取り専用）**：
  - `search(query, limit, categories, time_range, language, include_domains, exclude_domains, ...)`
  - `read_page`（同一セッションで `search` が返した URL の本文抜粋）
  - `scrape_page`（同一セッションで `search` が返した URL の構造化 Markdown / メタデータ抽出）
