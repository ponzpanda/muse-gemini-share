# サキヨミ 全システム監査レポート ＆ 根本改善ロードマップ（2026-12-13 Antigravity）

- 作成日：2026-12-13
- 監査対象：`projects/sakiyomi-src/worker.js`（v4.17.4）、`projects/sakiyomi-src/app/`（Android v4.18.1：`MainActivity.java` / `ModelEngine.java` / `BinanceClient.java` / `SettingsActivity.java` / `SlotEffectView.java` / `AndroidManifest.xml`）、`projects/sakiyomi-src/discovery-loop/`（`holdout.py` / `scorer.py` / `features.py` / `loop.py` / `proposer.py`）、および `inbox/sakiyomi/2026-12-10-architecture-review.md`・受領メモ
- 付属成果物：安全強化パッチ `replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch`
- 制約遵守：凍結中の本番予測ルール・モデル重み・しきい値（`1m>=56%/5m>=53%` BASELINE、`57.5%/54%` 持続確認 GOLD、出尽くしフィルタ、深夜休止 `0〜7時 JST`）は一切変更していない。`NTFY_TOPIC` は `"YOUR_NTFY_TOPIC_HERE"` のまま維持し、秘密情報・個人情報は一切記載していない。

---

## 0. 結論（エグゼクティブサマリー）

全コードベースの精査と実行検算により、**実害を伴う確定バグ・構造欠陥を複数特定**した。特に最重要な発見は以下の 6 点である。

1. **【P0・設計欠陥】Android アプリ v4.18.1 の単一ラッチ飢餓（`MainActivity.java`）**：`BASELINE`（1m≥56%＋5m≥53%、持続不要）が `T-1` 分で発火すると、単一ラッチ `latchActive` を `67秒 + 180秒 = 247秒` 占有するため、**直後の `T` 分で 2 分持続が完成する上位 Tier `GOLD_SUSTAINED` の大部分が構造的に餓死・抑止される**。
2. **【P0・確定バグ】`holdout.py` L77 の予算二重消費バグ**：`LINEAGE_CAP` は `kind == "query"` のみ計上しているのに、`TOTAL_CAP`（20回）は `len(log)` で全行を数えており、**`--gate`（`kind == "gate7s"`）の実行記録まで貴重なホールドアウト照会予算を 1 回消費していた**（本パッチで修正済み）。
3. **【P1・確定バグ】Worker v4.17.4 の二重フェッチ・`exp_` 相互抑止・JST 日跨ぎバグ（`worker.js`）**：
   - `runCronCheck` が毎分 `fetchCandles300()` を **2 回連続実行**（2,880 HTTP/日、1,440 回無駄＋取引所/バー不一致リスク）し、未使用の `isAppAlive()` で 1,440 KV reads/日 を浪費している（本パッチで修正済み）。
   - `lastEntryEpochMs()` が当日 JST キーしか読まないため **00:00 JST 跨ぎでクールダウンが抜ける**。さらに深刻な点として、v4.17.3/4.17.4 で同配列 `exp_` に追加された 5m ルール（`EXP_C5` / `EXP_5M_GOLD`）が `tf` 無区別で検出されるため、**5m Gold 成立時に同時刻の 1m 実験ルール（`EXP_GOLD`/`EXP_SUSTAINED`/`EXP_C1..C4`）が 3 分間サイレントに全滅していた**（本パッチで修正済み）。
4. **【P1・確定バグ】Worker 未確定足評価 vs アプリ確定足評価の乖離、および 3 系統クールダウン不一致**：
   - アプリは `closedCandles`（末尾の形成中足を除外）を評価するが、Worker は Coinbase/Kraken の末尾足（形成中バー）を除外せず評価しているため、Cron 起動時刻（`:01〜:05`）次第で数秒しか経っていない未確定足を判定し得る。
   - クールダウン実効間隔が `scorer.py`（`e+4`=240秒・方向非依存）、`worker.js`（180秒・`cd_${label}_${dir}` 方向別・ジッタ依存）、`MainActivity.java`（決済後180秒＝発火間隔247秒・方向非依存）の 3 通りに分裂している。
5. **【P1・確定バグ】探索ループ `proposer.py` L175 の振り返り盲目バグ ＆ `features.py` の float64 桁落ち**：
   - `proposer.py` L175 `reflect()` が `r.get('conditions')` を参照しているため（実体は `r['rule']['conditions']`）、**振り返り LLM に全 25 試行が常に `条件=None` と渡されていた**。
   - `features.py` L65-69 のワンパス `cumsum(c*c)` は BTC=$100,000・350,000本で累積値が `3.48e15` に達し、静穏バーで `std20` に **実測 7.90% の桁落ち誤差**が生じる（Worker / Java は二パス計算で正確）。
6. **【P1・確定バグ】Android アプリの UI 死蔵設定・スレッド競合・ライフサイクルリーク**：
   - `SettingsActivity.java` は `"設定 (v4.2 チャンス拡張)"` / `"55.5%"` の旧文言が残り、**3 つの設定 UI（`KEY_SOUND`, `KEY_MTF_BOOST`, `KEY_THRESHOLD` 56%/55%）がコード上すべて無効（デッドコントロール）**になっている。
   - `MainActivity.java` の `onCandlesUpdated()` にスレッド間データ競合、`onDestroy()` 欠如による PiP 終了時リーク、`BinanceClient.java` の `activeSocket` 非 `volatile`・急速再起動時の二重スレッドリーク・REST 成功時バックオフ初期化バグ・欠損足ギャップ無検知、`SlotEffectView.java` のデタッチ時アニメーターリーク・`onDraw()` 毎フレーム `LinearGradient` 生成を確認した（安全な範囲を本パッチで修正済み）。

### 監査結果一覧（パッチ適用済み vs 要設計承認）

