# Pudding EQ v1.6.0 システム全体レビュー・改善・実機検証報告（2026-12-14 Antigravity）

- 対象リポジトリ: `ponzpanda/pudding-eq`（private、`main` `22e5784` → `224e405`、タグ `v1.6.0` / `versionCode 18`）
- 制約遵守: 確定 6 バンド RBJ カーブ（50/80[LS]/200/2500/4500/8200 Hz）・プリアンプ `-2.25 dB`・安全網リミッター（`-1.0 dB / 1 ms / 60 ms / 10:1`）・対象 5 アプリ・パッケージ名（`app.muse.puddingeq`）・署名鍵・外部依存ゼロ（手動ビルド互換）・ロック外エフェクト生成＋世代チェック不変条件・`enforceIntentFilter` 不採用をすべて維持。

## 1. 実施した改善（全 6 コミット）

1. **`cda77ff` — `EqEngine` / `SessionDumpParser` 抽出＋純粋 Java 単体テスト基盤**
   - `EqService` から DSP 計算（`EqEngine`）と `dumpsys` パーサー（`SessionDumpParser`）を Android 非依存クラスへ分離し、`app/src/test/java/app/muse/puddingeq/PuddingEqUnitTest.java` を新設。
   - 同一 UID の 2 つ目以降のプレイヤーで `uidTargetCache` ヒット時に `pkg=null` となるバグを修正（単一 `uidTargetPkg` マップへ統合）。
   - 複数セッションレスプレイヤーを `started` 優先で全件保持、`seenPiids` を `state`/`sid` フィルタ前に記録、`piid_packages` 永続化対象を `TARGET_PACKAGES` 限定かつ降順決定論的シリアライズに変更（非ターゲット音による押し出しと無意味な `SharedPreferences` 書込みを防止）。
   - 異常数値（`NaN`/`Infinity`/`Q<=0`/整数オーバーフロー）防御を追加。
2. **`d397bd3` — `EqService` ライフサイクル・リトライ・ポーリング・スレッド安全性強化**
   - 遅延 hires リトライ期限チェックを `tryBuildFx` の前へ移動（2秒待機中の連打および期限後の 2 回連続実行バグを解消）、期限 +20ms で再起床予約、終了セッションのリトライ/パッケージ残存を掃除。
   - 単一 `pollRunnable` と `hasCallbacks`（API 29+）でポーリング再スケジュールを一元化し、連続 `AudioPlaybackCallback` poke を合流。画面オフ 60 秒バックオフの張り付きバグ解消および `ACTION_SCREEN_OFF` での即時バックオフ対応。
   - `ACTION_RECREATE` / `ACTION_SET_EQ_ACTIVE` / `ACTION_APPLY_CURVE` / `AudioDeviceCallback` を `pollThread` へオフロードし、ライブ更新時は稼働中エンジン（hires / standard）のみ遅延計算。
   - DUMP 権限未付与時は `/system/bin/dumpsys` の fork を抑止。`engineFallback` 共有フラグを廃止して実稼働エンジン・競合・権限不足を `updateStatus()` へ一元化。
   - `DebugFileLog`（`DateTimeFormatter` + ローテーション + 行境界トリム）を抽出し、`KEY_DEBUG` の排他保護と定常 3 秒ポーリング同一サマリの書込み抑止を実装。`APP_VERSION` を `PackageManager` から動的取得。
   - `startForeground` で `FOREGROUND_SERVICE_TYPE_MEDIA_PLAYBACK` 明示、`onCreate` で `BootReceiver.BOOT_NOTIF_ID` 自動キャンセル、`BootReceiver.onReceive` に `intent == null` 防御を追加。
3. **`948a39c` — `UiTheme` 共通化と Activity UX / 状態同期修正**
   - `MainActivity` / `EqTuningActivity` の重複 M3 Dynamic Color・Edge-to-Edge・カード/スイッチ/SeekBar・安全なサービス起動ヘルパー（約 200 行）を `UiTheme` へ集約。
   - `MainActivity`: `KEY_DEBUG` 更新時は `debugView` のみ更新、`gain_*`/`q_*` 変更も監視、緊急停止 OFF 時の表示・バッジ・ボタン無効化を整合、プログラム同期時のスイッチ誤発火を `updatingUi` で防止。
   - `EqTuningActivity`: ドラッグ中の毎フレーム `SharedPreferences` 書込みを廃止し、離した時（および非タッチ入力時）に 1 回だけ保存＋適用。プリアンプ基準表示を `EqSpec.DEFAULT_PREAMP` 参照へ統一。
4. **`b078dfc` — 遅延リトライ統合と `DumpsysRunner` 抽出**
   - global リトライを `hiresRetryAtMs`（`sid=0`）へ統合して `buildEffectWithRetry` に一本化。`dumpsys` ストリーミング実行を `DumpsysRunner`（`media.audio_flinger` も行単位ストリーミング）へ分離し、フォールバックアプリ名を `EqSpec.fallbackAppLabel` へ集約。
