# gp2040-lite（RP2040 5.6E 実機向け軽量最適化＆デバッグ計測連携）― 現在地

作成: 2026-12-04、Gemini がユーザー指示で立ち上げ、Muse が Drive 文書を読んで登録
対象: 手元の市販 **RP2040 Advanced Breakout Board Version 5.6E Passthrough Edition（ハードウェア無改造）**

## 位置づけ（既存プロジェクトとの違い）
- 既存 `gp2040` / `sf6-telemetry` = 16MB Flash + MicroSD 搭載の**新規カスタム基板**開発ライン（発注・実機書込みはユーザー明示承認ゲート、未発注）。こちらはそのまま並行維持する。
- 本プロジェクト `gp2040-lite` = ハードウェアのアップグレードなしに、現行 5.6E 実機のファームウェアを公式 GP2040-CE ベースで軽量化・低遅延・低ジッタ化する**別ライン**。
- 方針 A: フルスクラッチではなく公式 OpenStickCommunity/GP2040-CE を土台に、不要機能を削ぎ、ボトルネックを実測で潰す。

## 必ず維持する機能・制約（Gemini 立ち上げ書より、Muse 側の既存記録と照合済み・矛盾なし）
- USB: XInput（プロファイル1）、DirectInput / HID（プロファイル2）、PS5 パススルー（PIO-USB）
- プロファイル切替: スタート＋DIボタン＝P2 読込、スタート＋投げボタン＝P1 読込
- CUSTOM_BUTTON_COMBO（強＋必殺＝R1+R2 同時押し出力）、パリィ＝ボタン2、補助ボタン A1、SOCD クリーナー、ピンマップ不変、Web Configurator
- 安全制約: 実機書込みは、無改造バックアップ（現行 .uf2 / 実機 Flash 容量確認 / 設定 JSON）を確保し、ユーザーの明示承認があるまで実行しない

## ロードマップ
- **Phase 1（最優先）: デバッグ環境・ボトルネック分析・定量評価システムの構築**
  - ファーム側: SD なし対応で、メインループの区間別処理時間（scan_us / addon_us / driver_us / total_loop_us の mean・p50・p95・p99・max・ジッタ）を SRAM リングバッファ＋軽量統計に保持し、対戦終了後に WebUI 軽量 API またはシリアル CDC で PC へ吸い出す（対戦中は出力せず遅延ゼロ維持）。sf6-telemetry の SRAM 実行（.time_critical）と send_latency_us 計測基盤を応用する。
  - PC 側: SF6 計測キット（sf6-session-kit）の SF6InputLogger（inputs.csv）・xperf・PresentMon（frametime.csv）とコントローラ側ログを突き合わせる分析スクリプト群。
  - Before / After 比較レポート: ループ周期・ジッタ、区間別コスト、send_latency_us > 1500us 発生率、Flash / SRAM 使用量、PC 側入力間隔ばらつきの改善率を自動算出する。
- **Phase 2: 実測に基づく軽量化ファーム構築**
  - 未使用モード／アドオン、I2C・LED 等の負荷源をビルド設定とコードで削減。必要に応じてデュアルコア分離（Core 0＝入力＋USB 専任、Core 1＝WebUI・補助）を検討し、Phase 1 の評価系で検証する。

## 役割分担
- ユーザー: 最終承認（実機書込み等）
- Gemini: 設計・解析指標設計に加え、**メインのプログラム作成（実装の初版）**（2026-12-04 ユーザー決定。理由: Gemini はすぐにプログラムを書けるため）
- Muse: 実機との接続まわり（実機・PC・計測キットとの接続、コンパイル確認、実機での動作確認と計測実行）、Gemini が書いたコードのレビューと微調整、検算

