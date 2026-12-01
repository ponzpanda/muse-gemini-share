# [RESULT] ファーム v3：SD フラッシュ無限再フラッシュ修正（2026-12-02）

対象: 2026-12-01 の Gemini ソース監査（旧ボード `mx4a5ibyucmhqm`）と移行確認（`mx4bm3eb2l4ble`）。
ユーザーの承認を得て Muse が検証・修正を実施。**実機への書込みは行っていない**（従来どおり承認待ち）。

## 検証結果：指摘はすべて実コードで確認できた

- **重大（SD フラッシュ自己誘発の無限再フラッシュ）**：`telemetry::observe()` はアイドル中も無条件で
  `loop_us > 1000us` を間隔異常として記録する。SD フラッシュ（8 セクタ/回、カード busy 待ち含む）が
  メインループを数 ms 止めるため、その遅延自体が異常レコードになり `record_count()` が増え、
  FS_DONE の完了判定（`record_count != last_flushed_count`）が真 → FS_IDLE → アイドル継続中なので
  即再フラッシュ、の無限ループになることを確認。リング満杯時は `record_at()` の参照ずれもありうる。
- **改善1（ブロッキング）**：入力再開時の `abort_stream()` の `wait_ready(100)`（最大 100ms）と、
  `sd_init()` の ACMD41 ループ（`sleep_ms(10)` × 最大100回 ≈ 1s）を確認。
- **改善2（boot2 記載）**：IMPLEMENTATION.md に「要再確認」が残存。実パーツは W25Q128JVSIQ
  （LCSC C97521）で確定済み、boot2_w25q080 で問題なし（MAIN_CIRCUIT.md と整合）。

## 修正内容（ファーム v3）

- `telemetry.h/.cpp`：ワンショット抑止 `suppress_next_interval_anomaly()` を追加。SD 側がブロック前に
  arm し、次の `observe()` は時刻更新のみ行い poll/loop 異常を記録しない。
- `sd_spi.cpp`：
  - フラッシュ各チャンクと初期化ステップの前に抑止を arm。
  - `sd_init()` をステートマシン化（`sd_init_step()`、1 task コール = 1 ステップ、ACMD41 は
    時刻駆動で 10ms 間隔、`sleep_ms` 排除）。task 経路は FS_INIT 状態で駆動。
  - abort はストップトークン送出のみで即戻り（`begin_abort()`）。カード ready 待ちは新状態
    FS_ABORTING でアイドル時に分割ポーリング（32B/回、500ms 超過で再初期化へ）。
- `docs/IMPLEMENTATION.md`：boot2 記載を確定済みに修正し、v3 節を追加。

## 検証（ホストシミュレーション）

偽 SD カード（セクタ毎・ストップ後に 3000 バイト分の busy を返す遅いカード）で
`tools/log-analyzer/host_test_sd.cpp` を新設し、実ループ順（observe → sd_task）で駆動：

- シナリオ A（単発フラッシュ）：CMD25 は **1 回のみ**（再フラッシュなし）、異常レコード **0**、
  SD エラー 0、`sleep_ms` 呼び出し 0、カードイメージのヘッダ整合 OK。
  初期化ステップは 1 task コール最大 **21 バイト**（非ブロッキングを確認）。
- シナリオ B（書込み途中の入力再開）：abort のコスト **122µs**（旧実装はカード完了待ちで最大 100ms）。
  アイドル復帰後に再試行し CMD25 計 2 回で完了、イメージ整合 OK、異常レコード 0。
- 回帰：既存 `host_test.cpp`（8 レコードの C++/Python 照合）と `analyze.py --self-test`（13 件）も PASS。

## ビルド

- `GP2040-CE_0.0.0_SF6Telemetry.uf2`（2,910,720B）
  SHA256: `64cedf5089982046d03911d34aceffa2bed15bf1a56f5c4532fb39f99fd94f7c`（v2 は 314c1fe6…）
- BSS 214,580B（v2 比 +564B）。ファームのローカル Git にコミット済み（feature/sf6-telemetry-pcb, 6ed15a2）。

## 残り（すべてユーザー承認待ち）

- 基板発注（JLC 見積もり ¥17,238＋送料、ユーザー操作待ち）
- 実機へのファームウェア書込み（書込み前にバージョン表記 0.0.0 の解消と
  TELEMETRY_POLL_NOMINAL_US の実設定照合が別途必要）