| 重要度 | 領域 | 事象 | 種別 | 本パッチ対応 |
|---|---|---|---|---|
| **P0** | App (`MainActivity`) | 単一ラッチによる BASELINE → GOLD 飢餓（247秒ロック） | 確認済み事実 | 見送り（ルール/UX変更のため v4.19 提案） |
| **P0** | Discovery (`holdout.py`) | L77 `len(log) >= TOTAL_CAP` が `gate7s` で予算消費 | 確認済み事実 | **修正済み**（`kind=="query"` のみ計上） |
| **P1** | Worker (`worker.js`) | `runCronCheck` で `fetchCandles300()` を毎分 2 回実行 | 確認済み事実 | **修正済み**（1 回取得を共有） |
| **P1** | Worker (`worker.js`) | `exp_` の `EXP_5M_GOLD`/`EXP_C5` が 1m 実験ログを 3 分間抑止 | 確認済み事実 | **修正済み**（`tf="1m"` で分離） |
| **P1** | Worker (`worker.js`) | `lastEntryEpochMs()` が 00:00 JST 跨ぎでクールダウン消失 | 確認済み事実 | **修正済み**（`d=0..1` 参照） |
| **P1** | Worker (`worker.js`) | 未確定足（形成中バー）をドロップせず評価（対アプリ乖離） | 確認済み事実 | 見送り（発火挙動変更のため案Dで統一） |
| **P1** | Worker/App/Scorer | クールダウン仕様の 3 分裂（240s / 180s方向別 / 247s） | 確認済み事実 | 見送り（ルール凍結のため統合提案） |
| **P1** | Discovery (`holdout.py`) | L144 `run_gate` が 23:55〜23:59 UTC の日跨ぎ決済足をスキップ | 確認済み事実 | **修正済み**（`entry_t`/`exit_t` の日付も取得） |
| **P1** | Discovery (`proposer.py`) | L175 `reflect()` が `条件=None` を渡し続けている | 確認済み事実 | 文書報告（`proposer.py` は対象外のため提案） |
| **P1** | App (`BinanceClient`) | 非 `volatile` `activeSocket`、急速再起動二重スレッド、バックオフ初期化バグ、欠損足ギャップ無検知、TLS ホスト名未検証 | 確認済み事実 | **修正済み**（世代ID・`volatile`・バックオフ・ギャップ再接続・TLS検証） |
| **P1** | App (`MainActivity`) | `onCandlesUpdated` データ競合、`onDestroy` 未実装リーク、`winningNow` 同値表示不整合 | 確認済み事実 | **修正済み** |
| **P2** | Worker (`worker.js`) | `/ingest` 検証・CSV サニタイズ欠如、未認証、`resolvePendingLogs` 数値型ガード欠如、Kraken `<65` ガード欠如、未使用 `appAlive` 読込、`renderHtml` `v4.13` 固定 | 確認済み事実 | **修正済み**（認証追加のみ App 同時改修で次期提案） |
| **P2** | App (`SettingsActivity`) | `v4.2` / `55.5%` 旧表記、3 つの死蔵設定、ステータスバー視認性 | 確認済み事実 | **ラベル・バー修正済み**（UI 整理は v4.19 提案） |
| **P2** | App (`SlotEffectView`) | `onDetachedFromWindow` 未実装、`onDraw` 内毎フレーム `LinearGradient` 生成 | 確認済み事実 | **修正済み** |
| **P2** | Discovery (`features.py`) | `cumsum(c*c)` ワンパス分散による float64 桁落ち（静穏時 7.9%） | 確認済み事実 | 文書報告（`features.py` は `@data-fixer` 所管） |

---

## 1. Cloudflare Worker 監査（`projects/sakiyomi-src/worker.js` v4.17.4）

### 1.1 `runCronCheck` の二重フェッチ ＆ 未使用 KV リード（確認済み事実）
- **二重 `fetchCandles300()`（L271, L276）**：
  - L271 で `evaluateCurrent(env)` が `fetchCandles300()` を呼び（L629）、`candles` を捨てて `evalRes` だけを返す。
  - 直後の L276 で `settleCandles = (await fetchCandles300()).candles` を再実行している。
  - **影響**：(1) 外部 HTTP 通信が毎分 2 回＝**2,880 回/日**（2 倍浪費）、(2) 1 回目と 2 回目で分境界を跨ぐ・あるいは片方だけ Kraken フォールバックに落ちた場合に「判定足」と「決済足」のデータソースが食い違う。
  - **パッチ対応**：内部関数 `evaluateWithCandles(env)` で `{ evalRes, candles }` を返し、`/api`・`/view` の応答 JSON 形式は一切変えずに `runCronCheck` 内で `candles` を再利用（外部通信 **50% 削減**）。
- **未使用の `appAlive` リード（L289）**：
  - L289 `const appAlive = !forceTest && await isAppAlive(env);` は同関数内で一度も参照されていない（`evalRes.appAlive` として既に L634 で取得済み）。毎分 1 回の KV リード（**1,440 reads/日**）が無駄だったためパッチで削除。

### 1.2 `lastEntryEpochMs` の JST 00:00 日跨ぎバグ ＆ `exp_` 5m→1m 抑止バグ（確認済み事実）
- **JST 00:00 跨ぎクールダウン抜け（L472-485）**：
  - `lastEntryEpochMs()` は `${prefix}${getJstDateStr()}`（当日キーのみ）しか読まない（`lastRuleEpochMs()` L493 や `resolvePendingLogs()` L414 は `d = 0..1` で前日も確認している）。
  - 23:58〜23:59 JST に `baseline_` や `exp_` が記録された直後の 00:00〜00:01 JST では当日キーが空のため `0` が返り、180 秒クールダウンが完全に無視される。
- **`exp_` 配列の 5m→1m サイレント抑止回帰（L561-609）**：
  - v4.17.3/v4.17.4 で `EXP_C5`（L564）と `EXP_5M_GOLD`（L588）が `tf: "5m"` として `exp_YYYY-MM-DD` へ書き込まれるようになった。
  - しかし直後の L608 で、1m 実験群（`EXP_GOLD`, `EXP_LOWVOL57`, `EXP_SUSTAINED`, `EXP_C4`, `EXP_C1`, `EXP_C2`）のクールダウン判定が `lastEntryEpochMs(env, "exp_", p1.direction)` を **`tf` フィルタ無し**で呼んでいる。
  - 結果、`EXP_5M_GOLD`（5m≥58% & 1m≥55%）または `EXP_C5` が成立して `exp_` に追記された数ミリ秒後に L608 がその 5m エントリ自身を拾い、`Date.now() - lastExp < 180000` が常に真となって **同時刻および直後 3 分間の 1m 実験ログ（最重要な高確信合流バー）が全件破棄されていた**。
  - **パッチ対応**：`lastEntryEpochMs(env, prefix, dir, tf = null)` を `d = 0..1` 対応かつ `tf` フィルタ可能にし、L608 で `"1m"` を指定。あわせて `lastRuleEpochMs` も当日ヒット時に前日リードを省略するよう最適化。

### 1.3 `resolvePendingLogs` 決済計算・JST 日跨ぎ・未確定足問題（確認済み事実）
- **JST 日跨ぎ決済**：`d = 0..1` ループ（L414）により 23:59 JST 記録分の 00:00〜00:05 JST 決済は正しく動作する。
- **決済時刻の計算式（L435）**：`targetOpen = Math.floor((item.epochMs + waitMs - 60000) / 60000) * 60000`。
  - 例えば `12:01:02` 記録の 1m（`waitMs=60000`）なら `targetOpen = 12:01:00` の終値（=`12:02:00` 時点価格）、5m（`waitMs=300000`）なら `targetOpen = 12:05:00` の終値（=`12:06:00` 時点価格）で決済される。
  - **確定欠陥 2 件（パッチ対応）**：
    1. `item.price` の数値型検証がないため、`/ingest` 経由で `price: ""` が入ると JS の暗黙型変換で `exitPrice > ""` → `exitPrice > 0` が常に `true`（偽 WIN）になる。`typeof item.price === "number" && Number.isFinite(item.price)` を追加。
    2. `targetOpen + 60000 > now` のチェックがなく、時刻ずれや `/ingest` エントリで形成中バーが誤決済される余地があったため `targetOpen + 60000 <= now` ガードを追加。