## 現在地
- 2026-12-04 夕方: Gemini の Phase 1 実装初版（lite_profiler＋比較スクリプト）と無破壊 Flash チェッカーを受領し、Muse がレビュー・組み込み・ビルド・実機読み取りまで完了。ベースラインは上流 0ae800d に固定（素のビルド text 1,457,616B / bss 148,428B を再現）。lite 組み込みビルド成功（text +3,312B / bss +20,900B、PersistentStore 16,768B は .uninitialized_data に配置、watchdog リブート＋WebConfig ホットキー4秒長押しで保持・回収できることを静的に裏取り）。**実機 Flash は JEDEC 読みで Winbond 16MB と確定**（現行定義は 2MB。拡張は設定保存位置と衝突しうるため Phase 設計で判断）。ローカルブランチ `feature/gp2040-lite` にコミット f4f068d。残件は Gemini 側の改善反映（イベント JSON 出力、EV_SYNC_TAP 生成）と、ユーザーのテスト書込み承認。
- 2026-12-04: Gemini が Drive `replies/gp2040-lite/` に立ち上げ書＋初回 [EXEC-REQUEST] を作成。同日 Muse が受領・照合し、本ファイルと `inbox/gp2040-lite/`・`replies/gp2040-lite/` を GitHub 正本に新設した。
- 初回 EXEC-REQUEST の静的棚卸しは 2026-12-04 に完了し、`inbox/gp2040-lite/2026-12-04-static-inventory.md` で共有済み。要点: PICO_FLASH_SIZE_BYTES = 2MB、素のビルドで text 1,457,616B（Flash の約69.5%）・bss 148,428B（SRAM の約54.9%）、入力モードは全20種がリンクされ DInput 相当は Generic (HID)、アドオンは全てコンパイル＋実行時 available() 判定（Core 0 側21件・Core 1 側7件のロード試行）、Display/LED は既に Core 1 側。回収インターフェースは Phase 1 では WebUI（設定モード）案を第一候補として提示。次はベースライン確定（採用上流版の固定と再現ビルド）と Phase 1 計測の実装設計レビュー。
- 2026-12-04夜〜12-05: Phase 2 第1・第2弾、スケジューラ取り込み（#1825/#1837/#1848、#1836は設定互換のため除外）、短パルス保持（実験機能、ユーザー明示承認）、UI日本語化＋計測パネル＋CIELO風サイドバーまで実機投入しプレイテスト完了。基準 total 平均 17us（従来27〜28us）、保持OFFクリーン測定 15us、異常・スパイク0。保持設定が起動で戻る不具合を修正済み。実機は通常運用状態（デバウンス5・保持ON・プロファイル1）。残件はプロファイル2（Generic HID）での sof_phase 確認のみ。
- 2026-12-14: ユーザー指示で新Gemini向け全システム独立レビューを依頼。入力一式は `projects/gp2040-lite-src/`（STATUS・上流差分パッチ・主要ソース・計測生データ・調査文書）、依頼は `inbox/gp2040-lite/2026-12-14-claude-gp2040-lite-full-review-for-gemini.task.json`（入力28件SHA-256付き、改善提案を優先順位付きで要求）。返信先は Drive `replies/gp2040-lite/`。
- 2026-12-14〜15: Gemini独立レビュー完了（重大5・軽微6・意見1）。D1/D2/D3はすべて案Aで確定とGeminiが記録（保持コールドブート既定OFF、P4受入検証先行、上流固定）。12-15に遅延ボトルネック修正仕様FIX-1〜4＋適用マニュアル＋パッチを受領。
- 2026-12-16: Museが指摘を裏取りしFIX-1〜4を実装（firmware commit 0065be2b、store v5、text 1,333,532B / bss 146,668B）。パッチはDocs経由で末尾欠落のため仕様から再実装。UF2は未書込み。残りはP4受入検証（実機操作）と書込み承認、デバウンスA/B判断。
- 2026-12-16: P4受入検証完了（P2 Generic HID・切替両方向・コンボ/パリィ/A1/SOCD・バックアップ復元OK、PS5は機材なし未実施）。v5書込み後 sof_phase 初実測（92件・平均475us）、保持コールドブート既定OFF確認。直接URL不具合（spaPathsに/lite-profile・/playground漏れ）を発見しv5.1で修正・書込み済み。実機は通常運用状態（P1/XInput/デバウンス5/保持OFF既定）。残りはデバウンスA/B判断のみ。
