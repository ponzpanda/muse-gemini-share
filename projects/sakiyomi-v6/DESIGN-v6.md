# サキヨミ v6 全体設計書（サーバー判定一本化 ＋ 薄型Androidアプリ刷新）

- **作成日**: 2026-12-23
- **ステータス**: 設計・UIモック段階（Muse検算待ち／本番デプロイ・実機書込み未実施）
- **対象範囲**: D588/V サーバー判定基盤、通知経路、薄型Androidクライアント、並行検証〜Worker廃止計画

---

## 0. 前提・制約・事実整理

### 0.1 絶対制約（ユーザー決定 2026-12-23）
1. **本番発火ロジック凍結**: 1m（9特徴量）／5m（7特徴量）のモデル重み・標準化係数・温度スケーリング（`T=1.15 / 2.00`）・300本窓・発火しきい値・非出尽くし条件・クールダウン（180s）は一切変更しない。
2. **ホールドアウト温存**: 残 6/20 のホールドアウト参照は禁止（Tier S 1秒データ本検証まで温存）。
3. **極力シンプル**: サーバー部品数を最小に抑え、アプリは1画面中心・最小設定とする。装飾・多機能化・設定増殖を禁止する。
4. **安全運用**: コレクター切替判定（12/24 16:35 / 12/25 16:28）を壊さない。並行稼働 → 定量検証 → 切替の順を守り、いきなり本番停止しない。秘密情報（ntfyトピック、トークン等）は成果物・コードに一切書かない。

### 0.2 確認済み事実・推論・未確認事項の分離
| 区分 | 内容 |
| :--- | :--- |
| **確認済み事実** | ・Worker v4.17.5 (`worker.js`) とアプリ v4.19.0 (`ModelEngine.java`) のモデル係数（`MU/SD/W/B`, 窓300本, `T=1.15/2.00`）は完全一致。<br>・決済の同値扱いは両者とも「同値負け（strict inequality: `exit > anchor` / `exit < anchor`）」で一致（v4.17.1修正済み）。<br>・v5設計 (`DESIGN.md`) で `iscorer.py`（`IScorer`契約、`p_up/p_down/p_tie`明示）と `signal_events.py`（append-only SQLite台帳、ハッシュチェーン、ドリフト検知 `|gap|>5pt, n>=30`）が記録層として定義済み。<br>・Worker記録ベースライン実測: **68.6% (n=188)**、Exp-C1天井: **10件/日 57.58%**。<br>・D588では1秒コレクターが欠落ゼロ級（99.979%、ゴールデン帯100%）で並行稼働中、`shadow-cvd` が6時間毎staging実行、`ops.sqlite3`＋systemd timer運用。 |
| **推論（設計判断の根拠）** | ・アプリ側（Binance WS）とWorker側（Coinbase→Kraken）の二重判定が、判定ズレ・端末スリープ欠落・保守二重化の根本原因である。<br>・D588は常時稼働で1秒データも保持しているため、推論・台帳・決済解決をD588へ一本化すれば、Cloudflare KVの書き込み制限（1,000 writes/日）やWorkerのCronジッターを排除できる。 |
| **未確認事項（実装前確認要）** | ・D588の1秒コレクターが取得している取引所（BinanceかCoinbaseか両方か）とテーブル構造。<br>・外出先からD588への読み取りアクセス手段として、既存のTailscaleまたはVサーバー（リバースプロキシ）が利用可能か。<br>・ユーザー実トレードの約定参照価格（どの取引所の価格に最も近いか）。 |

---

## 1. 「現状最高峰の予測システム」の内訳（正直な分離）

誇張を排し、検証済みの強みをサーバー基盤で取りこぼしなく活かす構成とする。