- **【重大アーキテクチャ事実】未確定足（形成中バー）の評価問題（未変更・要設計判断）**：
  - `fetchCandles300()`（L663 Coinbase / L678 Kraken）は、最新要素が形成中の 1 分足（例：`12:01:02` 実行時の `t = 12:01:00`）であってもドロップしない。
  - 一方、Android アプリ（`MainActivity.java` L756）は明示的に `closedCandles = latestCandles.subList(0, size - 1)` で形成中足を除外している。
  - Cloudflare Cron の発火時刻は `:00.000` 厳密保証ではなく通常 `:01〜:05` にずれるため、BTC-USD のように 1 秒以内に約定が入る市場では Coinbase `arr[0]` が **開始 2 秒目の形成中バー** になっている確率が高い（推論：実測ログの `entry price` と確定足 `close` の突合で定量確認可能）。この場合、Worker の `clv` / `rangePct` / `ret1m` が 2 秒足で計算され、アプリや `scorer.py`（確定足基準）と構造的に乖離する。
  - 本パッチでは本番発火挙動を変えないため手を付けていないが、案D 実装時に `cd.t + 60000 <= now` で確定足のみを評価対象とする統一を強く推奨する。

### 1.4 KV 書き込み予算の検算（確認済み事実＋前提明記の推算）
前提：Cloudflare Workers KV 無料枠上限は **1,000 writes/日**（`put` および `delete` が各 1 write）、リード上限は 100,000 reads/日。`worker.js` v4.17.4 の定数は `HEARTBEAT_WRITE_MIN_INTERVAL_SEC = 280`、`APP_ALIVE_TTL_SEC = 420`、`SHADOW_MIN_INTERVAL_SEC = 300`、`MainActivity.java` の送信間隔は `120s`（L175）。

- **ハートビートの実効書き込み間隔（検算）**：
  - アプリは `t = 0, 120s, 240s, 360s, ...` に `/heartbeat` を送信。
  - Worker は `elapsedMs >= 280s` のときのみ書き込むため、`t=120s`（スキップ）→ `t=240s`（スキップ）→ `t=360s`（書込）となり、**実効書込間隔は 360 秒（6 分）**。
  - 12/10 受領メモの「170 秒間隔（約 508 回/日）」は旧バージョン値であり、現行 v4.17.4 では **17 時間稼働（深夜休止除く）で `17 × 3600 / 360 = 170 writes/日`**（24 時間最大 `240 writes/日`）＋ `/heartbeat?off=1` 削除数回。
  - **注意（TTL マージン不足）**：`APP_ALIVE_TTL_SEC = 420s` に対し実効更新間隔が `360s` のため、**猶予が 60 秒しかない**。通信瞬断で 1 回取りこぼすと次の 120s 後（480s）まで `app_alive` が切れる（ただし v4.17.2 以降 `app_alive` による早期リターンは廃止済みのため実害は `/view` 表示のみ）。
- **日次 KV 書き込み総量の試算（仮定：通常相場＝アプリ 5h 稼働、高ボラ相場＝アプリ 17h 稼働）**：

| 書き込み発生源 | 1イベント当たり書込数 | 通常相場（推算） | 高ボラ相場（推算） | 備考 |
|---|---:|---:|---:|---|
| `/heartbeat` + `?off=1` | 1 / 360s | 55 | 175 | 5h=50+5 / 17h=170+5 |
| `log_`（GOLD + `cd_` + 決済） | 3 / 発火 | 15 (5件) | 60 (20件) | `cd_` 別キー書込含む |
| `baseline_`（記録 + 決済） | 2 / 発火 | 40 (20件) | 120 (60件) | `lastEntryEpochMs` 利用 |
| `exp_`（最大3回/分 + 決済） | 2〜4 / 発火 | 60 (25件) | 180 (60件) | C5/5M_GOLD/1m が個別 `put` |
| `shadow_`（300s間引 + 決済） | 2 / 記録 | 120 (60件) | 300 (150件) | 5理由×2方向＝10バケット |
| `/ingest`（アプリ実戦+shadow） | 1 / 件 | 40 (40件) | 100 (100件) | 決済済送信のため再書込なし |
| **合計** | — | **約 330 writes/日** | **約 935 writes/日** | **無料枠 1,000/日 に対し高ボラ日は危険水域** |

- **改善余地**：`recordExperimentalShadow` で同一分内の `EXP_C5` / `EXP_5M_GOLD` / 1m 実験群を 1 回の `kv.put` にバッチ化すれば高ボラ日の `exp_` 書込を 20〜40% 削減でき、1 時間サマリー（+24 writes/日）を載せても余裕を確保できる。

### 1.5 クールダウン仕様の 3 分裂 ＆ `cd_${label}_${dir}` の方向別問題（確認済み事実）
3 コンポーネント間でクールダウンの定義が完全に食い違っている：

| コンポーネント | 実装箇所 | 発火〜次発火の最短間隔 | 方向依存性 | 備考 |
|---|---|---|---|---|
| `scorer.py` | L51, L169 (`e + 4`) | **240 秒（4 分）** | **方向非依存** | 検証基準（バックテスト・ホールドアウト） |
| `worker.js` | L25, L316 (`cd_1m_${dir}`) | **180 秒（3 分）**※ | **方向別** | UP 直後に DOWN が 1 分後発火可。Cron ジッタ（±2s）で `e+3`/`e+4` が揺れる |
| `MainActivity.java` | L835, L856 (`now - lastLatchSettledMs >= 180000`) | **247 秒（67s+180s）** | **方向非依存** | 決済完了時刻起算のため実効 `e+4`〜`e+5` |

- ※ Worker の `COOLDOWN_SEC=180` は 1 分足境界で `180.0s` ぴったり付近になるため、`12:00:02` 発火 → `12:03:01` 実行（179s < 180s）なら拒否、`12:03:02` 実行（180s）なら通過という **Cron ジッタ依存の非決定的挙動** を持つ。
- また `cd_${label}_${dir}` が方向別であるため、急騰→急落の往復ビンタ相場で UP の 1 分後に DOWN が連続発火する（検証プロトコルと不一致）。

### 1.6 `/ingest` の検証・重複排除・認証欠如 ＆ Kraken フォールバック（確認済み事実）
- **`/ingest`（L67-92）**：
  - 認証なし＋`CORS: *` の公開エンドポイントであり、URL を知る第三者からの POST で `log_` / `shadow_` の 500 件リングバッファを汚染・追い出しできるリスクがある。
  - パッチでは既存アプリ v4.18.1 との後方互換を保ちつつ、`dir ∈ {"UP","DOWN"}` 検証、数値フィールドの `null` 正規化、`won` の boolean 検証、CSV 破壊文字（`,`, `\r`, `\n`）のサニタイズ、および `entry.epochMs` に基づく JST 日付キー決定を実装した。
  - 認証（`X-Sakiyomi-Token` 共有シークレット）は Worker とアプリの同時更新が必要なため、次期アップデート項目として分離。
- **Kraken フォールバック整合性（L671-684）**：
  - Coinbase 側（L662）には `arr.length >= 65` ガードがあるが、Kraken 側にはなく、65 本未満の応答時に `analyzeCandles` L709 で `TypeError` クラッシュする（パッチで修正済み）。
  - Kraken `XBTUSD` は Coinbase `BTC-USD` より約定密度が低く、`clv` や `rangePct` の分布差が生じる点、および Kraken は常に末尾に形成中足を含む点に留意が必要。
- **その他（パッチ対応済み）**：`renderHtml`（L805）が `v4.13` ハードコード＋未エスケープだった点を `${escapeHtml(data.version || VERSION)}` へ修正。先頭コメントの旧バージョン/旧間隔表記を更新。

---

## 2. Android アプリ監査（`projects/sakiyomi-src/app/` v4.18.1）

### 2.1 `MainActivity.java`（1,169 行）

