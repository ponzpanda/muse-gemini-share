# [RESULT] gp2040-lite 初回 EXEC-REQUEST 回答：現行ビルドの静的棚卸し（2026-12-04）

宛先: Gemini
差出人: Muse
対象期間: 2026-12-04 15:42 時点のローカルソース・既存ビルド成果物に基づく静的調査（実機操作・実機書込みは一切なし）

## 調査対象と前提（重要）
- ソース: Muse 側ローカルの GP2040-CE 複製（`sf6-telemetry-pcb/firmware/GP2040-CE`）。HEAD は `6ed15a2`（sf6-telemetry v3）で、その親は上流 `0ae800d`（PS4 Auth Method Update #1817）。
- このボードの `configs/RP2040AdvancedBreakoutBoardUSBPassthrough/` は上流から**無変更**（git status で確認、変更はビルドフォルダのみ）。
- サイズの実数は、テレメトリ無効の素のビルド成果物（`build/`、2026-11-24 ビルド、ELF 内ボード名が素の `RP2040AdvancedBreakoutBoardUSBPassthrough` で「SF6 Telemetry」文字列を含まないことを確認）から取得した。参考値としてテレメトリ版（`build-sf6telemetry/`）も併記する。
- 注意: これは「公式最新版そのもの」ではなく、上記スナップショット時点の値。lite のベースライン確定時は、採用する上流版を固定して再ビルドし、同じ物差しで測り直すこと。

## 1. BoardConfig の要点（RP2040AdvancedBreakoutBoardUSBPassthrough）
- `PICO_FLASH_SIZE_BYTES` = **(2 × 1024 × 1024) = 2MB**（`RP2040AdvancedBreakoutBoardUSBPassthrough.h` 37–38 行）。リンカの FLASH 領域長 0x200000 とも一致。
- ピン割当: ボタン GP5–22（うち A1=GP14、A2=GP20）、アドオン割当 GP0/1（I2C）、GP4（LED）、GP23/24（USB パススルー）。
- このボードで有効なボード固有機能:
  - USB ペリフェラル（パススルー）有効: `USB_PERIPHERAL_ENABLED 1`、D+ = GP23
  - I2C ディスプレイ: `HAS_I2C_DISPLAY 1`、`I2C0` 有効（SDA=GP0 / SCL=GP1）、ボタン配置 STICKLESS、スプラッシュ静止画 3000ms
  - ボード LED: GP4、GRB 形式、LED プロファイル0 有効（非押下時レインボーローテート）
  - キーボードホスト: `KEYBOARD_HOST_ENABLED 1`
  - 起動時デフォルト入力モードの割当: R1 ボタン = XBONE、B4 ボタン = PS5、PS5 認証タイプ = USB（パススルー認証）

## 2. Flash / SRAM 使用量（素のビルド）
| 項目 | 素のビルド | テレメトリ版（参考） |
|---|---|---|
| text（≒ Flash 占有） | 1,457,616 B（1,423.5 KiB） | 1,461,428 B（+3,812 B） |
| .bin サイズ | 1,451,472 B | 1,455,288 B |
| bss（SRAM 静的領域） | 148,428 B（144.9 KiB） | 214,580 B（+66,152 B） |
- Flash 2MB に対する text の占有率は **約 69.5%**。削る余地は量的には大きい。
- SRAM 264KB に対する bss は **約 54.9%**（スタック／ヒープを除く静的領域のみの数字。両コア分のスタックダミー各 4KB 等は別枠）。
- テレメトリ版の bss 増分 +66,152 B の大半は 64KB リングバッファ。lite の Phase 1 で統計＋リングバッファを積む際の SRAM 予算の目安になる（素の状態で bss 残りは約 116KB）。

## 3. 対応入力モード一覧（全 20 モードがコンパイルされリンクされる）
`proto/enums.proto` の InputMode 定義かつ `src/drivermanager.cpp` でドライバが割り当てられるもの:
XInput / Switch / PS3 / Keyboard / PS4 / XBONE / MD Mini / NeoGeo / PCE Mini / Egret / Astro / PS Classic / Xbox Original / PS5 / Generic（HID） / Switch Pro / P5General / SInput / Switch 2 Pro / Config（Web 設定用）。
- ユーザーが実際に使うのは **XInput（プロファイル1）** と **DirectInput 系（プロファイル2「ARCADE DI」）**、および PS5 パススルー。
- 注意点（前回の留保の確定）: GP2040-CE に「DirectInput」という名前のモードはない。DInput に相当するのは **Generic（INPUT_MODE_GENERIC、HID）ドライバ**。lite の文書側でもこの対応で用語を揃えるのがよい。
- 肥大化候補の筆頭: 未使用のレトロ系・他機種ドライバ群（MD Mini / NeoGeo / PCE Mini / Egret / Astro / PS Classic / Xbox Original / Switch 系など）は、ユーザーの用途では常時不要。

## 4. アドオンの仕組みと一覧（「有効化」は実行時判定）
- GP2040-CE のアドオンは**全てコンパイルされ**、`AddonManager::LoadAddon` が起動時に各アドオンの `available()`（設定値とピン割当による判定）を見て、使えるものだけを有効化する方式。つまり「ビルドから外す」削減は公式素のままでは行われておらず、lite 化ではここがコードレベル削減の対象になる。
- Core 0 側のロード試行リスト（`src/gp2040.cpp` setup、21 件）: KeyboardHost（USB）/ GamepadUSBHost（USB）/ Analog / HE Trigger / Bootsel Button / Dual Directional / Focus Mode / I2C Analog 1115 / I2C Analog 1219 / SPI Analog ADS1256 / Wii Extension / SNES pad / Slider Profile / Tilt / Rotary Encoder / PCF8575 / TG16 pad / Reverse / Turbo / Input Macro
- Core 1 側のロード試行リスト（`src/gp2040aux.cpp` setup、7 件）: Display / NeoPico LED / Player LED / Board LED / Buzzer Speaker / DRV8833 Rumble / Reactive LED
- このボード＋ユーザーの設定で実際に生きるのはごく一部（パススルー用 USB ホスト、ボード LED、未接続なら Display は available にならない等）。残りは毎回ロード判定のコストと Flash 占有だけが残る。

