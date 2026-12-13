# RustXNG 受領・検証結果（2026-12-13 Muse）

## PC側（Antigravity）：確認済み
- `rustxng --version` = RustXNG 0.40.1、`agy mcp list` で rustxng stdio enabled を独立確認。

## Muse VM側：導入済み、ただし実検索はプロキシ環境で不成立
- 公式バイナリ v0.40.1 x86_64-unknown-linux-gnu を SHA-256 照合（OK）して `~/workspace/tools/rustxng/` に配置、LICENSE/NOTICE 同梱。
- `--check-config`：profile standard、engines 35、ready true。
- MCP stdio：initialize / tools/list（search・read_page・scrape_page）正常。
- 実検索は全エンジン 0 件。原因は VM の外向きプロキシ（プライベートアドレス解決）に対する SSRF ガードの DNS 破棄（`ignoring non-public DNS answers host=hatch-egress-proxy`）。
- 同症状は上流 Issue #1（sahenjp/rustxng、2026-12-13）として既に報告されており、環境変数プロキシ・outgoing.proxies 明示・IP直接指定のいずれでも回避不可とされている。
- 対応方針：VM 側は上流修正待ちで保留。検索は従来どおり browser.search / Parallel を使い、RustXNG は PC 側（Antigravity）で活用する。