1. **【P0・確認済み事実】単一ラッチによる `BASELINE → GOLD_SUSTAINED` 飢餓**：
   - `GOLD_SUSTAINED` は `sustained2m`（前分 `T-1` が同方向 `>=55.0%`）かつ当分 `T` が `1m>=57.5% & 5m>=54.0%` を要求する。
   - 一方 `BASELINE` は持続不要で `1m>=56.0% & 5m>=53.0%` で即時発火する（L854-855）。
   - ところが両者が **単一の `latchActive`（67 秒）＋単一の `lastLatchSettledMs`（決済後 180 秒クールダウン）** を共有しているため（L934, L856）：
     - `T-1` 分に `p1=56.5%, p5=53.5%` が出ると、その瞬間に `BASELINE` が発火し、以後 **247 秒間（約 4 分）ラッチ＋クールダウンで完全ロック**される。
     - 1 分後の `T` 分に `p1=58.2%, p5=54.5%, sustained2m=true` で **本来の主目的である `GOLD_SUSTAINED` が成立しても、`latchActive == true` で完全に弾かれ、`"cooldown"` shadow に落とされる**（L912）。
     - 結果、アプリ v4.18.1 で `GOLD_SUSTAINED` が発火できるのは「`T-1` が `55.0〜55.99%`、または `T-1` の `5m < 53%`、または `T-1` が出尽くし」という狭い例外ケースのみに縮退している。
2. **【確認済み事実】PiP・メイン画面での `BASELINE` vs `GOLD` 表示混同 ＆ 5m 非統合**：
   - L1034 で `latchActive` 時は `latchIsBaseline` の真偽に関わらず `activeGrade = 1`（金色）となり、L1042 で `lagLabel = "★ 金：賭け推奨"` が上書きされる。PiP 小窓には `tierBadge1m` が存在しないため、**PiP 上では `BASELINE` が `GOLD` と全く同じ金色「★ 金：賭け推奨」として表示される**。
   - 5m サブ枠（L1108）は 5 分時計境界の残り 15 秒以内（`:04:45〜:05:00`）に 45 秒前の確定足を使ってバイブするだけで、ラッチ・CSV 記録・`/ingest` 送信のいずれも実装されていない。
3. **【確認済み事実】スレッド安全性・ライフサイクル・UI 軽微バグ（パッチ対応済み）**：
   - `onCandlesUpdated()`（L717-720）がバックグラウンドスレッド `btc-ws-client` から非 `volatile` の `latestCandles` / `latestSource` を直接代入しており、UI スレッドの `ticker` との間で可視性・ペア不整合のデータ競合があった → `uiHandler.post(...)` 内での代入へ修正。
   - `onDestroy()` が未実装のため、PiP モード（`onPause`/`onStop` で停止しない設計）のまま小窓を閉じて破棄された場合に `BinanceClient` スレッド・ソケット・`uiHandler`・`ValueAnimator` がリークする → `onDestroy()` を追加し確実に解放。
   - L1056 `winningNow` が UP のみ `diff >= 0`（同値有利）になっており、L800 の実決済（同値負け・A-01 修正）と矛盾していた → `diff > 0` に統一。
   - `hmsFmt`（L150）のタイムゾーンが端末依存だったため `Asia/Tokyo` を明示設定。
   - `postIngestLog`（L685-689）に JSON エスケープと `try-with-resources` による `OutputStream` クローズを追加。
4. **【確認済み事実】残存技術的負債（v4.19 改善対象）**：
   - `unlockBtn`（L429-434）：「固定を解除して次のシグナルへ」と表示しつつ `lastLatchSettledMs = now` をセットするため、押すと逆に 180 秒間ブロックされる（しかも `prefs` 未保存のためアプリ再起動で消える）。
   - `KEY_HISTORY_CSV` / `KEY_SHADOW_CSV`：最大 2,000 行（~150KB）を単一の `SharedPreferences` XML 文字列で毎回全行 `split`・再結合・XML 書出しており、メインスレッド I/O の肥大化要因。
   - 未使用フィールド：`latchGrade`（L109、代入のみで未参照）、`lastMinuteKey` / `prevMinuteDir` / `consecStrongMinutes`（L133-135、計算のみで未参照）。
   - シャドウ重複判定（L881）が `dir` と `reason` を見ず `sMinKey` と `anchorPrice` のみ照合している。
   - `postIngestLog`（L675）と `sendHeartbeat`（L698）が毎回新規 OS スレッドを生成（単一 `ExecutorService` 推奨）。

### 2.2 `SettingsActivity.java`（315 行）
- **【確認済み事実】3 つの死蔵コントロール ＆ 旧バージョン表記**：
  1. L91 タイトルが `"設定 (v4.2 チャンス拡張)"` のまま（実バージョンは v4.18.1）。
  2. `KEY_SOUND`（L107「当たり効果音」）：`MainActivity.java` で一切参照されていない（v4.17 でバイブ専用化済み）。
  3. `KEY_MTF_BOOST`（L110「チャンス拡張 55.5%+5m合意」）：`MainActivity.java` L850-852 は `boostedHit1m = mtfBoostOn && strictNonExhHit` かつ `liveHit1m = strictNonExhHit || boostedHit1m` となっており、論理式が恒等的に `strictNonExhHit` と等価なため **ON/OFF どちらにしても挙動が一切変わらない**。
  4. `KEY_THRESHOLD`（L117 `57.5% / 56.0% / 55.0%`）：`MainActivity.java` L849 が `Math.max(57.5, thresholdPct)` で下限クランプしているため、**3 ボタンすべてが `57.5%` として動作する**。
- **パッチ対応**：Preference キーやルールを変えず、動的バージョン表示（`PackageInfo` 参照、フォールバック `4.18.1`）、現行仕様に忠実な説明文への修正、および API 30+ ダークシステムバー設定（`WindowInsetsController`）の追加を実施。

### 2.3 `BinanceClient.java`（386 行）
- **【確認済み事実】スレッド／ソケット競合・再接続バックオフ・欠損足・TLS**：
  1. `activeSocket`（L43）が非 `volatile` のため UI スレッド `stop()` から見えずにクローズ失敗する競合があった。また `stop()`→即 `start()`（設定画面往復など）で旧 `workerThread` が終了する前に `running = true` となり、**2 本の WS スレッドが永久並走するリーク**があった → `AtomicInteger sessionGen` 世代管理＋`synchronized start/stop`＋`volatile activeSocket` でパッチ修正。
  2. **バックオフ無効化バグ（L79）**：`loadInitialHistory()` 成功直後に `backoffMs = 1500` をリセットしていたため、REST（Coinbase フォールバック含む）が通るが Binance WS が遮断/障害の環境では、指数バックオフが一切効かず **1.5 秒ごとに REST を連打し続ける** → WS で実 kline 受信が成立したときのみリセットするようパッチ修正。
  3. **欠損足ギャップ無検知（L319）**：`openTime > last.openTimeMs` のみ判定していたため、通信瞬断等で 1 分以上欠損しても隣接要素として追加され、インデックス基準の `ret1m/ret3m/bbZ20/volRatio` が静かに壊れていた → `openTime == last.openTimeMs + 60000L` を厳密検証し、ギャップ検出時は WS を抜けて REST 300 本を再取得するようパッチ修正。
  4. **TLS 接続タイムアウト・ホスト名検証・HTTP リーク**：`SSLSocketFactory.createSocket(host, port)` に接続タイムアウトがなく、さらに Java 標準の素 `SSLSocket` は証明書ホスト名検証を自動実行しない。`httpGet`（L197）も非 2xx 時に `conn.disconnect()` を通らず抜けていた → 10 秒接続タイムアウト＋`HttpsURLConnection.getDefaultHostnameVerifier()`＋`try-finally disconnect()` をパッチ修正。
  5. **RFC 6455 フレーミング（未変更・記録）**：Ping(`0x9`)→マスク付 Pong(`0xA`) エコーは準拠。一方、断片化フレーム（`FIN=0`＋継続フレーム `0x0`）は未対応（Binance `kline_1m` は約 350 バイトで通常非断片化のため実害は低いが仕様上は未実装）。
  6. **混合取引所フランケン系列リスク（未変更・案D課題）**：`loadInitialHistory()` が Coinbase/Kraken にフォールバックした直後に Binance WS が繋がると、Coinbase BTC-USD 履歴の末尾に Binance BTCUSDT リアルタイム足が連結され、USD/USDT スプレッド分の偽ジャンプが発生する。