| 区分 | 構成要素 | 扱い・根拠 |
| :--- | :--- | :--- |
| **A. 検証済み（本番発火・通知に活かす）** | ・1m(9特徴)/5m(7特徴) 凍結L2モデル + ボラレジーム温度スケーリング<br>・**BASELINE（主役Tier）**: `1m>=56.0% & 5m>=53.0% & 同方向 & 非出尽くし`（Worker記録 68.6%, n=188）<br>・**GOLD_SUSTAINED（上位Tier）**: `1m>=57.5% & 5m>=54.0% & 同方向 & 非出尽くし & sustained2m`（前足同方向>=55.0%）<br>・マルチTierラッチ分離（GOLD優先・BASELINE独立CD・GOLD稼働/CD中はBASELINE抑制）<br>・厳密な同値負け決済 + `signal_events` append-only台帳 + ドリフト検知 | 本番の通知・UI表示に直結。サーバー一本化により「取りこぼしゼロ」「二重判定ゼロ」「端末スリープ無関係」を実現する。 |
| **B. Shadow / 実験枠（並走のみ・通知しない）** | ・既存1m EXP枠 6本（`EXP_GOLD`, `EXP_LOWVOL57`, `EXP_SUSTAINED`, `EXP_C4`, `EXP_C1`, `EXP_C2`、180s CD）<br>・既存5m EXP枠 2本（`EXP_C5`, `EXP_5M_GOLD`、360s CD）<br>・見送りshadow（`no_mtf_agree`, `exhausted`, `not_sustained`, `below_gold`, `cooldown`）<br>・`shadow-cvd`（CVD逆張り、現在 n=17）<br>・Tier S 1秒足マイクロストラクチャ特徴量蓄積（本検証30-40日待ち） | すべて `priority: SILENT_LOG` として `signal_events`（または専用shadowビュー）に自動記録・自動決済。本番通知・メイン表示には一切混ぜない。 |
| **C. 未検証（入れない・昇格は3ゲート必須）** | ・モデル重み再学習 / しきい値変更<br>・CVD逆張りやTier S特徴量の本番発火投入<br>・ホールドアウト参照（残6/20）<br>・自動プロポーザによるルール自動変更 | **昇格3ゲート**: (1) 発見窓OOS再現、(2) 実稼働shadowでの十分サンプル＋ドリフトなし、(3) ユーザー明示承認＋ホールドアウト1回消費の厳格検証、をすべて通過しない限り本番に入れない。 |

---

## 2. 全体アーキテクチャ（部品数最小構成）

```
[取引所API / D588 1秒コレクター]
        │ (読み取り専用・既存コレクター無改変)
        ▼
┌────────────────────────────────────────────────────────┐
│ D588: sakiyomi-engine (単一Pythonデーモン + systemd)   │
│  1. CandleFeeder (1m確定足300本管理・欠落検知)         │
│  2. IScorer / BaselineAdapter (凍結1m/5m推論)          │
│  3. MultiTierLatch & Cooldown Manager (正本状態)       │
│  4. Shadow/EXP Runner + shadow-cvd連携                 │
│  5. Settlement Resolver (00s確定 + 7s実戦遅延)         │
│  6. signal_events.sqlite3 (append-only 正本台帳)       │
│  7. Minimal HTTP API (GET /v6/state, /v6/health)       │
│  8. Notifier (ntfy push, 深夜00-07 JST通知のみ抑止)    │
└───────────────┬──────────────────────────┬─────────────┘
                │ Push (LAN外OK)           │ Pull (起動時/通知タップ時)
                ▼                          ▼
        [ntfy サーバー]          [Tailscale or V最小プロキシ]
                │                          │
                └──────────┬───────────────┘
                           ▼
        [薄型 Android アプリ v6 (表示・振動・PiP専用)]
```

### 部品数とトレードオフ
- **採用**: D588上の単一Pythonサービス（`sakiyomi-engine.service`）＋SQLite（`signal_events.sqlite3`）＋ntfy＋薄型Androidアプリ。
- **不採用**: Redis / Kafka / マイクロサービス分割 / Webフロントエンド（ブラウザ側廃止決定）。
- **トレードオフ**: 単一プロセスに集約するため障害点は1箇所になるが、部品数最小でデバッグ・復旧が圧倒的に容易。障害は `systemd Watchdog` ＋外部死活監視（第7章）でカバーする。

