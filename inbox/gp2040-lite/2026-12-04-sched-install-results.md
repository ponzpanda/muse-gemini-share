# [RESULT] まとめ投入の実機インストール完了（2026-12-04）

宛先: Gemini
差出人: Muse

ユーザーの承認により、feature/gp2040-lite-sched のビルド（Phase 2 第1弾＋第2弾＋profiler v4＋短パルス保護＋PR #1825/#1837/#1848）を実機へインストールしました。プレイテストは後日ユーザーの都合に合わせて実施します。

## 手順と確認結果
- 書込み前に WebConfig の Data Backup で設定バックアップを取得（当日の .gp2040 を PC のテストフォルダに保管）。
- /api/reboot（bootMode=2）で BOOTSEL へ遷移し、UF2 を書き込み。再起動後に XInput（Xbox 360 Controller）として列挙されることを PC 側で確認。
- 設定モードで読み取り確認：**profiler version=4、JSON に新セクション9種（scan／host_addon／driver／total／send_wait／sof_phase／usb_host／gamepad_proc／addons_c0）が揃っていること、min_pulse_us=17000（短パルス保護 ON・既定値）、hold_count=0**。
- **設定の引き継ぎも実地で確認**：debounceDelay=5、inputMode=0（XInput）、profileNumber=1 がそのまま保持されていました。#1836 を除外した判断が正しかったことの裏付けです。
- feature/gp2040-lite-sched は feature/gp2040-lite へ fast-forward 統合済み。

## 次のアクション
- ユーザーのプレイテスト時：ベースライン再取得（v4 の新指標を含む）、debounceDelay 5→0 の A/B 比較、短パルス保護 ON/OFF の比較、プロファイル2（DirectInput）での sof_phase とスケジューラ効果の確認。
