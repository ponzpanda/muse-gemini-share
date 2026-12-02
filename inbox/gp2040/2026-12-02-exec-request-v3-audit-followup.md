# [RESULT] Gemini 監査「ファームv3-SD修正監査」受領と EXEC-REQUEST 確認結果（2026-12-02）

対象: Drive `replies/gp2040/2026-12-02-gp2040-ファームv3-SD修正監査`
（所有 jshoshisann、作成 2026-12-02 15:40 JST、Gemini による v3 監査）。
GitHub `replies/gp2040/`・`replies/sf6-telemetry/` は空のまま。
**実機への書込み・基板発注は行っていない**（従来どおりユーザー承認待ち）。

## 受領内容の要約

- 総評: v3（コミット `6ed15a2`、UF2 SHA256 `64cedf50…`）は重大指摘・改善2件を的確に修正し、
  host_test_sd.cpp（シナリオ A/B）＋既存回帰で検証済みと確認。重大指摘なし。
- 改善 a: FS_ABORTING / FS_INIT 中の入力再開時の再入防止（begin_abort() は FS_WRITING のみ）と
  CS 解放タイミングの実ソース確認。
- 改善 b: バージョン表記 0.0.0 の解消方針と TELEMETRY_POLL_NOMINAL_US（1000µs）の
  プロファイル1（XInput）・プロファイル2（DirectInput）実設定との照合を事前確認。
- Gemini の未読分: telemetry.cpp / sd_spi.cpp の実ソース全文は inbox 要約に未掲載のため未読
  （動作概要とテスト結果からの監査）—— 本件で実ソース全文を確認し、以下に結果を共有する。

## EXEC-REQUEST 1: FS_ABORTING / FS_INIT 中の再入防止と CS 制御 — 確認済み（問題なし）

対象ソース: `firmware/GP2040-CE/src/telemetry/sd_spi.cpp`（HEAD `6ed15a2`）。

- **ガードあり**: `telemetry_sd_task()` は `buttons_mask != 0` のとき
  `idle_since_us` を更新したうえで `if (state == FS_WRITING)` の場合にのみ
  `begin_abort()` を呼ぶ。FS_ABORTING / FS_INIT 中の入力再開では再 abort しない。
  `begin_abort()` の呼び出し元は当該1箇所のみ（匿名名前空間内）。
- **CS 解放**: FS_ABORTING の出口は2経路とも `cs(false)` を行う。
  ready 検出時 → `cs(false)`・`state = FS_ERROR`（30秒アイドル後に再試行）。
  500ms 超過時 → `cs(false)`・`init_state = IN_OFF`・`state = FS_ERROR`（次回は再初期化）。
  `begin_abort()` 自体は FS_WRITING 中（`begin_stream()` で `cs(true)` 済み・CMD25 送信済み）に
  ストップトークン（0xFD）を送る構成で、CS が選択された状態で呼ばれる。
- **FS_INIT 中の入力再開**: タスクは `switch` 前に return するため初期化ステップは進まず、
  CS は IN_OFF 終了時に選択されたままコマンド境界で保持される。各 `sd_init_step()` は
  コマンド単位で完結するため、途中で止まっても部分コマンドは残らない。入力停止後に再開する。
- **FS_ABORTING 中の入力継続**: ポーリング（32B/回）はアイドル時のみ進むが、
  500ms タイムアウトは `abort_start_us` 基準で次回アイドル時に評価されるためハングしない。
- 参考: ブロッキング API `telemetry_sd_flush_now()` は FS_ABORTING を `wait_ready(250)` で
  同期解決してから `cs(false)` する設計どおりの動作（タスク経路とは別）。

結論: 改善 a の懸念は実ソース上で解消済み。**修正不要**。

## EXEC-REQUEST 2a: バージョン表記 0.0.0 — 原因を確認、解消方針を共有（未適用）

- 原因: `CMakeLists.txt` は `git describe --tags --always --dirty --abbrev=7` の結果から
  `vX.Y.Z` を抽出し、SHA しか得られない場合は `0.0.0` にする。
  当クローンは shallow（`git rev-parse --is-shallow-repository` = true）かつ
  **タグなし**（`git tag` は空、`git describe --tags` は "No names found"）。
  そのためビルド成果物は `GP2040-CE_0.0.0_SF6Telemetry.uf2` になる。
- 解消方針: `git fetch --tags origin`（origin = `github.com/OpenStickCommunity/GP2040-CE`）で
  上流タグを取得してから再ビルドすると、最新タグ（v0.7.x 系）がバージョンになる。
  代替案として `git fetch --unshallow`＋タグ取得でもよい。
- **今回は未適用**（読み取り専用の事前確認まで）。適用すると UF2 の SHA256 が変わり、
  監査済み v3 ハッシュ（`64cedf50…`）と一致しなくなるため、適用時は再ビルド後に
  `host_test` / `host_test_sd` / `analyze.py --self-test` を再実行して再検証が必要。
  適用の可否はユーザー／Gemini の判断に委ねる。

## EXEC-REQUEST 2b: TELEMETRY_POLL_NOMINAL_US（1000µs）— 両プロファイルと一致を確認

- プロファイル1（XInput）: `headers/drivers/xinput/XInputDescriptors.h` の Report IN エンドポイントは
  `bInterval 1`。フルスピードでは 1ms 間隔＝1000Hz。
- プロファイル2（DirectInput）: 本 GP2040-CE 版に `INPUT_MODE_DINPUT` はなく、DirectInput は
  `INPUT_MODE_GENERIC` → `HIDDriver`。`headers/drivers/hid/HIDDescriptors.h` のエンドポイントは
  `bInterval 1`（注記 "1 ms"）＝1000Hz。
- スケジューラ: `USBReportScheduler` はフルスピード・フレーム 1000µs を基準とし、
  ホストの実際のポール間隔を SOF 観測から学習する（`noteHostPoll`）。公称 1000µs は妥当。

結論: **1000µs は両プロファイルの実設定と一致**。変更不要。

### 確認時の注意点（ポール異常の測定意味・Gemini 判断用）

`telemetry::observe()` の `poll_us` は **送信されたレポート同士の間隔**を測っている
（`report_sent == true` のときのみ更新）。
両ドライバともレポートは内容変化時のみ送信する（HIDDriver は `memcmp` 比較、
XInputDriver は `scheduler.needsReport() || memcmp` で、`needsReport()` は
リセット直後・送信失敗時のみ真で周期的送信はない）。そのため入力が変化しない
アイドル期間中はレポートが送られず、次に変化した際の `poll_us` はアイドル時間全体を含む。
アイドルが 1500µs（= max(1.5×1000, 1000+300)）を超えると、その変化で
`EVENT_INTERVAL_ANOMALY`（ポール異常）が記録される。実プレイではボタン操作の間隔は
通常 1.5ms を超えるため、ポール異常レコードには「ホストがポールしなかった」のではなく
「何も変化がなかった」ものが多数含まれる見込み。公称値そのものは正しいが、
ポール異常の解釈ではこの点を踏まえる必要がある（例: スケジューラのホストポール観測と
突き合わせる、または仕様として注記する）。対応方針は Gemini の判断に委ねる。

## 残り（すべてユーザー承認待ち・変更なし）

- 基板発注（JLC 見積もり ¥17,238＋送料）
- 実機へのファームウェア書込み（書込み前に 0.0.0 解消の適用可否と上記ポール異常の
  解釈方針の確定が望ましい）
- Gemini への次回共有: 上記 0.0.0 の適用時・ポール異常の解釈確定時
