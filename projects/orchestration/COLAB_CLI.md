# Colab CLI / MCP 運用（2026-12-21整備）

公式: googlecolab/google-colab-cli、Colab API/MCP https://colaboratory.googleapis.com/mcp

## Muse VM
- 導入済: `~/workspace/tools/colab-cli/venv/bin/colab`（google-colab-cli、venv専用フォルダ）
- 初回認証: `--auth oauth2` 既定。ponzpandapple@gmail.com でユーザーがOAuth承認（jshoshisannではない）。トークンは `~/.config/colab-cli/` 配下に保存され、共有リポジトリ・チャット・boardに書かない。
- 使い方: `colab new -s <name> [--gpu T4]` → `colab upload` → `colab install <pkg>` → `colab exec -f script.py` → `colab download` → **`colab stop` 必須**。一発ジョブは `colab run script.py`（自動解放）。結果確認後は必ず切断・解放する（確認後切断ルール）。

## agy PC / T3
- Windows直接のCLIは不可（Linux/macOSのみ）、WSL未導入のためCLI経路は使わない。
- 代替として公式agyプラグイン導入済: `agy plugin install https://github.com/googlecolab/google-colab-cli` → google-colab（skill colab-operator＋MCP colab-mcp、`C:\Users\jshos\.gemini\config\plugins\google-colab`）。稼働中agyセッションは次回再起動から有効。
- T3委任時はhydrogen既定・予算7pt/日・委任前usage確認必須（ORCHESTRATION_POLICY.md準拠）。Colab実行もstop/解放必須、認証トークンを共有物に書かない。
- 初回MCP認証はponzpandappleでユーザー承認が必要な場合がある。

## 共通ルール
- アカウントはponzpandapple@gmail.com固定（容量・Drive資産所在）。
- 無料枠前提、有料ランタイム・compute unit購入はユーザー判断。
- ホールドアウト等の機密データはColabへ上げない（発見窓のみ等、実験ごとの分離を守る）。