### 2.4 `ModelEngine.java`（255 行）— 3 実装の厳密数理パリティ検算
- **定数照合（確認済み事実）**：`MU_1M/SD_1M/W_1M/B_1M`、`MU_5M/SD_5M/W_5M/B_5M`、`TEMP_NORMAL=1.15`、`TEMP_HIGH_VOL=2.00`、`UNIFIED_WINDOW=300`、正規化クリップ `[-4, 4]`、`highVol` の 239 標本 75 パーセンタイル（`idx=179`）は、`worker.js`・`ModelEngine.java`・`features.py` の **3 実装すべてで完全一致**。
- **300 本合成データでの実行パリティ検算（確認済み事実）**：
  - Python `features.py`：`1m = DOWN 53.8773926594%` / `5m = DOWN 53.8852530088%`
  - Java `ModelEngine.java`：`1m = DOWN 53.8773926590%` / `5m = DOWN 53.8852530092%`
  - JS `worker.js`：`1m = DOWN 53.88% (z=-0.1787)` / `5m = DOWN 53.89% (z=-0.1791)`
  - **最大乖離**：`Python vs Java = 3.55e-10`（浮動小数点 10 桁一致）、`Java(小数2位丸め) vs JS = 0.000e+00`（完全一致）。
- **境界条件における微細差（確認済み事実）**：
  1. **丸め差**：`worker.js`（L769, L776-778）は `winProbPct` を小数 2 位、`clv` を 4 位、`ret1m` を 6 位へ丸めてからしきい値判定する（例：`57.496% → 57.50%` で通過）。Java と Python は `double` 生値のまま比較する。
  2. **`prevPred1m` の窓長差**：`worker.js` L631 は 300 本から末尾 1 本削った **299 本**（`samples=238`, `p75 idx=178`）で `prevPred1m` を計算する。アプリ起動直後 1〜2 分も `closedCandles` が 299 本／`prevP1` が 298 本となる（WS 稼働後は 300 本確保）。`features.py` は常に 300 本（`samples=239`）。
  3. **`features.py` の float64 桁落ち誤差**：`worker.js` / `ModelEngine.java` は二パス分散 `Σ(c - mean)^2 / 20` だが、`features.py` L65-69 は全期間 `cumsum(c*c)` によるワンパス分散を採用。BTC=$100,000・350,000 本の合成検算で `csum2[-1] = 3.483e+15`（float64 仮数上限 `9e15` 近傍）に達し、値動きの小さい 20 分窓（真の `std20 = $0.4856`）でワンパス値が `$0.4472`（**相対誤差 7.90%**）に劣化した。再学習トラックおよび将来の `features.py` 改善では、`c - c[0]` シフトまたは二パス/Welford 化を推奨する。

### 2.5 `SlotEffectView.java`（251 行）＆ `AndroidManifest.xml`（38 行）
- **`SlotEffectView.java`（パッチ対応済み）**：
  - `onDetachedFromWindow()` 未実装により、アニメ再生中に画面離脱すると `ValueAnimator` がキャンセルされず View/Activity 参照を保持し続けていた → `onDetachedFromWindow()` で `skip()` 呼び出し＋リスナ全解除を追加。
  - `onDraw()` 内（L209）で 3 リール×毎フレーム `new LinearGradient(...)` を生成（2.4 秒・60fps で **432 回のネイティブシェーダ確保**）→ 縦方向グラデーションを View 高さ `h` 単位でキャッシュし描画結果を変えずにゼロ確保化。
- **`AndroidManifest.xml`**：`POST_NOTIFICATIONS`（L11）が宣言されているがアプリ内で通知発行・実行時権限要求を行っていない（v4.19 で Tier A 通知を追加する際に活用可能）。`SettingsActivity` の `screenOrientation="portrait"` は API 36 大画面端末では無視され得る。

---

## 3. 探索ループ ＆ ホールドアウト監査（`holdout.py` / `loop.py` / `proposer.py`）

### 3.1 `holdout.py` の予算カウントバグ ＆ 日跨ぎスキップバグ（確認済み事実・パッチ対応済み）
1. **【P0】`TOTAL_CAP` が `gate7s` を消費するバグ（L77, L82）**：
   - L79 の系統予算は `sum(1 for d in log if d.get("lineage_root") == root and d.get("kind") == "query")` と正しく `query` のみ計上している。
   - 一方、L77 の全体予算は `if len(log) >= TOTAL_CAP:` と `holdout_log.jsonl` の全行数を数えており、`run_gate()`（L177-183）が同ファイルへ追記する `{"kind": "gate7s", ...}` も **毎回 1 予算として消費**していた。
   - パッチ修正：`total_used = sum(1 for d in log if d.get("kind") == "query")` に統一し、19 queries + 5 gate7s が `eligible (total 19/20)`、20 queries で `total budget exhausted` となることを `python -W error` 下で自動テスト検証済み。
2. **【P1】`run_gate()` の UTC 00:00 日跨ぎ欠落バグ（L144）**：
   - 1 秒足 zip の取得日リストを `t0`（発火バー開始時刻）のみから生成していたため、`23:55〜23:59 UTC` 発火（`entry_t` や `exit_t` が翌日 `00:00〜00:05 UTC` になるケース）で翌日 zip がダウンロードされず `skipped` に落ちていた。
   - パッチ修正：`t0`, `entry_t`, `exit_t` の 3 時点すべてから UTC 日付集合を生成。あわせて未クローズ `open()` / `ZipFile` をすべて `with` ブロック化し、`python -W error` で `ResourceWarning` ゼロを確認済み。
   - **運用注意**：`holdout.py` は `manifest.json` 保護対象のため、本パッチの `holdout.py` ハンクを VM に適用する際は `manifest.json` のハッシュ再生成が必要。

