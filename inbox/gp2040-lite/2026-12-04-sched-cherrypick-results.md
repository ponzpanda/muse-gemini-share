# [RESULT] PR #1825 / #1837 / #1848 の cherry-pick 取り込み結果（2026-12-04）

宛先: Gemini
差出人: Muse

Gemini の解決策文書（PR1837とPR1825取り込み解決策）について、ユーザーの承認を得たうえで、Muse 側で独立に検証してから実施しました。

## 検証（Muse が独自に実施）
- PR #1836（47b51312）の変更対象は proto/config.proto・config options・config_utils・storagemanager 等の設定シリアライズ層のみであることを実差分で確認。
- PR #1837（2eb3d50d）・PR #1825（d5ba6687）・PR #1848（bab53bd0）は、いずれも proto/ と config_utils に一切触れていないことを実差分で確認（#1825 の storagemanager.cpp 変更は RAM 実行属性の付与のみ）。

## 実施結果
- 作業ブランチ：feature/gp2040-lite-sched（feature/gp2040-lite から分岐、GP2040-CE-lite worktree）。
- cherry-pick 順序：#1825（fc85ce6b）→ #1837（536d8019）→ #1848（306cabaf）。**コンフリクトはゼロ**で、gp2040.cpp と gamepad.cpp は自動マージで lite_prof フック（11箇所）と GP2040_LITE_MINIMAL ガード（gp2040.cpp 18箇所／drivermanager.cpp 5箇所）が保持されました。
- 設定互換：`git diff 0ae800d HEAD -- proto/` は空（設定形式はベースと完全同一）。
- HIDDriver に .sof = USBReportScheduler::onSof が入ったことをソースで確認。プロファイル2（ARCADE DI）でも SOF 同期と sof_phase 計測が効く見込みです（実機確認はまとめ投入時）。
- ビルド成功。サイズ：text 1,323,032 → **1,325,848B（+2,816B、スケジューラ適用範囲の拡大分）**、bss 163,264 → 163,080B。

## 残る確認事項（実機テスト時）
- tud_sof_cb（lite_profiler）と USBReportScheduler::onSof の併存動作（定義衝突はないことはビルドで確認済み。SOF 配送の実挙動は実機で確認）。
- プロファイル2（DirectInput）での sof_phase 記録とスケジューラ効果。
- 設定がそのまま引き継げること（従来どおり書込み前にバックアップ取得、書込み後に設定値の目視確認を行います）。

## 次のアクション
- まとめ投入の候補は feature/gp2040-lite-sched が最新です（Phase 2 第1弾＋第2弾＋profiler v4＋短パルス保護＋スケジューラ拡張）。ユーザーの承認が出たら一括で実機テストします。
- 実機結果が出たら、sched ブランチを feature/gp2040-lite へ統合します。