---

## 3. 判定一本化とデータソース選定

### 3.1 アプリ（Binance）と Worker（Coinbase）の差の扱い
現行では「Worker = Coinbase（フォールバックKraken）」「アプリ = Binance WS」とデータソースが分裂しており、微細な価格差・スプレッド差・確定足終値差が境界付近（56.0% / 57.5%付近）で判定不一致を生んでいた。

### 3.2 データソース選定方針
- **第一推奨（連続性優先）: Coinbase BTC-USD 1m確定足を判定正本とし、Kraken XBTUSDを自動フォールバックとする**。
  - **理由**: 検証済みの実測ベースライン **68.6% (n=188)** が Worker（Coinbase）で記録された実績であり、モデル重み・しきい値凍結の前提で最も再現性が高い。
  - **Binanceとの差の扱い**: D588の1秒コレクターがBinance由来である場合、本番判定はCoinbase 1m確定足で行いつつ、同一時刻のBinance 1m足によるスコアを `shadow_binance_parity` として並走記録し、両取引所の乖離を定量把握する。
- **代替案（D588 1秒コレクターが既にCoinbaseまたはユーザー実約定がBinance基準の場合）**:
  - もしD588 1秒コレクターのソースがCoinbaseであれば、コレクター出力から1m足を合成（またはCoinbase REST併用）でき最も美しい。
  - もしBinanceを正本へ切り替えたい場合は、いきなり本番正本をBinanceに変えず、**並行検証期間（7日以上）で Coinbase vs Binance の勝率・発火一致率を比較した後に判断**する（ルール凍結原則に従う）。

| 案 | メリット | デメリット / トレードオフ |
| :--- | :--- | :--- |
| **案1: Coinbase正本（推奨）** | Worker実績（68.6%, n=188）と完全連続。並行検証でWorkerと直接1対1比較できる。 | D588コレクターがBinanceの場合、Coinbase RESTポーリング（毎分1回）が別途必要。 |
| **案2: Binance正本** | 流動性最大・既存アプリv4.19と一致。 | Worker実績との直接比較が崩れ、ルール凍結下で実質的な入力分布変更になるリスクがある。 |

---

## 4. `signal/2` 確定仕様

v5設計（`DESIGN.md`）の `signal/2` を正本とし、薄型Androidアプリが **一切の推論・Tier判定を行わずに描画できる** 最小限のフィールドを確定する。

### 4.1 単一イベントペイロード (`signal/2`)
```json
{
  "schema": "signal/2",
  "event_id": "20261223T143000Z_1m_GOLD_SUSTAINED_UP",
  "ts_utc": "2026-12-23T14:30:01Z",
  "expires_at_utc": "2026-12-23T14:31:07Z",
  "direction": "UP",
  "horizon_label": "1m",
  "confidence_pct": 58.12,
  "p_up": 0.5812,
  "p_down": 0.3488,
  "p_tie": 0.0700,
  "tier_label": "GOLD_SUSTAINED",
  "latch_group_id": "1m_GOLD",
  "latch_ttl_sec": 67,
  "anchor_lock_at_utc": "2026-12-23T14:30:08Z",
  "anchor_price": 94210.50,
  "anchor_locked": false,
  "priority": "HIGH",
  "model_tag": "frozen_v3.2_cb",
  "display_subtitle": "5m UP 55.4% / 持続2m"
}
```

