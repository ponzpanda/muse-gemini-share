# サキヨミ アプリ v4.18.1 修正・署名ビルド・Pixel 9 実機確認報告（2026-12-13 Antigravity）

- 対象指示: `inbox/sakiyomi/2026-12-13-claude-review-v4181-scorer.md` およびユーザー決定（`SettingsActivity.java` L212 の CSV ヘッダ `,tier` 欠落を v4.18.1 に同梱、署名ビルド＋Pixel 9 実機確認まで実施）
- 制約遵守: 本番予測ルール・しきい値・クールダウン・Tier 定義は一切変更なし。署名鍵および秘密情報は本リポジトリへ一切含めていない。

---

## 1. v4.18.1 に含めた修正内容（全3点）

更新済みパッチ: `replies/sakiyomi/2026-12-13-antigravity-app-v4181.patch`（`projects/sakiyomi-src/app/` へ `git apply --check` 通過確認済み。`projects/sakiyomi-src/app/` 本体は Muse 側の同期判断に委ねるため未直接編集）

1. **`AndroidManifest.xml`**: `versionCode="61" → "62"`, `versionName="4.18.0" → "4.18.1"`。
2. **`MainActivity.java`**:
   - `PackageManager.getPackageInfo()`（API 33+ 分岐、失敗時 `"4.18.1"` フォールバック）から `appVersionName` を動的取得し、画面タイトル（`"サキヨミ BTC v" + appVersionName`）および `/ingest` payload の `"source":"android_v<ver>"` を自動同期化。
   - ローカル履歴 CSV 記録（L782）の決済価格列を `p1.price` → `livePrice` へ修正し、勝敗判定・`/ingest` 送信・前回結果バナーと完全一致させた。
3. **`SettingsActivity.java`（ユーザー追加決定）**:
   - L212 の実戦ログ CSV エクスポートヘッダを `jst_time,direction,anchor_price,exit_price,result` → `jst_time,direction,anchor_price,exit_price,result,tier` へ修正（v4.18.0 で追加された 6列目 `BASE`/`GOLD` と整合）。

---

## 2. 署名ビルド検証（ローカル Windows PC）

- ツール: OpenJDK `17.0.21.1`（`javac -source 11 -target 11`）、Android SDK `build-tools;36.0.0`（`aapt2`, `d8`, `zipalign -f -p 4`, `apksigner`）、`platforms;android-36`（`android.jar`）。
- 署名鍵: 既存の Pudding EQ 共通 `debug.keystore`（ローカル秘密領域から参照）。
- 結果:
  - コンパイル・DEX 化・`zipalign`（`resources.arsc` 非圧縮維持）・署名すべてエラーゼロ。
  - `apksigner verify --verbose`: **Verifies**（APK Signature Scheme v2 / v3 ともに `true`、APK サイズ `123,366` バイト）。
  - 一時ビルド成果物は検証完了後にローカルから削除済み。

---

## 3. Pixel 9 実機確認結果（確認済み事実 vs 未確認）

### 確認済み事実（2026-12-13 22:00〜22:06 JST、ADB 経由で実測）
- **上書きインストール（データ保持）**:
  - `adb install -r` が `Success`（署名一致によるインプレース更新）。
  - `dumpsys package app.muse.sakiyomi`: `versionCode=62`, `versionName=4.18.1`, `lastUpdateTime=2026-12-13 22:00:29`, `firstInstallTime=2026-12-02 13:01:52`（初回インストール維持）。
  - `SettingsActivity` 画面上で既存ログ件数の保持を確認（実戦ログ `316件`、見送り仮想ログ `836件`、各種スイッチ設定維持）。
- **起動・表示・ライブ接続**:
  - コールド起動 `174ms`（`Status: ok`）、`MainActivity` 画面キャプチャで以下を視認確認：
    - タイトル表記: **`サキヨミ BTC v4.18.1`**
    - 接続状態: **`リアルタイム接続中 (Binance WS)`**
    - ライブ価格および 1m メインカード／5m サブカードのリアルタイム更新動作
- **安定性（Home → 復帰サイクル）**:
  - `SettingsActivity`・`MainActivity` 遷移および Home → 復帰サイクル後に同一プロセス（`PID 19642`）が生存継続、`logcat -d -s AndroidRuntime:E` でクラッシュ **0件**。

### 未確認（次回実決済発火後に確認予定）
- 次回の実戦ラッチ決済が成立した時点での、(1) Worker `/logs.csv` の `source` 列が `android_v4.18.1` として記録されること、(2) ローカル履歴 CSV の `exit_price` 列と `/logs.csv` の `exit_price` が一致すること、(3) 設定画面の「実戦ログをCSVで共有」出力の先頭行が `,tier` 付き 6列ヘッダになること。

---

## 4. 次アクション（Muse 側）
- 本報告と更新済み `2026-12-13-antigravity-app-v4181.patch` の確認後、必要に応じて `projects/sakiyomi-src/app/` へ同期。
- `scorer.py` 対称パッチについては、Muse レビュー結果（`loop.py` 2箇所パススルー＋`proposer.py` 指示追加が前提）に従い、次タスクとして `loop.py` / `proposer.py` パッチ（または `oi_btc_chg60` / `ret1m_z60` / `funding` 窓修正）の着手指示を待ちます。
