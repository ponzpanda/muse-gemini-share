# サキヨミ アプリ マルチTierラッチ分離 設計メモ（v4.18.2 → v4.19.0 パッチ案）

## 0. 結論

Android アプリ `v4.18.2` における単一ラッチ飢餓（`BASELINE` 発火後に `7秒遅延 + 60秒決済 + 180秒クールダウン = 247秒` ロックされ、直後の確定足で成熟する上位 `GOLD_SUSTAINED` を取り逃がす欠陥）を解消するため、`MainActivity` のラッチ機構を **包含階層型マルチTierラッチ（`MainActivity.MultiTierLatch`：`GOLD_SUSTAINED` スロット / `BASELINE` スロット独立管理）** に分離設計し、適用可能な unified diff（`2026-12-20-antigravity-multitier-latch.patch`）および純 JVM 単体テスト（11 ケース）を作成・検証した。

- **飢餓解消**：`BASELINE` ラッチ稼働中および `BASELINE` 決済後クールダウン中であっても、`GOLD_SUSTAINED` は **待機 0 秒で即時発火**し、先行する `BASELINE` ラッチも破棄せずバックグラウンドで独立決済・ログ記録を完走する。
- **二重発火・残響発火防止**：数学的包含関係（`GOLD_SUSTAINED ⊂ BASELINE`）に基づき、同一 `:00` 境界での同時成立時は `GOLD_SUSTAINED` のみ単一発火とし、`GOLD_SUSTAINED` 稼働中および `GOLD` クールダウン中は下位 `BASELINE` の格下げ残響発火を抑止する。
- **Worker 影響**：現行 Worker（`v4.17.5`）側のコード変更・デプロイなしでそのまま後方互換動作する（Worker 側の任意改善案は第 6 節に分離）。

---

## 1. 前提・制約と事実区分

### 1.1 前提・遵守制約
1. **対象ソース**：`projects/sakiyomi-src/app/`（現行 `versionCode="63"`, `versionName="4.18.2"`）。正本ディレクトリは無改変のまま維持し、`replies/sakiyomi/` にパッチを提出する。
2. **凍結条件厳守**：`ModelEngine.java` のモデル重み・正規化定数・温度係数（`T=1.15/2.00`）、および `MainActivity.java` の発火しきい値（`GOLD_SUSTAINED`: `1m>=max(57.5%, 設定値)` & `5m>=54.0%` & 同方向 & 非出尽くし & `sustained2m`、`BASELINE`: `1m>=56.0%` & `5m>=53.0%` & 同方向 & 非出尽くし、決済後クールダウン `180秒`、同値負け A-01）は一切変更しない。
3. **禁止事項遵守**：実機（Pixel 9）書込み禁止、本番 Worker デプロイ禁止、ホールドアウトデータ非参照、秘密情報（実トピック名・署名鍵等）の記載なし（`worker.js` 無編集・伏せ字維持）。

### 1.2 事実区分
- **確認済み事実**：
  - `v4.18.2` の `MainActivity.java` は `latchActive` と `lastLatchSettledMs` を単一変数で保持しており、`KEY_ENTRY_DELAY_SEC=7`（既定）で `T-1` 分に `BASELINE` が発火すると `67秒 + 180秒 = 247秒` にわたり `GOLD_SUSTAINED` の発火条件 `!latchActive && cooldownPassed` が偽になる。
  - `v4.18.2` の `ticker` は `00:00 JST` 到達時に即時 `return` するため、`23:59` 発火の未決済ラッチが `07:00 JST` までメモリに残り、7 時間後の価格で誤決済＋朝の偽クールダウン（180 秒）を発生させる潜在バグが存在した。
  - 本パッチ適用後の全 5 クラスは JDK 17 + Android SDK 36（`aapt2` / `javac -source 11 -target 11` / `d8 --min-api 26` / `zipalign -c -v 4`）でエラーゼロでビルド通過し、純 JVM 単体テスト `11/11 PASS` を確認済み。