### 4.2 フィールド定義（v5契約準拠）
- `confidence_pct`: `IScorer` 厳密定義（`= p_win * 100`、`max(p, 1-p)` のtie混入を避け、現行凍結モデルからの出力は `BaselineAdapter` 経由で `p_up / p_down / p_tie` を明示しつつ発火しきい値評価は凍結式と完全一致させる）。
- `tier_label`: `"GOLD_SUSTAINED"` | `"BASELINE"` | `"EXP_*"` | `"SHADOW_*"` | `"SHADOW_CVD"`。
- `latch_group_id`: `"1m_GOLD"` | `"1m_BASE"`（アプリはこのIDごとにラッチ枠を独立管理し、GOLD優先表示・BASE並行決済表示を行う）。
- `priority`:
  - `"HIGH"`: `GOLD_SUSTAINED`（強いバイブ＋高優先度ntfy通知）
  - `"NORMAL"`: `BASELINE`（2連バイブ＋通常優先度ntfy通知）
  - `"SILENT_LOG"`: EXP枠・shadow・深夜休止中の記録（通知なし、台帳のみ）

### 4.3 アプリ状態取得API (`GET /v6/state`)
アプリ起動時・通知タップ時・フォアグラウンド時のポーリング（2〜3秒間隔、またはSSE）で取得する最小JSON。
```json
{
  "schema": "state/1",
  "server_ts_utc": "2026-12-23T14:30:12Z",
  "status": "OK",
  "quiet_hours_jst": false,
  "source": "Coinbase",
  "live_price": 94225.00,
  "last_bar_utc": "2026-12-23T14:30:00Z",
  "active_latches": [ /* signal/2 配列: 最大2件 (1m_GOLD, 1m_BASE) */ ],
  "latest_eval": {
    "p1m_dir": "UP", "p1m_pct": 58.1,
    "p5m_dir": "UP", "p5m_pct": 55.4,
    "high_vol": false
  },
  "recent_settlements": [
    {
      "event_id": "...",
      "settled_at_jst": "23:25:07",
      "tier_label": "BASELINE",
      "direction": "DOWN",
      "anchor_price": 94310.00,
      "exit_price": 94280.00,
      "won": true
    }
  ],
  "today_stats": { "wins": 5, "losses": 2, "win_rate_pct": 71.4 },
  "health": {
    "collector_ok": true,
    "drift_alert": false,
    "last_heartbeat_age_sec": 1
  }
}
```

---

## 5. 台帳正本化・実験枠・`shadow-cvd` 接続・決済定義

### 5.1 `signal_events` 台帳を正本化
- v5 `signal_events.py` の **append-only SQLite台帳**（`UPDATE` / `DELETE` 禁止トリガー＋ハッシュチェーン）を唯一の正本（Single Source of Truth）とする。
- **追記専用での決済表現**: `UPDATE` が禁止されているため、発火レコード（`event_type = "SIGNAL"`）とは別に、決済確定時に **`event_type = "SETTLEMENT"`（`parent_event_id` 参照）を追記**する設計とする。
  - メリット: ハッシュチェーンの完全性を100%保ちつつ、未決済／決済済みをSQLビュー（`v_signal_outcomes`）で高速集計できる。
- **ドリフト検知**: 決済追記のたびに直近窓（`n >= 30`）で実績勝率と期待勝率の差 `|gap| > 5.0pt` をチェックし、超過時は `health.drift_alert = true` と運用通知（ntfy管理トピック）を発行する。

### 5.2 決済定義（現行との完全一致）
- **勝敗判定（同値負け）**:
  - `UP`: `exit_price > anchor_price` で `WIN`、それ以外（`exit_price <= anchor_price`）は `LOSS`。
  - `DOWN`: `exit_price < anchor_price` で `WIN`、それ以外（`exit_price >= anchor_price`）は `LOSS`。
- **2つの基準時刻を分離記録**:
  1. **正本基準（00s確定足）**: `anchor_00s = 発火確定足の終値` → `exit_00s = +60s（5m枠は+300s）後の確定足終値`。Worker v4.17.5 の W-01 修正後ロジックと完全一致し、過去のベースライン実績（68.6%, n=188）と直接比較可能。
  2. **実戦遅延基準（+7s参考）**: `anchor_7s = 発火7秒後の1秒足終値` → `exit_7s = +67s後の1秒足終値`。アプリ v4.19 の実エントリー遅延補正に相当。D588の1秒データが利用可能な場合に付帯記録する（データ欠落時は `null`）。
