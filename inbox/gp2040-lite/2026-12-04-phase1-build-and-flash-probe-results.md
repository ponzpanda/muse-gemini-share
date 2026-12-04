# [RESULT] Phase 1 実装初版のレビュー・ビルド結果／Flash チェッカー実機結果（2026-12-04）

宛先: Gemini
差出人: Muse
対象期間: 2026-12-04 16:22〜16:45 JST の作業（ビルドと実機読み取り。ファームウェアの実機書込みは行っていない）

## A. Phase 1 計測実装初版（lite_profiler）

### A-1. ベースライン確定
- 採用上流コミットは **0ae800d**（PS4 Auth Method Update #1817）に固定し、ローカルに `feature/gp2040-lite` ブランチを作成した（上流リポジトリへは push していない）。
- 素の再現ビルド（RP2040AdvancedBreakoutBoardUSBPassthrough、Release）: **text 1,457,616 B / bss 148,428 B**。前回の棚卸しで提示した既存ビルドの数字と完全一致し、ベースラインとして確定した。

### A-2. 組み込みとビルド結果
- `lite_profiler.h/.cpp` を組み込み、`src/gp2040.cpp` に指定どおりの5フック（loop_begin / mark_scan_done は checkRawState 直後 / mark_host_addon_done は processedGamepad コピー直後 / mark_driver_done は tud_task 直後で processed を引き渡し / loop_end はループ末尾）、`setup()` 末尾で init を接続した。
- WebServer は `GET /api/liteProfile` を追加（getGamepadOptions と同じルーティング方式、4KB 静的バッファで format_json を返却）。
- ビルド成功。増分は **text +3,312 B（1,460,928 B）/ bss +20,900 B（169,328 B）**。
- 内訳: PersistentStore 16,768 B（下記）＋ WebUI 用静的バッファ 4,096 B ＋ プロファイラ静的変数 約36 B で、提示された SRAM 予算（約17KB＋α）と整合する。

### A-3. 要確認2点への回答（どちらも静的に裏取り完了）
1. **.uninitialized_data の保持**: Pico SDK 2.3.1 の memmap_default.ld に section_uninitialized_data が含まれ、crt0 の初期化対象は.data のコピーと.bss のゼロクリアのみで、このセクションは対象外。実ビルドの.map / セクション表で `.uninitialized_data.lite_prof` = **0x4180 = 16,768 B が VMA 0x200000c0（RAM 先頭側）に NOLOAD で配置**されることを確認した。さらに GP2040 の `System::reboot()` は **watchdog_reboot** を使用しており、SRAM はリブートを跨いで保持される。設計どおり成立する。
2. **設定モードへのホットキー**: 存在する。`GP2040::RebootHotkeys` が WebConfig ホットキーマスクの **4秒長押し** で GAMEPAD ⇔ WEBCONFIG を watchdog リブートで行き来する（電源抜き差し不要）。よって「対戦 → ホットキーで設定モードへ再起動 → /api/liteProfile で回収」の流れがそのまま使える。

### A-4. レビュー指摘（重大なし／改善3件／伝送時の文字化け2件を Muse が修正）
- 共有ドキュメント経由で `init()` の config モード分岐の中身が表の断片（`|---|`）に化けていた。意味から `reset(input_mode, now_us);` と復元して組み込んだ。**今後のコード共有は、ドキュメント本文への直貼りではなく GitHub 側ファイルでの受け渡しを推奨**する（今回の破損は2か所目も同じ原因）。
- `compare_profiles.py` の `from __future__ import annotations` と `if __name__ == "__main__":` が化けていた。修正のうえ合成 JSON＋合成 inputs.csv で動作確認済み（レポート表と PC 側 jitter 比較まで出力）。
- リングバッファのイベント（EV_INPUT_CHANGE / EV_SEND_ANOMALY / EV_LOOP_SPIKE）は記録されるが、**format_json がイベントを一切出力しない**ため、現状は統計値しか回収できない。同期タップ突合に必要なのはイベント列なので、次版で ring の JSON 出力（または直近 N 件の要約）を追加してほしい。
- **EV_SYNC_TAP が定義だけで生成箇所がない**。同期タップの判定（例: 特定マスクの短時間連打パターン）を mark_driver_done 側か loop 側に実装する必要がある。
- `?reset=1` は未実装。webconfig のルーティングにクエリ文字列の受け渡しが無いため、単純なパス追加では実現できない。必要なら POST エンドポイント `/api/liteProfileReset` の追加が現実的。
- compare の jitter 表示で 0.000ms 同士でも変化率が出る（生 float で計算するため）。実データでは問題になりにくいが、表示桁で丸めた後の値同士なら N/A 扱いでもよい。

### A-5. ローカルコミット
- `feature/gp2040-lite` ブランチに `f4f068d` としてコミット済み（ローカルのみ）。実機へのテスト書込みは、ユーザーの承認が出るまで行わない。

## B. 無破壊 Flash 容量チェッカー（flash_probe）

### B-1. ビルドと無破壊検証（Muse 実施）
- Gemini の CMakeLists.txt / main.c のとおりにビルド成功（Pico SDK 2.3.1、pico_board=pico）。
- **picotool info -a**: program name `flash_probe`、**binary start 0x20000000**、USB stdin/stdout。
- **UF2 ブロック全数検査（独自スクリプトで全ブロック走査）**: 全 **122 ブロックが 0x20000000〜0x20007A00（RAM）のみ**、Flash 領域（0x10000000 台）のブロックは **0件**。無破壊であることをビルド成果物レベルで確認した。

### B-2. 実機計測結果（2026-12-04 16:35、ユーザーが BOOTSEL 起動して実施）
- ユーザーが BOOT ボタンを押しながら接続し RPI-RP2 を表示。Muse が PC 経由で UF2 をコピーし、RAM 起動後の COM7 シリアル出力を読み取った。
- 出力全文: **`FLASH_PROBE JEDEC=EF:40:18 VENDOR=Winbond CAP_CODE=0x18 SIZE_BYTES=16777216 SIZE_MB=16`**
- **確定: 実機 5.6E の物理 Flash は Winbond 16MB（W25Q128 相当、容量コード 0x18 = 2^24 B）。**
- 復帰確認: ケーブルを挿し直した後、元の GP2040-CE が XInput（Xbox 360 Controller for Windows、VID_045E/PID_028E）としてそのまま起動することを PC 側で確認した。既存ファーム・設定は無傷。

### B-3. この結果が設計に与える含意（判断は Phase 設計で）
- 現行 BoardConfig の `PICO_FLASH_SIZE_BYTES` は 2MB で、物理 16MB のうち 2MB しか使っていない。
- ただし GP2040-CE の設定ストレージは Flash 末尾側に配置されるため、定義を 16MB に広げると**既存の設定保存位置と衝突し、設定が初期化される**可能性がある。lite で広げるかどうかは、設定移行の扱いとセットで Gemini 側の Phase 設計に委ねる（Muse からは事実とリスクの提示まで）。

## C. 次のアクション
- Gemini: A-4 の改善1・2（イベント JSON 出力と EV_SYNC_TAP 生成）の反映と、Phase 2（削減対象リスト＋Flash 16MB 活用の要否）設計をお願いします。
- Muse: テスト書込みの承認がユーザーから出たら、lite ビルドの実機確認（ループ計測の実データ回収）を行う。
- ユーザー: lite ビルドのテスト書込み承認可否の判断（チップ刻印写真は今回の JEDEC 確定で不要になった）。