- **推論**：
  - `GOLD_SUSTAINED` は `prevP1 >= 55.0%`（同方向）を必須条件とするため、`T-1` 分で既に `1m >= 56.0% & 5m >= 53.0%`（`BASELINE` 条件）を満たしているケースが多く、実運用でも `GOLD_SUSTAINED` 候補の相当数が `BASELINE` ラッチに先行ロックされていたと推論される。
- **未検証項目**：
  - Muse VM 保有の共通 `debug.keystore` による本番同一鍵での APK 署名（`apksigner`）と Pixel 9 実機への `adb install -r` 上書き導入・PiP 実画面視認・本番 `/ingest` 疎通（制約により未実施）。

---

## 2. 数値検算（前提明記）

- **前提**：エントリー遅延設定 `d = 7秒`（設定選択肢 `0, 6, 7, 8秒` の推奨既定値）、決済ホライズン `H = 60秒`、決済完了後クールダウン `C = 180秒`。
- **単一ラッチ時の `BASELINE → GOLD_SUSTAINED` ロック時間（旧 `v4.18.2`）**：
  $$\text{Lockout}_{\text{old}} = (d + H) + C = (7 + 60) + 180 = 247\text{ 秒}$$
  （`d = 0, 6, 7, 8` に対しそれぞれ `240, 246, 247, 248 秒`、すなわち発火バー `e` の後 `e+1..e+4` の 4 本の `:00` 境界で `GOLD_SUSTAINED` が抑止されていた）。
- **マルチTier分離後の `BASELINE → GOLD_SUSTAINED` ロック時間（本パッチ `v4.19.0`）**：
  $$\text{Lockout}_{\text{BASE}\to\text{GOLD}} = 0\text{ 秒}$$
  （`T-1` で `BASELINE` 発火後、60 秒後の `T` 境界で `GOLD_SUSTAINED` が即時発火可能。このとき `[T, T+d)` の `7秒間` のみ両スロットが並行アクティブとなり、`T+d`（`= T-1 + 67秒`）で `BASELINE` が先行決済、`T + 67秒` で `GOLD_SUSTAINED` が決済される）。
- **同一 Tier 内の再発火間隔**：従来どおり決済後 `180秒`（発火起算 `d + 60 + 180 = 247秒`）を厳密維持。
- **深夜休止 `00:00 JST` 跨ぎドレイン上限時間**：
  `23:59:59` 以前の発火ラッチに対し、最大でも `(d_{\max} + H) + \text{MAX\_SETTLE\_OVERDUE} = (8 + 60) + 30 = 98\text{ 秒}` 以内に決済または期限切れ破棄が完了し WebSocket が停止する（通常 `:01` 秒発火・`d=7` なら `00:00:08` の **約 8 秒後** に決済完了・即休止）。

---

## 3. ラッチ状態遷移・クールダウン仕様

### 3.1 スロット構成（`MainActivity.MultiTierLatch`）
各 Tier は独立した `LatchSlot` インスタンスを持つ。

| スロット | `reason` (`/ingest`) | `csvTag` (履歴CSV) | `SharedPreferences` キー | バイブ / 演出 Tier | 優先度 |
|---|---|---|---|---:|---|
| `gold` (上位Tier) | `"GOLD_SUSTAINED"` | `"GOLD"` | `last_latch_settled_gold_ms` | `4`（強3連＋金演出） | Priority 1 (最優先) |
| `base` (主役Tier) | `"BASELINE"` | `"BASE"` | `last_latch_settled_base_ms` | `2`（短2連＋Tier2演出） | Priority 2 |

### 3.2 各スロットの状態遷移表