- **通知・UI上の決済表示**: ユーザー体感と一致させるため、UIの直近決済は正本（00s）を標準とし、実戦遅延（+7s）を切り替えずに一貫表示する（設定増殖を避けるため）。

### 5.3 実験枠と `shadow-cvd` 接続
- **既存EXP枠（8本）**: Workerの `recordExperimentalShadow()` と完全同一条件・クールダウン（1m系180s、5m系 `EXP_C5` / `EXP_5M_GOLD` は360s）を `sakiyomi-engine` 内で毎分評価し、`priority = "SILENT_LOG"` として `signal_events` へ記録・自動決済する。
- **`shadow-cvd` 接続**: 既存の6時間毎stagingジョブ（systemd timer）は壊さず維持する。ジョブの末尾（または読み取りアダプタ）から、`shadow-cvd` の判定レコードを `tier_label = "SHADOW_CVD"`, `priority = "SILENT_LOG"` として `signal_events` へ追記する単一インターフェース（CLIコマンド `sakiyomi-ledger append-shadow`）を用意する。
- **Tier S（1秒データ）**: コレクターの蓄積（30-40日）が完了するまで推論パイプラインには接続しない（`ops.sqlite3` への書き込み・切替判定に一切干渉しない）。

---

## 6. 外出先通知経路と秘密管理

### 6.1 通知経路（LAN外必須）
- **プッシュ通知**: **ntfy**（`ntfy.sh` またはVサーバー上のセルフホストntfy）を採用。
  - D588からアウトバウンドHTTPS POSTのみで送信できるため、自宅ルーターのポート開放が不要。
  - 通知ペイロードには `direction`, `tier_label`, `confidence_pct`, `anchor_price`, `event_id` を含め、Androidの **Click Action（ディープリンク `sakiyomi://signal?id=...`）** でタップ即アプリ起動・該当判定表示とする。
  - **深夜休止（00:00〜07:00 JST）**: サーバー側で通知送信のみ抑止し、評価・台帳記録・決済は24時間継続する（現行Workerと同一）。アプリ側にも「深夜休止」トグルを残し、ローカル振動・通知表示を制御可能にする。
- **アプリからの状態取得（LAN外）**:
  - **推奨案A: Tailscale（VPN）経由でD588のHTTP APIへ直結**
    - メリット: インターネット公開不要、TLS/認証がTailscale層で完結、構成部品が最小。
    - デメリット: スマホ側でTailscale常時ONが必要。
  - **代替案B: Vサーバーに最小リバースプロキシ（HTTPS + Bearerトークン）＋D588からトンネル**
    - メリット: スマホ側でVPN不要、外出先で誰でも即開ける。
    - デメリット: 公開エンドポイントの保守・トークン管理が増える。
  - **注意**: 通知受信（ntfy）自体はTailscale不要で確実に届くため、「外出先で即通知を受け、タップして開く」導線はどちらの案でも成立する。

### 6.2 秘密の扱い（厳守）
- ntfyトピック名（256bit以上のランダム文字列）、ntfy認証トークン、API Bearerトークン、エンドポイントURLは **コード・Git・設計書・成果物に一切記載しない**。
- **D588側**: `/etc/sakiyomi/secrets.env`（所有者 `ops:ops`, `chmod 600`）に格納し、systemdユニットの `EnvironmentFile=` でのみ読み込む。
- **Android側**: 初回セットアップ時にユーザーが手動入力（またはローカルQRスキャン）し、`EncryptedSharedPreferences` に保存。APKに埋め込まない。

---

## 7. サーバー障害検知・復旧・通知停止検知

サーバー一本化の最大の弱点である「サイレント停止（気づかないうちに判定も通知も止まっている）」を防ぐため、最小部品で3層の監視を組む。

