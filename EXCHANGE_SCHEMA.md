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
