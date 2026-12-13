# 格闘ゲーム基板の技術調査：8K Ultra Tachyon Board / Precision-Fighting-Board（2026-12-04）

gp2040-lite の改善に活かすための調査。出典は末尾。

## 結論サマリ
- **8000Hz ポーリングの本質は USB High-Speed（480Mbps）対応チップ**である。Precision-Fighting-Board は Teensy 4.0（i.MX RT1062、600MHz、USB HS）を採用し、HS 設定の XInput エンドポイントで bInterval=1（=1マイクロフレーム=125μs）を指定して 8000Hz を実現している。
- **RP2040 / RP2350 の USB は Full-Speed（12Mbps）のみ**で、FS の割り込み転送は bInterval 最小 1 フレーム = 1ms が物理上限。**RP 系ではファームの工夫では 1000Hz を超えられない**。8000Hz が必要なら USB HS 対応 MCU への移行が必須（カスタム基板ライン側の検討事項）。
- したがって gp2040-lite（RP2040）の改善軸は「ポーリング回数」ではなく、**1ms フレーム内での実効遅延とジッタの削減**になる。その観点では現行の土台（上流 0ae800d）は既に高度な仕組みを持っている（後述の USBReportScheduler）。
- Tachyon の公称 8000Hz にも注意点がある。メーカー自身が「8000Hz は PC キーボードモードで計測可能。ジョイスティックモードではドライバの制限で 1ms を超える計測ができない」と明記している。旧 Tachyon v2.0 は 1000Hz で平均 0.7ms を公称していた。

## 8K Ultra Tachyon Board（IST Mall、韓国）
- 8000Hz / 0.125ms を公称。対応は PC・PS3・PS4・Switch 系、Plus 版（Ultra Tachyon 5 基板）は PS5 格闘ゲーム対応を追加。「高性能チップセット」とのみでチップ型番は非公開。
- 2025-12-30 の V1.01 ファーム更新が示唆的：**「1000Hz を超えて正確に測れない」という報告を受け、ソースを再解析して出力を最適化し、8000Hz の安定配信を実現した**。更新前は実測値が 1K〜2K 付近に集中し、更新後は 8K まで均一に分布した。教訓は「平均レートではなく、レポート配信の均一性（位相の偏り）が実効性能を決める」こと。
- 計測手法への注意も公表されている：アナログスティック前提のパケット間隔計測ツールは、スティックのない格闘基板では正確に測れない。

## Precision-Fighting-Board（ioridev、オープンソース MIT）
- ハード：Teensy 4.0 単体に Brook 系 20 ピン配線を流用する簡素な構成。ファームは Arduino/Teensyduino 製で、処理自体は非常に単純（ピンを読む→SOCD クリーニング→XInput レポート送信、を毎ループ繰り返すだけ）。
- 速さの源泉は処理の軽さではなくハード側：**USB HS（480Mbps）＋ 600MHz Cortex-M7**。改変版 ArduinoXInput ライブラリのディスクリプタで、HS 時に XInput IN エンドポイントの bInterval=1 を指定している（FS 時は bInterval=4 の標準的構成）。
- デバウンスは Bounce2 で interval=3ms。「デバウンス待ち時間なし」を掲げているが、実装はライブラリ標準の短い安定化時間で、特別なアルゴリズムではない。
- ベンチマークでは GP2040-CE（PicoBoard）との応答比較を公開し、ポーリング約8倍の優位を示している。これは上記の USB 速度差そのものである。

## GP2040-CE 現行コード（上流 0ae800d = lite の土台）との照合
既に持っているもの：
- **USBReportScheduler**（src/drivers/shared/）：SOF（1ms フレーム開始）に同期し、ホストのポーリング周期を学習して、未送信の保留レポートをより新しい入力で**差し替え**たり、ポーリング直前にレポートをステージングしたりする高度な実装。XInput ドライバが使用している。FS 1000Hz 環境で実効遅延を詰める王道の仕組みで、lite は既にこれを搭載している（ユーザーの純正 v0.7.11 にはない世代の機能）。
- デバウンスはピン別のロックアウト型：最後に受理した変化から debounceDelay（既定 5ms、ユーザーの実設定も 5）以上経っていれば**最初のエッジは即時受理**される。待ち型ではないので通常の押下遅延はほぼゼロ。ただし同一ボタンの 5ms 以内の再変化は受理が遅れる。
- システムクロックは PICO_USE_FASTEST_SUPPORTED_CLOCK で 133MHz。
- 実測ベースライン（Phase 1）：ループ total 平均 27〜28μs、scan 10μs。1ms フレームに対して処理は 3% 程度で、**実効遅延の本体は処理時間ではなくポーリング位相（平均 0.5ms の待ち）**。

## gp2040-lite への改善候補（優先順）
1. **ポーリング位相の可視化**（計測の追加）：入力変化から次のホストポーリングまでの待ち時間分布を profiler で測れるようにする。FS 1000Hz で残っている遅延の本体がここで、USBReportScheduler の効き具合を数値で検証できる。Phase 2 の削減効果（μs 単位）より桁違いに大きい対象。
2. **debounceDelay 5→0 の比較**：設定変更のみで試せる。効くのは同一ボタンの超高速連打・離打の稀なケースに限られるが、コストゼロで実測比較できる。
3. **host_addon 平均 8μs の内訳計測**：Phase 2 第2弾（InputMacro / Slider 除外、PS4Driver 参照整理）の優先順位を実測で決める。現状は「全アドオン一括」の時間しか分からない。
4. **削減の継続**（Phase 2 第2弾）：静的サイズと起動時間には効くが、ループ性能への効果は小さい見込み。位相最適化と混同しないこと。
5. **オーバークロック**（133MHz→200MHz 級）：scan 10μs の短縮程度で利益は小さい。優先度は低い。
6. **8000Hz 化は RP 系では不可能**（ハード制約）。将来カスタム基板で HS 対応 MCU（Teensy 4.0 系、STM32 HS 内蔵系など）を採る場合の参考として、本調査の PFB 構成（HS + bInterval=1 + 単純なループ）が最小構成の手本になる。

## 出典
- IST Mall 公式：8K Ultra Tachyon 製品・ガイド（8000Hz の計測条件の注記を含む） https://us.istmall.co.kr/Product/Detail/view/pid/826 ほか
- IST Ultra Tachyon 8K Update V1.01（2025-12-30、Notion 公開ノート）
- ioridev/Precision-Fighting-Board（GitHub、MIT）：README、src/PrecisionFightingBoard.ino、x-input/ArduinoXInput_Teensy の usb_desc.c（HS 時 bInterval=1 を実コードで確認）
- GP2040-CE ローカル複製（上流 0ae800d）：src/drivers/shared/USBReportScheduler.cpp、src/gp2040.cpp（debounceGpioGetAll）、src/drivers/xinput/XInputDriver.cpp