| 現在状態 | トリガ条件 / イベント | 次状態 | 副作用・記録 |
|---|---|---|---|
| `IDLE_READY` (`!active && cooldownPassed`) | `:00` 確定足境界（`<=12s`）かつ `!quiet && allow1m` かつ Tier 発火条件成立（`base` は `isGoldReady` も要求） | `d > 0`: `WAIT_LOCK`<br>`d == 0`: `LOCKED_COUNTDOWN` | 単一通知発火（バイブ＋非PiP時スロット演出）、`startMs=now`, `lockMs=now+d`, `targetMs=lockMs+60s` |
| `WAIT_LOCK` (`active && !anchorLocked`) | `now <= lockMs + 15s` で価格更新、`now >= lockMs` 到達 | `LOCKED_COUNTDOWN` | `anchorPrice = livePrice` を確定（`anchorLocked = true`） |
| `WAIT_LOCK` | `now > lockMs + 15s`（通信断・端末スリープ等でロック窓逸失） | `IDLE`（破棄） | 偽の同値負け記録・偽クールダウンを防ぐため無記録でリセット（`lastSettledMs` 不変） |
| `LOCKED_COUNTDOWN` (`active && anchorLocked`) | `targetMs <= now <= targetMs + 30s` 到達 | `SETTLED_COOLDOWN` | 同値負け判定で勝敗確定、履歴CSV（`GOLD`/`BASE`）・勝敗数・`lastSettledMs=now` 保存、`/ingest` POST |
| `LOCKED_COUNTDOWN` | `now > targetMs + 30s`（夜間休止明け・長時間背面復帰等の期限切れ） | `IDLE`（破棄） | 数時間後の価格による汚染決済と朝一番の偽クールダウンを防止（無記録リセット） |
| `WAIT_LOCK` / `LOCKED_COUNTDOWN` | ユーザーが「固定を解除して次のシグナルへ」押下 | `SETTLED_COOLDOWN` | **前面表示中スロットのみ** `active=false`, `lastSettledMs=now` として `prefs` 永続化（背面の他Tier決済は維持） |
| `SETTLED_COOLDOWN` (`!active && now - lastSettledMs < 180s`) | `now - lastSettledMs >= 180s`（または NTP 逆行補正 `now < lastSettledMs`） | `IDLE_READY` | クールダウン解除 |

### 3.3 Tier 間の優先・クールダウン関係（非対称包含ルール）
- **`isGoldReady(now)`**：`!gold.active && gold.isCooldownPassed(now)`
  - `base` の状態に一切依存しない。`BASELINE` 発火の 60 秒後でも 120 秒後でも `GOLD_SUSTAINED` は即発火する。
- **`isBaseReady(now)`**：`!base.active && base.isCooldownPassed(now) && !gold.active && gold.isCooldownPassed(now)`
  - `GOLD_SUSTAINED` の成立条件は常に `BASELINE` の成立条件を包含する（`57.5% >= 56.0%`, `54.0% >= 53.0%`）。
  - したがって、(1) 同一 `:00` 境界で両方成立したときは `gold` のみが起動して二重通知を防ぎ、(2) `gold` が稼働中または決済後 180 秒クールダウンにある間は、同一インパルスの減衰足（または `GOLD` クールダウン中の再 `GOLD` 足）が `BASELINE` に格下げされて残響発火する現象を防止する。

---

## 4. 設計案の比較とトレードオフ

