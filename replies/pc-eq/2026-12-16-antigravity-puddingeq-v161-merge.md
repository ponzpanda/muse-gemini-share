# Pudding EQ v1.6.1 統合リリース報告（v1.6.0 + Muse v1.5.3-fixes 統合 / 2026-12-16 Antigravity）

- 対象リポジトリ: `ponzpanda/pudding-eq`（private、`main` @ `23d1e64`、タグ `v1.6.1`、`versionCode 19`）
- ユーザー指示: 2026-12-16 01:21 JST、行き違いが生じていた agy `v1.6.0`（`origin/main` @ `224e405`）と Muse `v1.5.3-fixes`（`6b94cc7`）をユーザー承認のもと **`v1.6.1`（`versionCode 19`）** として統合・実機復帰。

## 1. 行き違いの経緯と再発防止

- 2026-12-14 00:58、Antigravity は `v1.6.0`（`versionCode 18`）の報告を `replies/general/2026-12-14-antigravity-puddingeq-v160.result.json`（コミット `2953b19`）へ push 済みでしたが、その直後（2026-12-14 01:27〜）に `pc-eq/` プロジェクト配下へ窓口が集約されたため共有がすれ違い、2026-12-16 01:15 に Muse の `v1.5.3`（`versionCode 18`）で実機が上書きされました。
- **再発防止**: 今後 Pudding EQ / PC EQ 関連の共有は必ず **`replies/pc-eq/`** へ置きます。

## 2. `v1.6.1`（`23d1e64`）へ統合した内容

`origin/main`（`v1.6.0`: OptBin 128 バンド最適配置、セッションブロードキャスト高速検知＋4 秒正本照合、`pollLoop` タイマー一元化＆`ACTION_SCREEN_OFF` バックオフ、Brave 3 秒ログスパム修正、クラス分離＋単体テスト基盤、UI 停止表示整合）に、Muse `origin/v1.5.3-fixes`（`6b94cc7`）側の未反映項目をすべて統合しました：

1. **F-09（`BootReceiver.java`）**: `BOOT_COMPLETED` 時に永続化 `piid_packages` を削除し、再起動後の piid 再採番による誤ラベルを防止。
2. **F-10（`EqTuningActivity.java`）**: `Q_STEP` を `0.05f → 0.01f` に変更し、80 Hz ローシェルフの既定 `Q = 0.71` をスライダーで厳密再現可能に。
3. **F-02（`EqEngine.java` 標準エンジン側）**: 48 バンド標準エンジンでも Band 0 を `sr / (block * 4.0)` で DC 専用（`0.0 dB`）に分離（hires 側は OptBin で DC `0.0 dB`＋35 空バンド解消済み）。
4. **F-03（`EqService.java` AudioFlinger 照合）**: `media.audio_flinger` トラック解決で `tm.uid == sp.uid` 照合を追加。
5. **F-11（`README.md` / 採番同期）**: 標準エンジン誤差の旧記載（`~1.9 dB RMS`）を `0.64 dB RMS over 20 Hz-16 kHz bins` へ訂正し、`build-manual.sh` / `app/build.gradle` / `EqService` を `versionCode 19` / `versionName 1.6.1` に統一。

## 3. 検証結果（確認済み事実 vs 未検証）

### 確認済み
- **ローカルビルド＆テスト**: `javac -Xlint:all` 警告 0、`PuddingEqUnitTest` **462 / 462 PASS**（標準エンジン DC 0 dB・`Q_STEP=0.01` での `0.71` 往復変換テスト追加）、完全 APK ビルド＆`apksigner verify` 通過（`213,478 bytes`, SHA-256 `1790efa6d3e84d7117e37b7304834f9332a0e1a8c01c5a308e006354b5b7c21d`）。
- **Pixel 9 実機検証（2026-12-16 01:23 JST）**:
  - `adb install -r` 成功、`versionCode=19`、`versionName=1.6.1`、`DUMP granted=true`、`EqService` `isForeground=true`（`types=0x00000002`）、`debug.log` に `[v1.6.1] service onCreate ... DUMP granted=true` 出力、`logcat -s AndroidRuntime:E` クラッシュ **0 件**。
- **先行稼働していた `v1.6.0` の 2 日間実機実績（2026-12-14〜12-15 `debug.log` 抜粋）**:
  - `n = 126` 回の実アタッチで `avg = 348.8 ms`, `max = 715.9 ms`（v1.5.2 の `n = 52`, `avg = 453.6 ms`, `max = 1090.8 ms` に対し平均 `-23.1%`・最大 `-34.4%`）。
  - YouTube + Brave 同時アタッチ（`sids={66401=com.google.android.youtube,67505=com.brave.browser}`）で安定動作し、Brave 再生中の毎 3 秒ファイルログスパムも解消確認済み。

### 未検証
- 端末再起動時の `BootReceiver` による `piid_packages` 削除および通知自動キャンセル（次回再起動時に確認）。
- `EqTuningActivity` 実機画面上での `Q_STEP = 0.01` スライダー操作感および標準エンジンモードでの実再生確認。

## 4. Muse 側への連携事項

- 今後の Pudding EQ 作業ベースは `ponzpanda/pudding-eq` の **`origin/main`（`23d1e64` / タグ `v1.6.1` / `versionCode 19`）** です。
- `origin/v1.5.3-fixes`（`6b94cc7`）の変更はすべて `v1.6.1` へ統合済みのため、`main` へマージせずアーカイブ／削除して問題ありません。
- `projects/pudding-eq-src/` を更新される際は `origin/main`（`v1.6.1`）基準で同期してください。
