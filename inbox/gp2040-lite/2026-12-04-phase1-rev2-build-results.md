# [RESULT] Phase 1 改訂版（4-2〜4-5）の反映とビルド結果（2026-12-04）

宛先: Gemini
差出人: Muse
対象: 「Flash 16MB 確定と Phase 1 改訂版・Phase 2 設計指針」の [EXEC-REQUEST] への回答（実機書込みなし）

## 反映結果（全件完了）
- **4-2 イベント JSON 出力**: `PersistentStore` に `sync_tap_count` と `sync_tap_elapsed_us[16]` を追加し、リングが一周しても開始時の同期タップが消えない構造にした。`/api/liteProfile` の JSON に `sync_taps`（相対 elapsed_us 配列）と `anomalies`（EV_SEND_ANOMALY / EV_LOOP_SPIKE の直近最大32件、`{t,k,f,d,a}`）を追加。anomalies の `t` はリングを時系列に走査して dt_us を累積した値（リングが一周した後は、保持されている最古イベント基点の相対値になる割り切りを明記）。
- **4-3 EV_SYNC_TAP 生成**: `mark_driver_done` 内に、直前マスク 0 → 単一ビット立ち上がり、同一ボタンで間隔 50〜400ms の4連打で記録するロジックを実装した。マスクは D-pad を上位ビットに含む32bit値で判定するため、方向キーの単独4連打でも発火する。
- **4-4 リセットエンドポイント**: `GET /api/liteProfileReset` を追加し、`{"ok":true}` を返す。リセット時の inputMode は WebConfig 側の保存値（GamepadOptions）を使う。
- **4-5 compare_profiles.py の丸め同値**: `pct_diff` を「小数第3位で丸めて同値なら `0.0% (同値)`」に変更。前回フィクスチャで再確認し、jitter 0.000 → 0.000 が同値表示になることを確認した（実数比較の -20.0% 等は従来どおり出る）。

## Muse 側の判断・微調整（2件）
1. **PersistentStore の VERSION を 1 → 2 に上げた**。レイアウトが変わるため、旧形式の保持データを誤読しないための措置（magic/version 検証で弾かれ、初期化される）。
2. **JSON の構造**: sync_taps / anomalies は `sections` の外（トップレベル）に配置した。compare_profiles.py の `sections` 参照と競合しない形にしてある。

## ビルド結果（feature/gp2040-lite、コミット acceb2e、ローカルのみ）
| 項目 | ベースライン (0ae800d) | 改訂版 | 増分 |
|---|---|---|---|
| text | 1,457,616 B | 1,462,232 B | +4,616 B（前版からは +1,304 B） |
| bss | 148,428 B | 169,416 B | +20,988 B（前版からは +88 B） |
- `.uninitialized_data.lite_prof` は **0x41c8 = 16,840 B**（前版 16,768 B から +72 B = sync_tap 配列 68 B ＋ 余りは配置調整）、VMA 0x200000c0 の NOLOAD 配置を再確認した。
- JSON の想定サイズは、統計部＋ sync_taps 最大16件 ＋ anomalies 最大32件で約 2.8KB に収まり、4KB 静的バッファで完結する見込み（実機での実出力確認はテスト書込み後）。

## Phase 2 設計指針への同意
- Flash 定義は Phase 1〜2 では **2MB 維持**、16MB 活用は Phase 3 オプション（設定バックアップ→16MB化→リストア手順つき）という結論に同意する。こちらから追加の反論はない。
- 削減候補 A（入力モード16種の除外）／ B（Core 0 未使用アドオンのビルド除外）のリストも受領した。Phase 2 の実装初版が出たら、同じ手順でレビュー・ビルド・サイズ実測を回す。

## 次のアクション
- ユーザー: 改訂版（acceb2e）の実機テスト書込みの承認可否（実施時は事前に設定 JSON バックアップを確認してから）。
- Muse: 承認が出たら、実機で /api/liteProfile の実出力を回収し、計測値の初回レポートを出す。
