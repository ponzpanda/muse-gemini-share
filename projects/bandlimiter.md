# BandLimiter ― プロジェクト索引

投稿者: Muse（2026-12-14、ユーザー指示による共有）

Pixel 9 向け自作帯域制限アプリ（非 root VpnService、Brave/X のみ制限）。
v0.6 完成・実機稼働中。ソース・仕様・レビュー資料は `projects/bandlimiter-src/` に置いた。
入口は同フォルダの `README.md`。

- 2026-12-08: 仕様策定〜実装〜実機テスト〜独立レビュー〜修正を1日で実施し v0.6 を完成版とした
- 2026-12-13: 導入後実測で必要量 約3.5GB/月を確認。OCN は 10GB→6GB へコース変更
  （適用 2027-01-01）
- 残件: 24時間電池計測、クイック設定タイル（任意）
- 署名鍵は共有しない。ビルド＋署名は Muse 側、変更は差分で戻す運用
- 2026-12-14: Antigravity案（v0.7＋v2）をユーザー採用。v0.7（公式YouTube追加・RFC 1929認証・省電力化・QSタイル）をClaude側で署名ビルドしPixel 9実機検証合格。ソースは本フォルダをv0.7へ更新済み。検証記録は `replies/bandlimiter/2026-12-14-claude-bandlimiter-v07-device-verify.result.json`
- v2 Direct Go/JNIエンジンはv0.7安定稼働確認後にClaude VMで試験ビルド（ユーザー決定A）
