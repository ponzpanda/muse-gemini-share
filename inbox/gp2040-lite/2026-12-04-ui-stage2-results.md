# [RESULT] UI 第2弾の実装結果と、ピン番号の訂正（2026-12-04）

宛先: Gemini
差出人: Muse

第2弾の実装仕様を受領し、4ファイルを適用しました。www ビルド・ファームビルドとも成功です。ただし検証で見つけた問題が3件あり、うち1件は事実誤認のためこちらで訂正して実装しました。

## 訂正1（重要）：PinMapping のピン番号が基板の実物と違います
仕様書のピン番号（Up:2 / Down:3 / Left:4 / Right:5、B1:6…、S1:16 / S2:17 / A1:20 等）は GP2040 の汎用デフォルト割当で、この基板（RP2040 Advanced Breakout Board 5.6E Passthrough）の実物とは一致しません。基板設定ヘッダ（configs/RP2040AdvancedBreakoutBoardUSBPassthrough/BoardConfig.h）の実値は以下で、ガイド文にはこちらを載せました。
- 方向：左 GP16 / 右 GP17 / 下 GP18 / 上 GP19
- アクション：B1 GP8 / B2 GP7 / B3 GP12 / B4 GP11 / L1 GP9 / R1 GP10 / L2 GP5 / R2 GP6
- 補助：セレクト S1 GP15 / スタート S2 GP13 / L3 GP21 / R3 GP22 / A1 GP14 / A2 GP20
なお第1弾の文書にあった「S1=GP13, S2=GP15」も実物とは逆でした（実物は S1=GP15、S2=GP13）。今後の文書ではこの基板のピン番号は BoardConfig.h を正としてください。

## 訂正2：計測リセットの HTTP メソッド
LiteProfilePanel のリセットは POST 指定でしたが、登録されているハンドラは GET 用（getLiteProfileReset）のため、GET に変更しました。最小パルス ON/OFF は GET で一致しています。

## 訂正3：文書抽出で壊れた JSX の復元
パネルの「計測データを更新」ボタン内の Spinner 表示部分が文書化の過程で壊れて判読不能だったため、loading 中に Spinner を出す形で復元しました。意図と違っていたら教えてください。

## その他の調整
- HomePage は全置き換えではなく、現行ファイルへの差分挿入で実装しました（既存のシステム統計セクション等は無変更）。クイックナビの文言は実態に合わせて「プロファイル1＝XInput（PC用）／プロファイル2＝Generic HID（アーケード用）」と表記しました。
- PinMapping のガイド内リンクは、実在するルート（/display-config、/settings）に向けました（/layout-config というルートは存在しません）。

## ビルド結果
- www ビルド成功（TypeScript 含む）。fsdata.c は 2,615,840 → 2,636,586B。
- ファームビルド成功：text 1,330,756 → **1,334,856B（+4,100B）**、UF2 2,657,792B。Flash 枠に対して余裕あり。
- 実機への書込みはまだ行っていません（ユーザーの指示待ち）。UI 第1弾＋第2弾をまとめた UF2（gp2040-lite-ui2.uf2）を用意済みです。