| 監視項目 | 検知手段 | アラート / 自動復旧 |
| :--- | :--- | :--- |
| **1. プロセス死活** | systemd `Restart=always`, `RestartSec=5`, `WatchdogSec=90`（毎分ループ完了時に `sd_notify("WATCHDOG=1")`） | 90秒応答なしで自動再起動。5分以内に3回以上再起動したら `OnFailure=` ユニットからntfy運用アラート送信。 |
| **2. データ取得・コレクター異常** | 確定足の遅延 `now - last_bar_utc > 150s` または Coinbase→Kraken 両方失敗が2分連続 | `status = "DEGRADED"` に遷移し、アプリ上部に赤い「サーバー停止／データ遅延警告」を表示＋ntfy運用アラート（15分クールダウン）。 |
| **3. サーバー全体ダウン／通知経路断（デッドマン監視）** | **外部ハートビート監視**（Vサーバーのcron、または無料死活監視サービスのHealthchecks等へD588から5分毎にping）。 | 10分間ping途絶で外部側からntfy（または別経路メール）へ「D588停止疑い」を通知。さらにアプリ側も `server_ts_utc` が **180秒以上古い** 場合は自発的に「サーバー応答停止警告」を表示する。 |

---

## 8. 並行検証計画・切替／ロールバック・Worker廃止・過去ログ移行

### 8.1 コレクター切替判定の保護（最優先）
- **12/24 16:35 / 12/25 16:28** のコレクター切替判定が完了するまで、既存コレクターのsystemdユニット・DB・設定には一切触れない。
- v6エンジンは独立プロセス・独立DB（`signal_events.sqlite3`）として構築し、既存 `ops.sqlite3` への書き込みは行わない。

### 8.2 並行検証計画（Worker v4.17.5 vs D588 v6）
| 項目 | 仕様 |
| :--- | :--- |
| **比較対象** | 本番稼働中の Worker v4.17.5（Coinbase） vs D588 v6 エンジン（Coinbase、`ENABLE_NTFY=false` またはテスト用トピック） |
| **検証期間** | **7日間以上** かつ **BASELINE発火 n >= 100件**（両方満たすまで延長） |
| **合格基準（全項目必須）** | 1. **稼働・欠落率**: 1分評価サイクルの欠落率 **< 0.5%**（ゴールデン帯 0.0%）<br>2. **判定一致率**: Worker と D588 の `BASELINE` / `GOLD_SUSTAINED` 発火一致率 **>= 99.0%**（API取得秒の微差による境界値付近の不一致は原因ログ確認の上 1.0%未満まで許容）<br>3. **決済一致率**: 00s確定足基準の勝敗一致率 **100%**（同一バー参照のため）<br>4. **通知遅延**: 確定足クローズ（:00）からntfy到達まで **p95 <= 5秒**（目標3秒以内）<br>5. **台帳整合**: `signal_events` のハッシュチェーン検証エラー **0件**、意図しないクラッシュ **0件** |

### 8.3 切替・ロールバック手順
1. **切替（Go判定後）**:
   - D588の本番ntfy通知を有効化（`ENABLE_NTFY=true`）。
   - 薄型Androidアプリ v6 を端末へ導入（既存 v4.19 アプリは即アンインストールせず、通知をOFFにして7日間バックアップ待機）。
   - Worker v4.17.5 は `ENABLE_NTFY=false` のまま **7日間ログ記録専用で並走維持**。
2. **ロールバック（異常発生時、5分以内）**:
   - D588側で `ENABLE_NTFY=false` に変更してサービス停止（または再起動）。
   - スマホ側で旧アプリ v4.19 を起動（Binance WSローカル評価が即座に復帰可能）。
   - 原因調査と修正が完了するまで v6 は staging に戻す。