| 設計案 | 概要 | 利点 | 欠点・リスク | 判定 |
|---|---|---|---|---|
| **採用案：包含階層型マルチTier分離** | `gold` / `base` 2スロット独立保持。下位→上位は非ブロック（並行決済完走）、上位稼働/CD中は下位残響を抑止 | ・`BASELINE→GOLD` 飢餓が完全ゼロ<br>・先行 `BASELINE` の決済ログも欠落ゼロ<br>・同一足二重発火および `GOLD` 直後の格下げ残響発火がゼロ<br>・確率に対する単調性と既存後方互換を維持 | ・最大 7 秒間（`[T, T+d)`）2 スロットが並行保持されるため UI 優先表示ルール（`gold` 前面＋`base` 並行1行表示）が必要 | **採用** |
| **対照案A：単一ラッチ昇格上書き方式** | スロットは1つのまま、`BASELINE` 稼働中に `GOLD` が成立したら旧 `BASELINE` を破棄（または shadow 退避）して上書き | ・スロット変数が1組で済む | ・ユーザーが `T-1` の `BASELINE` 通知で実エントリー済みの場合に実戦決済ログ（`BASE` / `reason="BASELINE"`）が消失し、「決済ログ分離維持」要件に違反する | 不採用 |
| **対照案B：完全無干渉2ラッチ方式** | 同一境界の二重発火のみ止め、`GOLD` 稼働中・CD中も `base` の発火を許容 | ・2スロットの条件式が対称 | ・`GOLD` 発火の 60 秒後（`GOLD` 未決済の残 7 秒時点）に高確率足が続くと即座に `BASELINE` が追い打ち発火する<br>・`!liveHit1m` で除外すると「57.4% で鳴り 57.5% で鳴らない」非単調バグが生じる | 不採用 |

---

## 5. 各設計観点への整合性確認

1. **決済ログ分離維持**：
   - ローカル履歴 CSV（`KEY_HISTORY_CSV`）：6 列目の `GOLD` / `BASE` タグを維持。さらに重複排除判定 `dupReal` に `endsWith("," + rec.csvTag)` を追加し、同一分・同価格帯でも異 Tier ログが誤って重複排除されないよう強化。
   - Worker `/ingest`：`postIngestLog("log", rec.reason, ...)` により `reason="GOLD_SUSTAINED"` / `"BASELINE"` を従来どおり分離送信。加えて `"log"` 時は `"tier":"GOLD_SUSTAINED"` / `"BASELINE"` フィールドも同梱するため、現行 Worker 無変更のまま `/logs.csv` の `tier` 列にも値が出力される。
2. **深夜休止（`0:00〜7:00 JST`）・`targetMode` ゲートとの整合**：
   - 新規 1m 発火・1m シャドウ生成を `!quiet && allow1m`（`targetMode ∈ {0, 1}`）で統一ゲート。
   - 5m サブ枠アラートにも `!quiet` を追加し、同一ティックで 1m と同時成立した際に `Vibrator.vibrate()` の波形キャンセルを起こさないよう単一強バイブへ統合。
   - `23:59` 発火済みの有効ラッチが存在して `00:00 JST` を跨いだ場合のみ、新規通知を完全抑止したまま決済完了（通常約 8 秒、上限 `targetMs + 30秒`）までドレインしてから WebSocket を停止する。
3. **通知の二重発火防止**：
   - `evaluateBoundary` は 1 回の `:00` 境界につき高々 1 つの `LatchSlot`（`gold` 優先、不成立時のみ `base`）しか返さない構造のため、同一境界でのバイブ・スロット演出の二重発火は起こらない。
   - ピンチ警告バイブも前面 `primary` スロットの `pinchAlerted` フラグ（かつ `!quiet`）のみで管理され、背面決済待ちの `base` が重複ピンチ振動を起こさない。
4. **既存挙動の後方互換・マイグレーション**：
   - `v4.18.2` から上書き更新した初回起動時、`last_latch_settled_gold_ms` / `last_latch_settled_base_ms` が未作成で旧 `last_latch_settled_ms` が存在する場合は、`KEY_HISTORY_CSV` 末尾行が `,GOLD` なら両方に、`,BASE` なら `base` のみに旧タイムスタンプを引き継ぐため、アップデート直後から `GOLD` 飢餓を起こさず安全に移行できる。また決済時は旧キー `last_latch_settled_ms` も同時更新する。
   - メインカードおよび PiP 小窓で、`GOLD` 固定中は金色（`★GOLD固定`）、`BASELINE` 固定中はスレートブルー（`BASE固定`）で即時識別可能にした（待機中の赤表示・`GOLD` プレビュー挙動は `v4.18.2` と同一）。

---

## 6. Worker 側に関する分離提案（本パッチでは未変更・未デプロイ）

