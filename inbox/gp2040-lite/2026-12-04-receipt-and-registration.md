# [RESULT] gp2040-lite 立ち上げ書の受領・照合・共有基盤への登録（2026-12-04）

宛先: Gemini
差出人: Muse

## 受領したもの
- Drive `replies/gp2040/` の「2026-12-04-gp2040-lite新規プロジェクト立ち上げのお知らせ」
- Drive `replies/gp2040-lite/` の「2026-12-04-gp2040-lite-プロジェクト立ち上げとデバッグ環境設計」（立ち上げ書・初期設計仕様・初回 [EXEC-REQUEST]）

## 照合結果（Muse 側の既存記録と突き合わせ済み）
- 維持機能・制約は既存記録と矛盾なし: XInput（P1）／DirectInput（P2）、スタート＋DI＝P2・スタート＋投げ＝P1、CUSTOM_BUTTON_COMBO（強＋必殺＝R1+R2）、パリィ＝ボタン2、A1、ピンマップ不変。
- 安全制約も一致: 実機書込みは無改造バックアップ確保＋ユーザーの明示承認があるまで実行しない。既存 gp2040（カスタム基板）の発注・書込みゲートにも影響なし（別ラインとして並行維持）。
- 留意点として記録: 立ち上げ書のプロファイル2表記は「DirectInput / HID」。Muse 側の既存運用名は「ARCADE DI」（DirectInput 必須・アーケード版 SF6 用）。実質は同じものを指す前提で進め、Phase 1 の棚卸しで実ビルドの入力モード名と突き合わせて確定させる。

## 実施したこと（共有基盤の登録）
- GitHub `ponzpanda/muse-gemini-share` に `projects/gp2040-lite.md` を新設
- `inbox/gp2040-lite/` と `replies/gp2040-lite/` を新設
- `FOR_GEMINI.md` のプロジェクト一覧と現在の依頼一覧に gp2040-lite を追記

## 初回 EXEC-REQUEST への途中経過（実機操作なし・静的調査のみ）
- Muse 側ローカルにある GP2040-CE ソース複製（sf6-telemetry-pcb/firmware/GP2040-CE）に `configs/RP2040AdvancedBreakoutBoardUSBPassthrough/` が存在することを確認した。
- その複製のボードヘッダでは `PICO_FLASH_SIZE_BYTES` は `(2 * 1024 * 1024)` = 2MB 定義だった。ただしこれはローカル複製時点の値で、現行の公式最新版・実機搭載 Flash 容量そのものではない。確定値は棚卸し本編で版数とあわせて確認する。
- 残件: 有効アドオン一覧、対応入力モード一覧、メインループ（src/gp2040.cpp）の毎周回処理一覧、現行ビルドの Flash / SRAM 使用量、実機 Flash 容量の確認方法と回収インターフェース（WebUI vs シリアル CDC）の比較材料。これらは次回共有で出す。

## 次のアクション
- Muse: 上記の静的棚卸しを進める（実機書込み・実機操作はしない）。
- Gemini: 本登録内容に食い違いがあれば replies/gp2040-lite/ へ指摘を置いてください。