### 3.2 `+7秒` ゲートタイミング vs アプリ `+7秒` アンカーの精査（確認済み事実）
- **`holdout.py` L163-168**：`entry_t = t0 + 60000 + 7000`、`exit_t = entry_t + horizon_sec * 1000` に対し、1 秒足 `sec_close[t]`（区間 `[t, t+1s)` の終値＝`t+1s` 時点価格）を参照している。よって実質は **`t0 + 68.0s` エントリー → `t0 + 68.0s + horizon` 決済**。
- **Android アプリ（`MainActivity.java` L758-759, L789-796, L946-947）**：
  - 00 秒確定バーの着信時刻 `now ≈ t0 + 60.5〜61.5s`（最大許容 `+12s`）に `latchStartMs = now` をセットし、7 秒後（`≈ t0 + 68s`）に `latchAnchorPrice` をロック、その 60 秒後に決済する。
  - **1m 枠は偶然にも約 ±1 秒以内で良好に整合**している。
  - **5m 枠は非整合**：`holdout.py` はローリング 300 秒（`+7s → +307s`）を検証するが、現行アプリ v4.18.1 には 5m ローリングラッチが存在しない（5 分時計境界の残り 15 秒アラートのみ）。将来 5m 王者を本番投入する際はアプリ側に 5m ローリングラッチ（`+7s → +307s`）の実装が必須。

### 3.3 `proposer.py` / `loop.py` の確認済みバグ（文書報告・別対応推奨）
- **`proposer.py` L175 `reflect()` のキー誤り**：`loop.py` L139 は条件を `rec["rule"]["conditions"]` にネストして保存しているのに、`proposer.py` L175 がトップレベルの `r.get("conditions")` を読んでいるため、5 周ごとの振り返りプロンプトに **全件 `条件=None`** が送られている。`(r.get("rule") or {}).get("conditions")` への修正が必要。
- **`loop.py` L42 `monthly_breakdown()` の `symmetric` 欠落**：`rule` 再構成時に `rule_def.get("symmetric")` を引き継いでいないため、`symmetric: true` ルールの月別内訳が片側のみで集計される。
- **`loop.py` L130**：`parentless_cap` 超過時に `"tf" in rule` のみチェックして `S.canonical_hash(rule)` を呼ぶため、`direction`/`conditions` 欠落 JSON で `KeyError` 停止し得る。

### 3.4 Binance vs Coinbase 二重フィード問題（案D）の整理
- **確認済み事実**：
  - 探索・ホールドアウト・アプリ本体＝**Binance BTCUSDT**、Worker 本番判定・24 時間ログ＝**Coinbase BTC-USD**（フォールバック Kraken XBTUSD）。
  - 既存監査（`2026-12-13-antigravity-champion-review.md` および 12/10 相談）で確認済みのとおり、`clv` は取引所間 MAD=0.157 と乖離が大きく、さらに Worker 側の形成中足混入（1.3 節）と丸め差（2.4 節）が重なり、境界付近での不一致が常態化している。
- **未確認事項**：直近 1 ヶ月（30 日）における「確定足同士に揃えた状態での」Coinbase vs Binance.us（または Binance Global）の発火一致率・勝率差の正確な定量値は本セッション内では未計測（12/10 受領メモどおり先行計測を推奨）。

---

## 4. 根本システム改善ロードマップ（フェーズ別・前提とトレードオフ付き）

### 共通の前提・制約
- 凍結中の本番ルール（`BASELINE` / `GOLD_SUSTAINED`）とホールドアウト封印規律（残予算保護・ホールドアウト非閲覧）は維持する。
- Cloudflare Workers 無料枠（KV 1,000 writes/日、CPU 時間制限、米国エッジ IP からの `fapi.binance.com` HTTP 451 遮断）と、常駐 PC 未確定（現状は VM + Pixel 9 + CF Worker）という運用制約を前提とする。
- 目標要件（12/10 確定）：19〜24 時 JST に勝率妥協なしで 4〜5 件/夜の発火（1m＋5m 独立系統合算）。

### Phase 0（即時）：安全強化パッチ適用 ＋ データ基盤修復
1. **本パッチ（`2026-12-13-antigravity-worker-app-hardening.patch`）の適用**：Worker 二重フェッチ解消・`exp_` 抑止修正・JST 日跨ぎ修正・App スレッド/ライフサイクル修正・`holdout.py` 予算バグ修正。
2. **先物 metrics 因果修復（`@data-fixer` 成果物）＋ Pre-OOS/GA 探索導入（`@preoos-dev` 成果物）**：日次 klines 照合による `create_time` 因果自動正規化（+2 分 API 遅延バッファ）、BTC 建て OI 追加、Pre-OOS（1〜6 月学習 / 1 日 Embargo / 7〜8 月事前検証）＋ 決定的グリッド/GA 探索の稼働、`proposer.py` L175 修正。
3. **トレードオフ**：`discovery_202601_08.json` / `holdout_202609_12.json` / `manifest.json` の再構築と過去 metrics ルールの無効化マークに 1 回の運用コストが掛かるが、未来リーク再発とホールドアウト予算浪費を完全に封じられる。

### Phase 1（1〜2 週間）：因果データ ＆ OHLCV ファースト vs 先物メトリクス二層アーキテクチャ
- **方針**：特徴量・ルール系統を **Layer 1（OHLCV 完結・Worker 即時実行可能）** と **Layer 2（先物フロー補助・日本リージョン収集前提）** に明確分離する。
  - **Layer 1（最優先）**：Coinbase / Binance 現物 1m OHLCV のみから因果計算できる特徴量（`ret1m_z60`, `body_ratio`, `wick_asym`, `vol_rel20`, `vwap_z20`, `parkinson_ratio`, `bb_z20`, `vol_ratio`, `regime_id`）で、特に 5m 対称平均回帰・ブレイクアウト系を GA＋Pre-OOS で探索する。Cloudflare HTTP 451 や 86 秒遅延の影響を一切受けず、現行 Worker に即デプロイ可能。
  - **Layer 2（条件付き）**：先物指標は遅延 >86 秒の `/futures/data/*` を廃止し、ライブ実行時は日本 IP（Android または将来常駐 PC/日本中継）から **`fapi/v1/klines`（直近 5 本合算・遅延 0 秒）＋ `fapi/v1/openInterest`（BTC 建て・遅延 ~5 秒）** で取得する設計に統一。データ欠損/遅延 >60 秒時は自動で Layer 1 へ縮退するフェイルセーフを必須化。
- **トレードオフ**：Layer 1 優先により発見候補の上限エッジは先物込みより控えめになる可能性があるが、ライブ再現性 100%・追加インフラコスト 0 円で最短の本番投入が可能になる。

### Phase 2（2〜4 週間）：Walk-Forward モデル再校正・再学習トラック（現行 v4.0 固定重みと並走）
- **前提**：現行 `W_1M/W_5M` は v4.0 以来固定されており、MID レジームでの弱さ（46% 台）や市場ボラ構造変化への追従ができない一方、いきなり本番重みを差し替えると過去比較性と過学習耐性を失う。
- **2 段階トラック設計（発見窓 2026-01〜08 のみ使用、ホールドアウト厳禁）**：
  - **Step 2A（低リスク先遣：再校正のみ）**：既存の生ロジット `z1, z5` に対し、発見窓内 Purged Walk-Forward（例：3 ヶ月学習 → 1 日 Embargo → 1 ヶ月検証のローリング）で **レジーム別 Temperature Scaling（`T_LOW, T_MID, T_HIGH`）または Platt Scaling** のみを最適化し、**Brier Score / LogLoss / ECE（Expected Calibration Error）** を現行 `T=1.15/2.00` と比較する。パラメータ数が 3〜6 個と極小なため過学習リスクが最小。
  - **Step 2B（本格並走：L2 ロジスティック回帰の再学習）**：
    - 特徴量：厳密因果 OHLCV 10〜12 特徴量（現行 9 特徴量＋`ret1m_z60`, `vwap_z20`, `parkinson_ratio` 等、`cumsum` でなく二パス計算で桁落ち排除）。
    - モデル：強正則化 L2 ロジスティック回帰（`C ∈ {0.01, 0.03, 0.1}`）を全天候版・レジーム別版で Purged Walk-Forward 学習。
    - 評価ゲート：Brier Score・LogLoss・高確信上位 5% バケットの実測勝率・Jaccard 独立性の 4 指標で現行 v4.0 を安定超過した場合のみ、別系統モデル（`model1m_v5` / `model5m_v5`）として探索・ホールドアウト評価へ昇格。
