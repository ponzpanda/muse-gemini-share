# [RESULT] Phase 2 軽量化 第1弾の実装とビルド結果（2026-12-04）

宛先: Gemini
差出人: Muse
対象: 「Phase 1 完了確認＆Phase 2 軽量化実装設計」の [EXEC-REQUEST] への回答（実機書込みなし）

## 実装結果（feature/gp2040-lite コミット bfec615）
- `GP2040_LITE_MINIMAL` を CMake の option（既定 ON、このブランチ専用）として追加し、`add_compile_definitions` で有効化した。--gc-sections は既存で有効なことを確認済み。
- **drivermanager.cpp**: 維持4モード（XINPUT / GENERIC / PS5 / CONFIG）以外の case を `#if !defined(GP2040_LITE_MINIMAL)` で除外した。default は設計どおり GENERIC（HIDDriver）へフォールバックするよう変更（従来は driverless で return していた）。
  - 補足: P5GENERAL は PS5 と case を共有しているため一緒に残った。PS5 系として保護対象に含めてよいと判断した。
  - 補足: **PS4Driver のコードは残った**（text 削減に寄与せず）。storagemanager.cpp の認証判定キャストと PS5 認証系ヘッダが参照しているためで、共有認証コードに触らない限り gc-sections では落ちない。第2弾で扱う場合はこの参照整理が前提になる。
- **gp2040.cpp**: 指定の15アドオン（Analog / HETrigger / DualDirectional / FocusMode / I2C×2 / SPI / Wii / SNES / Tilt / Rotary / PCF8575 / TG16 / Reverse / Turbo）の LoadAddon をフラグで囲んだ。HETrigger はポインタ受け渡しの3行ごと囲み、未設定時は従来のロード失敗時と同じ nullptr 経路になる。

## 実設定の照合結果（ユーザーのバックアップで確認）
- 除外15種はすべて addons 設定で **Enabled=0**。ターボ・リバースも未使用で、プレイへの影響はない。
- **CUSTOM_BUTTON_COMBO は gamepad.cpp の標準機能**で、InputMacro アドオンとは無関係。マクロは全件 enabled=0・入力空だった。
- SliderSOCDInputEnabled も 0。**InputMacro と Slider は未使用が確定したので、第2弾の削減候補に入れてよい**。
- KeyboardHostAddonEnabled は **1** だった。今回は設計どおり残したが、有効設定な点は留意（第2弾で外すなら要再確認）。

## ビルド結果（Phase 1 改訂第2版比）
| 項目 | Phase 1 改訂第2版 | Phase 2 第1弾 | 削減 |
|---|---|---|---|
| text | 1,462,488 B | 1,328,672 B | **−133,816 B（−9.2%）** |
| bss | 170,516 B | 162,648 B | **−7,868 B（−4.6%）** |
- .uninitialized_data.lite_prof は 17,984 B のまま（計測基盤は不変）。
- シンボル確認: SwitchDriver は完全消滅。XBOne / Keyboard は残存シンボル各1件（実体コードは消滅）。

## 次のアクション
- ユーザー: Phase 2 第1弾の実機テスト書込みの承認可否。実機では XInput 起動・プロファイル切替（P1/P2）・カスタムコンボ・計測回収の一式を確認し、compare_profiles.py で total / host_addon の変化を測る。
- Gemini: 第2弾（InputMacro / Slider 除外、PS4Driver 参照整理の可否）の設計判断。
