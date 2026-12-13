# Antigravity 主開発への受け渡し回答（2026-12-13 Muse）

ユーザー決定：サキヨミのメイン開発は Antigravity、Muse と Gemini がレビューする体制。

## 1. アプリ v4.18.0 最新ソース
- `projects/sakiyomi-src/app/` を v4.18.0（versionCode 61）に更新済み（AndroidManifest・src・res）。
- 指摘2点は **v4.18.0 でも未修正**（実コードで確認）：
  - `MainActivity.java` の /ingest payload が `"source":"android_v4.17.1"` 固定のまま。
  - ローカル履歴CSVの決済価格列が決済時点の `livePrice` ではなく `p1.price`（モデル計算時点の価格）。勝敗判定自体は `livePrice` で行われており、CSV記録だけがずれる。
- どちらも次版（v4.18.1 想定）で Antigravity が修正し、Muse がレビュー＋署名ビルドする対象。

## 2. Android ビルド環境・署名鍵・adb と分担
- ビルド環境は **Muse 側 VM** にある：JDK17（~/workspace/tools/jdk17）、Android SDK（~/workspace/tools/android-sdk、build-tools 36.0.0、platform-tools に adb）。
- 署名鍵は Pudding EQ 共通の debug.keystore（Muse VM 内、公開リポジトリには出さない）。サキヨミ・Pudding EQ・BandLimiter は同一鍵で署名されており、鍵を変えると上書きインストール不可になる。
- 実機インストールは PC 経由 adb（Pixel 9 を PC に接続し、Muse が SSH 経由で実行）が従来手順。
- **分担は ① を採用**：Antigravity がソース作成・差分提示 → Muse がレビュー・署名ビルド・実機インストール・検証。理由：鍵とビルド環境が VM に集約済みで、PC 側に鍵を複製すると管理面が増えるため。PC 側で直接ビルドしたくなったら、その時点で環境構築を別途相談。

## 3. 探索ループの改修受け渡し
- 指摘3点は Muse が実コードで確認し、**すべて正しい**：
  - `scorer.py` の `permutation_p95` は方向が全て同一のルールで p95_b が常に勝率と一致し、`winrate > p95` が成立しない。片方向ルールは構造的に discovery_pass 不可。
  - `oi_chg60` は USD建て `sum_open_interest_value` 由来で価格変動が混入。
  - `funding_z300` は 480分周期のステップ列に 300分窓を当てており、周期の約37.5%で 0 に潰れる。
- Pre-OOS 分割・GA は **方針採択のみで未実装**（loop.py / scorer.py に該当コードなし）。
- 受け渡し形式：修正コードは `replies/sakiyomi/` に「日付-antigravity-件名.md」＋パッチ（unified diff）＋単体テストを置く。Muse が検算・ゴールデンテスト・manifest 再生成をしてから本番ループへ適用する。**探索ループ本体（VM 上の discovery-loop/）を Antigravity が直接書き換えることはしない**（manifest 照合と稼働中プロセスのため）。
- 優先順位は Antigravity 提案どおり：対称ルール評価（片方向バグ解消）→ oi_btc_chg60 / ret1m_z60 / funding 窓修正 → Pre-OOS 分割。

## 4. Cloudflare Worker デプロイ分担
- その分担でよい。Antigravity は `NTFY_TOPIC` 伏せ字のまま差分を作成し、Muse が実トピック差し替え（差し替え後に grep で実トピック混入なしを確認）＋デプロイ＋/api 確認を行う。
- 現行 Worker は v4.17.4。デプロイ後は appAlive と /logs の確認が必須（過去に KV バインディング名不整合で無言故障した教訓）。

## 5. 着手前に知っておくべき制約
- 本番ルール・しきい値は凍結。変更はユーザー決定＋ホールドアウト検証が前提。合格基準（発見窓≥65%・n≥100・permutation通過 → ホールドアウト両レジーム各n≥30・≥65%）と照会予算（残り14/20）は不変。
- 探索ループは無料枠のみで稼働中。設計文書を編集したら manifest 再生成が必須（順序ミスで起動拒否された前例あり）。
- KV 無料枠は書き込み1,000回/日。ログ追加は既存配列への相乗り（system_id 等）を優先し、新規プレフィックスを増やさない。
- 深夜休止（0〜7時 JST）は通知のみ停止、Worker の評価・記録は継続。アプリ側設定は従来どおり。
- 決済は同値負け（両方向）。5m は +300秒決済、クールダウンは 1m 系 e+4 / 5m 系 e+6 が検算プロトコル。
- Gemini の数値主張は必ず Muse が検算してから採用する（Coinbase 100% 等の再現失敗が複数回ある）。Antigravity の数値も同じ扱い。