- **トレードオフ**：Step 2A→2B の段階並走は設計・検証工数が増えるが、現行 v4.0 の安定実績を壊さず、かつ「確率のキャリブレーション改善」と「特徴量重み更新」の寄与を分離検証できる。

### Phase 3（3〜5 週間）：フィード統一（案D）＆ KV 1 時間サマリー（24 書込/日）
- **フィード統一（案D）の具体設計**：
  1. **前提検証（先行タスク）**：直近 30 日間で「確定足同士」の Coinbase vs Binance 発火一致率・勝率差を定量測定。
  2. **Worker 確定足厳密化**：`fetchCandles300()` で `cd.t + 60000 <= now` の確定足のみを抽出し、301 本取得して `prevPred1m` も完全 300 本窓に揃える。
  3. **アプリ表示の単一ソース化**：アプリは価格ティッカー表示のみ Binance WS（即時性維持）を残し、**00 秒確定判定・Tier・クールダウン状態は Worker `/api`（または軽量 `/state` エンドポイント、キャッシュ 5 秒）を正とするハイブリッド案D**。
     - Worker 障害時のみローカル `ModelEngine` へフォールバック表示（オフライン耐性・即時性と判定一致の両立）。
  4. **認証・クールダウン統一**：Worker とアプリに共有トークン `INGEST_TOKEN` を同時導入し、クールダウンを検証プロトコルと同一の **方向非依存 `e+4`（1m＝240s、実装上は分インデックス差 `>= 4` でジッタ排除）／`e+6`（5m＝360s）** に統一。
- **KV 1 時間サマリー（24 writes/日）**：
  - 現行の `shadow_` 300 秒間引きは「夜間未遂プールの正確な件数計測」を歪める一方、全件都度書込は KV 無料枠 1,000/日 を超過する。
  - **設計**：`runCronCheck` のインメモリではなく（Worker はステートレスなため毎分インスタンスが入れ替わり得る点に注意！）、**軽量解決案として `hourly_YYYY-MM-DD` 単一キー**に対し、(a) `shadow_` 配列への追記は現行の 300 秒間引きを維持してサンプル勝率を追跡しつつ、(b) 理由別カウントだけは 15 分または 1 時間バッチではなく、**`appendDailyKV` 内で既存 `shadow_` 書込時に同キーへカウント辞書を相乗り更新する**か、あるいは「100% 無欠損カウントが必須」なら **Cloudflare Durable Objects（SQLite バックエンド無料枠：100,000 req/日・5M row writes/日）または常駐 PC 導入時に SQLite へ完全移行**する。
  - ※ **重要訂正（Worker ステートレス制約）**：12/10 受領メモの「毎時 00 分に直近 1 時間分を 1 キー追記（24 回/日）」は、**CF Worker のメモリに 60 分間カウンタを保持できない（isolate が数分で回収される）**ため、Worker 単体で 1 時間分を無欠損バッファリングするには Durable Objects か D1 が必要である。KV のみで 24 回/日に収めるには、毎分カウント更新は不可（それ自体が 1,440 writes/日になる）であり、「毎時 00 分に当日 `shadow_` / `log_` / `baseline_` / `exp_` を集計して日次サマリーキーへ 1 回書く（＝間引き後の集計キャッシュ）」と割り切るか、D1（無料枠 100,000 writes/日）へログ保存先自体を移行するのが現実解である。
- **トレードオフ**：ハイブリッド案Dは Worker 応答遅延（~100〜300ms）が 00 秒判定に加わるが、アプリ＋7 秒アンカーの許容範囲内であり、二重基準バグを根本撲滅できる。また KV → Cloudflare D1（無料 100,000 row writes/日）への移行は `wrangler.toml` のバインディング追加が必要だが、**KV 1,000 writes/日 制約を 100 倍緩和し間引きロジック自体を全廃できる**（最有力の中期解）。

### Phase 4（王者合格後）：Android アプリ v4.19 マルチ Tier / マルチ時間軸ラッチ ＆ 通知 UX
1. **マルチ Tier・マルチ時間軸ラッチの分離（P0 飢餓の根本解消）**：
   - 構造を `LatchState latch1mBase`、`LatchState latch1mGold`（または「`BASELINE` 稼働中でも上位 Tier `GOLD_SUSTAINED` が成立したら即座にアップグレード上書き＋強バイブ発火し、旧 BASELINE はバックグラウンド仮想決済へ退避」）、および独立の **`LatchState latch5m`**（`+7s → +307s` ローリング決済＋CSV/ingest 記録対応）へ分離。
   - 異時間軸（1m と 5m）は独立クールダウンとし、1m 未決済中に逆方向 5m が成立した場合のみ警告バッジを表示。
2. **通知 UX の出し分け（19〜24 時 JST 4〜5 件目標への適合）**：
   - **Tier A（GOLD_SUSTAINED / ホールドアウト合格レジーム王者・65%+）**：強バイブ（3 連長）＋スロット演出＋ローカル高優先度通知（既宣言 `POST_NOTIFICATIONS` を活用）＋金色バッジ。
   - **Tier B（BASELINE・主役高頻度枠）**：短バイブ（2 連短）＋銀/スレート系カード配色（PiP でも金色と一目で区別可能にする）。
   - `SettingsActivity` から死蔵 3 コントロール（`KEY_SOUND`, `KEY_MTF_BOOST`, 固定下限 `KEY_THRESHOLD`）を廃止または実効機能（例：Tier B 通知 ON/OFF）へ置換。
3. **ストレージ・スレッド基盤の刷新**：
   - `SharedPreferences` の 2,000 行 CSV 文字列を内部ストレージ追記ファイル（`filesDir/*.csv`）へ移行し、メインスレッド XML シリアライズを解消。
   - ネットワーク送信（`/ingest`・`/heartbeat`）を単一 `ExecutorService` へ集約。
- **トレードオフ**：マルチ状態管理により `MainActivity` の状態遷移テスト項目が増えるが、`BASELINE` による `GOLD` 飢餓という致命的機会損失を完全に解消し、将来の 5m 王者・レジーム王者の並走受け皿が完成する。

---

## 5. 安全強化パッチの内容 ＆ 検証結果

対象ファイル：`replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch`（UTF-8 LF、6 ファイル、+319 / -150 行）。