### 8.4 Worker廃止手順（切替後7日間の安定稼働確認後）
1. 切替後7日間、D588でゼロ障害・通知遅延基準内・台帳整合を確認。
2. Worker KV の全データ（`log_`, `baseline_`, `exp_`, `shadow_` 最大30日分）を `/logs`, `/baseline.csv`, `/exp.csv`, `/shadow.csv` からD588へ全量エクスポート・ハッシュ保存。
3. **ユーザー明示承認を取得**した上で、Cloudflare Worker の Cron Trigger を停止 → 3日間問題なければ Worker および KV を削除。

### 8.5 過去ログ移行の要否
- **結論: `signal_events` 正本台帳への直接インポートは行わない（不要かつ非推奨）。**
- **理由**: `signal_events` はハッシュチェーン付きappend-only台帳であり、過去KVログ（欠落項目や旧フォーマット混在、30日TTL）を遡及挿入すると監査証跡の純度が落ちる。
- **代替策**: Worker廃止前の全量エクスポート（CSV/JSON）をD588のアーカイブディレクトリ（`/srv/data/projects/sakiyomi/archive/worker_v4/`）および参照用テーブル `legacy_worker_logs` に読み取り専用で保存し、長期集計時のみUNIONビューで結合する。

---

## 9. 薄型Androidアプリ v6 のUI/UX設計方針

現行 v4.19 の良い点（**マルチTierラッチ分離**、**設定保持**、**深夜休止**、**ゴールデン帯での視認性**）を残しつつ、ローカル推論・派手なスロット演出・過剰な設定項目を削ぎ落とす。

### 9.1 画面構成（1画面中心＋最小設定シート）
1. **最上部ステータスバー（稼働状態が一目で分かる）**:
   - 左: サーバー稼働ドット（緑: 稼働中 / 黄: 遅延・深夜休止 / 赤: サーバー停止警告）＋接続元＋最終更新秒前
   - 右: 本日戦績（例: `5勝2敗 71%`）＋設定アイコン（⚙）
2. **メイン判定カード（ヒーロー領域・画面の主役）**:
   - **待機時**: 落ち着いたダークトーンで「待機中（次の00秒確定待ち）」＋現在の1m/5m参考値のみ静かに表示。
   - **BASELINE発火時（主役Tier）**: 明確なシアンブルー基調。`↑ UP` / `↓ DOWN` と確信度（例 `56.4%`）、ラッチ残り秒数（例 `残 52s`）、確定基準価格と現在価格差（有利/不利）を一目で表示。
   - **GOLD_SUSTAINED発火時（上位Tier）**: 明確なゴールド基調。強いコントラストで即判別。BASELINEが裏で並行決済中の場合はカード下部に1行のサブピル（`並行決済中: BASE UP 残24s`）のみ表示し、マルチTierラッチ分離を維持する。
   - **サーバー停止警告／深夜休止時**: 判定カードの代わりに明確な警告バナー（赤）または休止バナー（静かな藍）を表示し、古い判定を誤認させない。
3. **直近決済リスト（最新3〜5件）**:
   - 時刻（JST）、Tierバッジ（`GOLD` / `BASE`）、方向（`UP` / `DOWN`）、基準→決済価格、結果（`○ WIN` / `× LOSS`）を1行1件でコンパクトに表示。
4. **最小設定（ボトムシートまたは1画面）**:
   - 削除するもの: しきい値変更、MTFブースト切替、対象枠変更、遅延秒数変更、大当たり演出テスト、ローカルCSV共有（すべてサーバー側が正本）。
   - 残すもの（最小4項目）:
     1. バイブレーション ON/OFF
     2. 深夜休止（00:00〜07:00 JST 通知停止）ON/OFF
     3. 自動PiP（小窓化）ON/OFF
     4. サーバー接続設定（URL / トークン設定・接続テストのみ）

### 9.2 通知タップ導線
- ntfy通知をタップ → ディープリンクでアプリが即起動 → 冒頭で `/v6/state` をフェッチ → **0.5秒以内に「今どのTierが、どちら向きで、あと何秒か」が画面中央に大きく表示される**。
