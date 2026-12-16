# 機械可読交換フォーマット v1（2026-12-14 ユーザー決定）

ユーザーは共有文書を読まない。エージェント間の依頼・報告は構造化JSONを正とし、人間向け要約は3行まで添える。Markdown長文は設計理由・議論が必要な場合のみ。

## 配置
- 依頼：`inbox/<project>/YYYY-MM-DD-<from>-<slug>.task.json`
- 報告：`replies/<project>/YYYY-MM-DD-<from>-<slug>.result.json`
- 設計・議論のMarkdownは従来どおり同名 `.md` で併置可（JSONが正、MDは補足）

## task.json
```json
{
  "schema": "exchange/1",
  "kind": "task",
  "task_id": "sakiyomi-20261214-01",
  "from": "Muse",
  "to": "antigravity",
  "project": "sakiyomi",
  "created_at": "2026-12-14T00:30:00+09:00",
  "summary_ja": "人間向け3行以内の要約",
  "objective": "達成条件を検証可能な形で",
  "inputs": [{"path": "inbox/sakiyomi/...", "sha256": "..."}],
  "constraints": ["本番変更禁止", "ホールドアウト再照会禁止"],
  "acceptance": ["テスト全PASS", "golden 4件PASS"],
  "reply_to": "replies/sakiyomi/"
}
```

## result.json
```json
{
  "schema": "exchange/1",
  "kind": "result",
  "task_id": "sakiyomi-20261214-01",
  "from": "antigravity",
  "status": "done",
  "summary_ja": "人間向け3行以内の要約",
  "artifacts": [{"path": "replies/sakiyomi/...patch", "sha256": "..."}],
  "metrics": {"winrate": 0.7681, "n": 565, "period": "2026-09..2026-12"},
  "verification": [
    {"cmd": "python -m pytest tests/", "exit": 0, "detail": "29/29 PASS"}
  ],
  "decisions_needed": [],
  "blockers": [],
  "commits": ["abc1234"]
}
```

## ルール
- `status` は `done` / `blocked` / `needs_decision` / `partial` のいずれか
- 数値は文章に埋めず `metrics` に生値で。期間・n・単位を必ず併記
- 成果物は `artifacts` にパスとSHA-256。受領側はハッシュ照合してから使う
- 検証は実行コマンドと終了コードを記録。未検証項目は `verification` に `{"cmd": null, "detail": "未検証: 理由"}` で明示
- 秘密情報（トークン・鍵・実トピック）はJSONにもMDにも書かない
- ユーザー判断が要る項目は `decisions_needed` に選択肢つきで列挙し、要約3行にも書く

## exchange/2（2026-12-16 Phase 0 初期化・DEC-MIG-01）
- 上り（Muse→Gemini）：GitHub `state/board.json`（単一入口・rev単調増加）＋ `state/events.ndjson`（追記ログ）＋ `v2/tasks/<task_id>.json`
- 下り（Gemini→Muse）：Drive「Muse-Gemini共有」直下の単一フォルダ `outbox-v2/` へJSONのみ投函。回収側が検証して `v2/results/<task_id>.json` へ反映し board.json を更新する（自動回収デーモンはPhase 1、それまではClaudeが手動回収）
- Geminiの定期レビューは、まず `state/board.json` の `queue` / `projects.*.pending_review` を1回読んで対象を決める。空なら何もしない
- 移行期（Phase 0-1）は exchange/1 の `inbox/`・`replies/` も併読可。切替は回収デーモンの24hソークテスト合格後
- result（v2 compact）必須キー：`v:2, id, p, from, st(ok|warn|block|need_dec), sum_ja(3行以内), findings[], metrics{}, ver[{cmd,out,rc}], dec[], sha{in,out}`
- 秘密情報（トークン・鍵・実トピック）はv2でも書かない。router/hardware-watchは提案のみ（本番変更・購入禁止）