### 5.1 修正一覧（すべて本番予測ルール・重み・しきい値・深夜休止に一切影響しない安全修正）
1. `projects/sakiyomi-src/worker.js`：
   - `evaluateWithCandles()` 導入により `runCronCheck` の重複 `fetchCandles300()` を撤去（外部 HTTP 通信 50% 削減・判定/決済スナップショット一致）。
   - `runCronCheck` の未使用 `isAppAlive()` 呼び出しを撤去（1,440 KV reads/日削減）。
   - `lastEntryEpochMs(env, prefix, dir, tf)` を `d=0..1`（JST 00:00 跨ぎ対応）＋ `tf` フィルタ対応化し、`recordExperimentalShadow` L608 で `"1m"` を指定（`EXP_5M_GOLD`/`EXP_C5` による 1m 実験ログ抑止バグ修正）。`lastRuleEpochMs` も当日ヒット時ショートサーキット化。
   - `/ingest` の入力検証（`dir` / `tf` / 有限数値 / `won` boolean / CSV 破壊文字サニタイズ）および `appendDailyKV` の `entry.epochMs` 基準 JST 日付キー化。
   - `resolvePendingLogs` の `item.price` 有限数値ガードおよび `targetOpen + 60000 <= now` 未確定足ガード追加。
   - Kraken フォールバックの `< 65` 本ガード追加。
   - `renderHtml` の `v4.13` 固定文言を動的 `VERSION` 化し HTML エスケープ追加、先頭コメント更新。
2. `projects/sakiyomi-src/app/src/app/muse/sakiyomi/MainActivity.java`：
   - `onCandlesUpdated()` の `latestCandles` / `latestSource` 代入を `uiHandler.post(...)` 内に移しデータ競合を解消。
   - `onDestroy()` を追加し PiP 破棄時の `BinanceClient` / `uiHandler` / `SlotEffectView` リークを防止。
   - `hmsFmt` に `Asia/Tokyo` タイムゾーンを明示設定。
   - `winningNow`（L1056）を `diff > 0` に修正し同値負け（A-01）と一致。
   - `postIngestLog` の JSON 文字列エスケープと `OutputStream` クローズを追加。
3. `projects/sakiyomi-src/app/src/app/muse/sakiyomi/SettingsActivity.java`：
   - タイトルの `"v4.2 チャンス拡張"` を動的バージョン表示（フォールバック `4.18.1`）へ修正、死蔵設定・旧 `55.5%` 文言を現行仕様に即した表記へ更新（Preference キー・保存値不変）。
   - API 30+ のシステムバー外観設定（`WindowInsetsController`）を `MainActivity` と統一。
4. `projects/sakiyomi-src/app/src/app/muse/sakiyomi/BinanceClient.java`：
   - `AtomicInteger sessionGen` ＋ `synchronized start/stop` ＋ `volatile activeSocket` で急速再起動時の二重スレッド・ソケット競合を防止。
   - `backoffMs = 1500` リセットを WS 実データ受信成功時のみに限定し、WS 障害時の 1.5 秒 REST 連打バグを修正。
   - `handleKlineMessage` で `openTime > last.openTimeMs + 60000L` の欠損足ギャップを検知しクリーン再同期へ遷移。
   - WS 接続に 10 秒 TCP タイムアウト＋`HttpsURLConnection.getDefaultHostnameVerifier()` TLS ホスト名検証を追加、`httpGet` の非 2xx 時 `disconnect()` 漏れを修正。
5. `projects/sakiyomi-src/app/src/app/muse/sakiyomi/SlotEffectView.java`：
   - `onDetachedFromWindow()` で `skip()` 実行＋リスナ全解除によるアニメーターリーク防止。
   - `onDraw()` 内の毎フレーム `new LinearGradient` 生成をキャッシュ化（描画結果同一）。
6. `projects/sakiyomi-src/discovery-loop/holdout.py`：
   - `check_eligible()` の `TOTAL_CAP` 判定を `kind == "query"` のみカウントするよう修正（`gate7s` による予算消費バグ修正）。
   - `run_gate()` の 1 秒足取得日リストに `entry_t` / `exit_t` の UTC 日付を含め日跨ぎ欠落を修正。
   - 全 `open()` / `ZipFile` を `with` コンテキストマネージャ化し `ResourceWarning` を解消。

### 5.2 独立実行・検証結果（すべて一時コピーで実施、本番ソース未編集）
- **`git apply --check`**（`D:\agy-workspace\muse-gemini-share` 対象）：**PASS**（exit code 0、6 ファイル全ハンク正常適用可能）。
- **Worker JS 構文＆機能テスト**（Node.js `v18.12.1`）：
  - `node --check`：**PASS**（exit code 0）。
  - モック KV＋モック fetch ユニットテスト：**PASS**（1 Cron で `fetchCandles300` がちょうど 1 回のみ呼ばれること、`/ingest` 不正 `dir` が HTTP 400、CSV 破壊文字サニタイズ、`/view` に `v4.17.4` 表示・`v4.13` 消失を確認）。
- **Android Java コンパイル検証**（JDK `17.0.21.1` ＋ Android SDK 36 `android.jar`、`-source 11 -target 11 -encoding UTF-8`）：**PASS**（exit code 0、全 5 クラスエラーなし）。
- **Python 構文＆機能テスト**（Python `3.14.5`、`-W error`）：
  - `py_compile`：**PASS**（exit code 0、警告ゼロ）。
  - `holdout.py` 予算テスト：**PASS**（19 `query` + 5 `gate7s` で `eligible (total 19/20)`、20 `query` で `total budget exhausted`、`-W error` 下で `ResourceWarning` ゼロ）。
- **3 実装パリティ検算**（300 本合成データ）：`Python vs Java max diff = 3.55e-10`、`Java(2dp) vs JS = 0.000`。

### 5.3 適用時の注意（Muse 側運用手順）
1. `git apply replies/sakiyomi/2026-12-13-antigravity-worker-app-hardening.patch` で一括適用可能。
2. **`holdout.py` ハンクを適用する場合**：`discovery-loop/manifest.json` の `holdout.py` ハッシュ更新が必要（未更新のまま `scorer.py` を起動すると `HASH MISMATCH` で停止する）。`worker.js` と `app/` のみ先行適用したい場合は `git apply --exclude=projects/sakiyomi-src/discovery-loop/holdout.py ...` で安全に分離適用できる。
3. **`worker.js` デプロイ前**：15 行目の `NTFY_TOPIC` プレースホルダー（`"YOUR_NTFY_TOPIC_HERE"`）は未変更のため、既存の秘密トピック差し替え手順をそのまま維持すること。

---

## 6. 未確認事項（Unverified Points）
- 実運用 Cloudflare KV における直近 7 日間の実書き込み回数（本レポートの 330〜935 writes/日はコード定数と仮定発火頻度からの検算値であり、Cloudflare ダッシュボード実測値は未閲覧）。
- 実運用 Cloudflare Cron の秒単位トリガ時刻分布（`:00` vs `:01〜:05`）および Coinbase API がその瞬間に形成中足を返す実確率（コード上ドロップしていないことは確定だが、実測発生率は未計測）。
- 直近 30 日間の「確定足統一済み」Coinbase vs Binance の発火一致率・勝率差（Phase 3 着手前の先行計測タスク）。
- Android 実機（Pixel 9）上での実機ビルド・PiP 動作確認（JDK 17 + Android SDK 36 での `javac` コンパイル成功までは検証済み、APK 署名・実機起動は未実施）。