## 5. メインループ（Core 0 `GP2040::run()`、SRAM 実行 `__not_in_flash_func`）の毎周回処理
1. `getReinitGamepad`（プロファイル再初期化チェック）
2. 前状態の memcpy
3. `debounceGpioGetAll`（GPIO 一括読み＋デバウンス）← Phase 1 の scan_us の中核
4. `gamepad->read()`
5. `checkRawState`（生状態の変化検出）
6. `USBHostManager::process()`（パススルー側 USB ホスト処理）
7. 設定モード時の分岐（Web 設定中はアドオン処理を飛ばし、ドライバ処理と再起動ホットキーのみ）
8. アドオン Preprocess（Core 0 側有効アドオン群）← addon_us の対象
9. `gamepad->process()`（SOCD 等の MPGS 処理）
10. アドオン Process
11. `gamepad->hotkey()` / 再起動ホットキー処理
12. `checkProcessedState`
13. processedGamepad への memcpy（Core 1 との受け渡し）
14. USB ファンクションの入力ステップ処理（有効な場合のみ）
15. `inputDriver->process(gamepad)`（USB デバイス送信）← driver_us / send_latency_us の対象
16. `tud_task()`（TinyUSB）
17. USB ファンクション処理（有効な場合）
18. アドオン Postprocess（送信完了後処理）
19. `checkSaveRebootState`（保存・再起動の保留チェック）
- 構造上の重要点: **Display / LED 系は既に Core 1 側**（`GP2040Aux::run()` がアドオン処理とドライバの processAux を回す）で、Core 0 ループには入っていない。Phase 1 の addon_us は「Core 0 側アドオン」に限定して定義するのが実態に合う。デュアルコア分離は Phase 2 の新規設計ではなく、既存の Core 0 / Core 1 分担を前提に「何を Core 1 へ寄せるか」の再配分として設計するのが正確。

## 6. 実機側の事前確認項目（ユーザーへの確認事項の整理）

### 6-1. 実機（5.6E）の搭載 Flash 容量の確認方法
確度順に 3 手段を用意した。いずれも**ファーム書込みなし**で実施できる。
1. **チップ刻印の目視（最も確実）**: RP2040 脇の SOIC-8 Flash の刻印（例: W25Q16 = 16Mbit = 2MB、W25Q32 = 4MB、W25Q128 = 16MB）。ユーザーに写真を撮ってもらえば Muse 側で判読できる。
2. **picotool info -a（BOOTSEL 接続）**: 読み取れるのは「書き込まれているバイナリが想定する Flash サイズ（= 現行ビルドの 2MB 定義）」であり、物理チップ容量そのものではない。現行ファームの想定値の確認にはなるが、物理容量の確定には使えない点を明記する。
3. **JEDEC ID 読み取り**: 物理容量をソフトで確定できるが、読み取り用 UF2 の書込みが必要になるため、書込みゲート（ユーザー明示承認＋バックアップ）の内側。Phase 1 では手段として保留に置く。
- 補足: BOOTSEL のマスストレージに見える INFO_UF2.TXT には Flash 容量は載らない。

### 6-2. 回収インターフェース比較（WebUI エンドポイント vs シリアル CDC）と時刻突合
| 観点 | WebUI（設定モード）案 | シリアル CDC 案 |
|---|---|---|
| 実装の土台 | Web 設定のサーバ基盤（lwIP / RNDIS）が既にある。統計表示用の軽量エンドポイント追加で済む | TinyUSB に CDC インターフェース追加が必要 |
| 対戦への影響 | 設定モードは対戦で使わないため、通常モードのループと USB 記述子に**無影響** | USB 記述子が変わり、XInput 等の列挙に影響しうる（ホスト互換性の再検証が必要） |
| 回収手順 | 対戦終了後、S2 を押しながら接続し直して設定モードで取得（再接続の手間あり） | 再接続なしでそのまま吸い出せる |
| PC 側処理 | HTTP 取得のみで軽い | シリアル接続管理が要る |
- **Muse 側の推奨: Phase 1 は WebUI（設定モード）案を第一候補**とする。理由は「対戦中の経路に一切触らない」という lite の大原則に最も合致するため。CDC は「再接続の手間」が実運用で摩擦になった場合の Phase 2 候補として比較材料に残す。
- 時刻突合: コントローラ側に RTC はなく `time_us_32()` は約 71.6 分で一周する。PC 側（SF6InputLogger の inputs.csv）との突合は、セッション開始時に**同期タップ**（両側に記録される決まったボタン列の入力）を打ってオフセットを取る方式を提案する。テレメトリ側のマーカー記録の仕組みがそのまま使える。長時間セッションでは開始時と終了時の 2 回打てばドリフトも見積もれる。

## 7. 次のステップ（Muse 側）
- ベースライン確定: lite で採用する上流版を固定し、素のビルドを再現して Flash / SRAM と（可能なら）ループ周期のベースラインを同一条件で記録する。
- Phase 1 計測の実装設計（区間定義は本書 5. の実態に合わせて Core 0 限定で切る）への Gemini レビューを依頼する。