5. **`18c283f` — 提案 1（OptBin: DC 専用分離＋128 バンド最適ビン配置）**
   - v1.5 の `targetBin[0] = 0.0` は `edges[0] = 25.0 Hz`（`binStop = 1`）のままだったため、Band 0 が bin 0 (DC) と bin 1 (23.4 Hz) を合算平均して DC `+3.049 dB` 増幅かつ 23.4 Hz `-3.049 dB` 減衰となり、さらに 128 バンド中 35 バンドが空バンドになっていた。
   - Band 0 を `0.25 * binWidth`（48 kHz 時 約 5.86 Hz）で bin 0 (DC = `0.000 dB`) 専用とし、低域ビンを 1 対 1 配置、残りを高域対数配置へ改善。
   - 48 kHz / FFT 2048 の理論再現誤差（20 Hz–20 kHz）: RMS `0.1626 dB → 0.0849 dB`（-47.8%）、最大誤差 `3.0493 dB @ 23 Hz → 0.4370 dB @ 8695 Hz`、実効バンド `93/128 → 128/128`（確定 6 バンド RBJ 目標カーブ自体は不変）。
6. **`224e405` — 提案 2（セッションブロードキャスト高速検知）＋Brave 3秒ログスパム修正＋v1.6.0 採番**
   - `ACTION_OPEN/CLOSE_AUDIO_EFFECT_CONTROL_SESSION` の動的レシーバー（API 33+ `RECEIVER_EXPORTED`）を追加。`sessionId > 0` かつ `TARGET_PACKAGES` 一致のみ受理し、`dumpsys` 待ちを飛ばして即時アタッチ（Issue #2/#3 対策）。
   - 4 秒の猶予ウィンドウ（`BROADCAST_GRACE_MS`）を設け、正本 `dumpsys audio` で未確認のセッション（偽装・未再生終了）は自動解放する安全設計。
   - Pixel 9 実機 `debug.log` で確認された Brave 再生中の毎 3 秒 `sessionless player pid=... -> track session ...` ファイルログ連打を、未アタッチ時の初回のみ記録するよう修正。
   - `versionCode 18 / versionName 1.6.0` へ同期（`build-manual.sh`, `app/build.gradle`, `EqService`, `README.md`）。

## 2. 検証結果（確認済み事実 vs 未検証事項）

### 確認済み（ローカル＋Pixel 9 実機）
- **ビルド・テスト**: `javac -Xlint:all` 警告 0、`PuddingEqUnitTest` **458/458 PASS**、Mutation テストで検出力確認、`aapt2` / `d8` / `zipalign` / `apksigner sign & verify` すべて正常終了（APK `213,478 bytes`、SHA-256 `485ae7af3845ba5c4498824a4b3fda990d5ad540d0452a56b10c86d5faae2637`）。
- **Pixel 9 実機（2026-12-14 JST）**:
  - `adb install -r` 成功（インプレース更新、`versionCode=18`, `versionName=1.6.0`, `DUMP granted=true`）。
  - `am start -W -n app.muse.puddingeq/.MainActivity`: コールド起動 `305 ms`、`EqService` `isForeground=true`（`types=0x00000002` = `mediaPlayback`）、`debug.log` に `[v1.6.0]` バナー出力。
  - 実在する無音アイドルセッション `sid=63737` へのパッケージ限定テストブロードキャストで以下を実機確認：
    - OptBin hires コンフィグ（`edges[0] ≈ 5.86 Hz`, 128 バンド）が Pixel 9 AIDL Audio HAL で **エラーなし・フォールバックなし**で生成成功（`effect created sid=63737 engine=hires enabled=true`）。
    - `source=broadcast` fast-path 遅延: `broadcastToAttach=281.9 ms`（v1.5.2 ベースライン実測 `avg=453.6 ms`, `n=52` に対し -37.9%）。
    - 4 秒猶予経過後の次回 `dumpsys` 照合で `effect released sid=63737 reason=session_ended` → `state=idle` へ自動解放。
  - `logcat -s AndroidRuntime:E`: クラッシュ **0 件**。

### 未検証（実運用で観察予定）
- 対象 5 アプリ（Spotify / YouTube / YouTube Music / Brave / Sony Music）の実再生時に、各アプリが `ACTION_OPEN_AUDIO_EFFECT_CONTROL_SESSION` を実際に送出するか否か（非送出アプリは既存の `AudioPlaybackCallback` + `dumpsys` 経路で従来どおり動作）。
- OptBin により 23.4 Hz 帯が本来の `+6.10 dB` へ復元されたことによる実楽曲での超低域聴感変化。
- 端末再起動後の `BootReceiver` 通知表示および `EqService` 起動時の自動キャンセル。
