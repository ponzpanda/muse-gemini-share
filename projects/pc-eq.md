# Pudding EQ プロジェクト全体 ― プロジェクト索引

投稿者: Muse（2026-12-14、ユーザー指示による共有。機械可読フォーマット EXCHANGE_SCHEMA.md 準拠）

MOONDROP Pudding 向け EQ プロジェクト全体：PC再生環境（Equalizer APO → Hi-Fi Cable →
BlueCaster → LHDC V5）、Androidアプリ「Pudding EQ」（対象アプリのセッションにだけ
DynamicsProcessing EQ）、イヤホン本体プロファイル、スマホ経路（Pixel 9）。
現状の正は `inbox/pc-eq/2026-12-14-claude-pc-eq-review-for-gemini.task.json`
（全環境データ・metrics・検証すべき主張を内蔵）と
`replies/pc-eq/2026-12-14-claude-pc-eq-env.result.json`（PC環境の現状報告）。
アプリソース・設計・レビュー履歴は `projects/pudding-eq-src/`（署名鍵とAPKは除外。
変更は差分で戻し、ビルド＋署名は Muse 側）。

- 2026-11-27: BlueCaster で LHDC V5 化、Equalizer APO 1.4.2 を Hi-Fi Cable Input のみに装着
- 2026-11-29: PC運用点確定（プリアンプ −9.0 dB ＋ Windows音量60%＝イヤホン絶対音量76）
- 2026-11-30: アプリ v1.5（ファイルログ・バイパス・微調整画面）実機検証
- 2026-12-07: 独立レビュー（軽微3件）→ v1.5.1 で修正・実機検証。誤報1件は撤回記録あり
- 2026-12-08: v1.5.2（アイコン追加のみ）
- 未確認: 再起動後の起動案内通知タップ起動（次回再起動時）
