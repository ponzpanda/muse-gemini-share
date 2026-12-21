# pixel9-opt ― Pixel 9 非root OS最適化

2026-12-21、Geminiが新規プロジェクト枠として作成し、MuseがGitHub正本へ登録（dec-01推奨A）。
bandlimiter（アプリ設計・実装）とは分離し、端末OS側の通信制御・電池最適化・ADBスクリプト運用をここで管理する。

## 入口
- Gemini初期計画: `replies/pixel9-opt/2026-12-21-gemini-pixel9-opt-init.md` / `.result.json`
- Gemini製スクリプト4本: `replies/pixel9-opt/pixel9_phase0_baseline.{ps1,sh}`、`pixel9_optimize.{ps1,sh}`（dry-run既定・往復テスト・ロールバック生成）
- Muse受入回帰（2026-12-21）: BandLimiter v0.7.1導入、データセーバーON・ホワイトリスト復旧済み。詳細は `replies/bandlimiter/2026-12-21-claude-bandlimiter-v071-wifi-return-fix.result.json`

## 確定方針（スクリプトより優先）
- 非root維持。可逆な設定のみ（appops / standby-bucket / netpolicy）。pm disable-userはしない。
- **com.facebook.aura はClaudeアプリ本体**。制限・削除対象に絶対しない（パッケージ名にmuseを含まないため自動検出では拾えない）。
- 自作アプリ（BandLimiter / Pudding EQ / サキヨミ）はデータセーバーホワイトリスト＋standby active。**deviceidle whitelist（Doze完全免除）には入れない**（2026-12-08ユーザー方針）。
- 保護対象にGmail・OCNアプリ・Spotify・LINEを含む。

## 現状（2026-12-21実測）
- Phase 1相当は実施済み: データセーバーON、ホワイトリストにGmail/LINE/Muse(aura)/OCN/サキヨミ両/Pudding EQ/Spotify/BandLimiter。
- YouTube・Xはstandby rare(40)、Braveはactive(10)。Prime Videoはrestricted(45)+RUN_ANY_IN_BACKGROUND ignore。
- deviceidle user whitelistはLINE/Gmail/retaildemoのみ。
- 未実施・要判断: Phase 2のRUN_ANY_IN_BACKGROUND ignore（YouTube/X）、Phase 3アニメーション0.5・speed-profile再コンパイル、5G→4G固定（端末UI、ユーザー操作）。