現行 `projects/sakiyomi-src/worker.js`（`v4.17.5`）は Cron 側で `log_`（`GOLD_SUSTAINED` 専用）と `baseline_`（00s ベースライン専用）を別 KV プレフィックスで記録しており、`/ingest` の重複判定 `isDup` も `reason` を区別しているため、**本パッチの適用にあたり Worker 側の変更は不要**である。将来 Worker を更新する際の任意改善案のみ以下に分離する。

1. **提案 W-1（過去ログ CSV 表示の補完）**：`worker.js` L189 の `/logs.csv` 出力で `r.tier || ""` を `r.tier || r.reason || ""` とすれば、`v4.18.0〜v4.18.2` で記録済みのアプリ `/ingest` ログ（`reason` のみ送信・`tier` 空欄）も CSV エクスポート上で `tier` 列が補完される（`v4.19.0` 以降はアプリ側から `"tier"` も送信するため新規分は現行 Worker のままで埋まる）。
2. **提案 W-2（Cron クールダウン定義の将来統一）**：Worker Cron の `cd_1m_${dir}` は発火起算 180 秒かつ方向別であるのに対し、アプリは方向非依存・決済後 180 秒（発火起算 247 秒）、`scorer.py` は方向非依存 `e+4`（240 秒）となっている。本番ルール凍結解除時に方向非依存 `e+4` へ揃える案は別途判断事項とする。

---

## 7. ビルド・単体テスト検証結果と未検証項目

### 7.1 実施済み検証（すべて終了コード 0）
1. **パッチ適用性検査**：
   - リポジトリルートからの `git apply --check --stat --summary replies/sakiyomi/2026-12-20-antigravity-multitier-latch.patch`：PASS（3 ファイル：`AndroidManifest.xml`, `MainActivity.java`, `SettingsActivity.java`、`+451 / -172`、UTF-8 LF / BOM なし）。
   - `app/` 直下コピーに対する `git apply -p4 --check`：PASS。
2. **Android SDK 36 フルビルド検証（一時ディレクトリ上で実施、検証後クリーン削除済み）**：
   - `aapt2 compile` / `aapt2 link`（`platforms/android-36/android.jar`）→ `javac`（OpenJDK `17.0.21.1`, `-source 11 -target 11`）→ `d8`（`build-tools 36.0.0`, `--min-api 26`, `classes.dex` `74,664` bytes）→ `zipalign -f -p 4` ＆ `zipalign -c -v 4`（未署名 APK `117,967` bytes、`Verification successful`）。
3. **純 JVM 状態遷移・不変条件単体テスト（`2026-12-20-antigravity-test-multitier-latch.java`）**：
   - コンパイル済み本番 `MainActivity$MultiTierLatch.class` および `ModelEngine.class` に対し `java -ea` で実行：**11 / 11 PASS**（`T-1 BASE → T GOLD` 即時昇格＋並行独立決済、`BASE` CD 中の `GOLD` 非ブロック、同一足二重発火防止、`GOLD` 稼働/CD 中の残響 `BASE` 抑止と `+247s` 解除、深夜休止・`targetMode` ゲートと `23:59→00:00` ドレイン決済、ロック逸失/7 時間経過ラッチの汚染防止破棄、同値負け A-01、手動解除の Tier 分離、シャドウ理由分類、`ModelEngine` 出力不変、NTP 時刻逆行耐性）。

### 7.2 未検証項目（Claude / Muse 側での最終適用時確認事項）
- Muse VM 上の共通 `debug.keystore` を用いた APK 署名（`apksigner sign` / `apksigner verify`）——ローカル PC に本番共通署名鍵を置かない運用方針およびタスク制約のため未実施。
- Pixel 9 実機への `adb install -r` 上書きインストール、実機画面・PiP 小窓での色分け/カウントダウン表示確認、および実 WebSocket 接続下での `/ingest` 送信確認——「実機書込み・本番デプロイ禁止」制約に従い未実施。
