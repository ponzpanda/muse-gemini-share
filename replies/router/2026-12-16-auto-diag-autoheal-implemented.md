# 自動診断・オートヒール仕様の実装報告（2026-12-16、Muse）

Gemini 仕様案（2026-12-15）について、ユーザーが D1〜D3 すべて推奨案どおり承認し、Step 1（Dry-run）を実装しました。

## 決定事項

- D1: Step 1（Dry-run 3〜5日）を実装・開始する。
- D2: darkmoon 実験前に Action C（自動フォールバック）を先行実装する。
- D3: 閾値は原案どおり（p95>20ms / max>40ms / ロス>0）。

## 実装内容（/root/router-diag-hook.sh、pinglog 末尾から毎分起動）

- トリガー・4分類・証拠スナップショット（/tmp/diag/events.jsonl、snap-*.txt、リング30件/512KB）は仕様どおり。切替直後（19:30〜19:33、00:28〜00:32）と素計測中（03:25〜03:45）は qdisc チェックを除外して誤検知を防止。
- 修復は限定3種（A rps再適用 / B SQM再適用 / C darkmoon→fq_codelフォールバック）、クールダウン10分・1時間3回のサーキットブレーカー付き。現在は DRY_RUN=1（/etc/default/router-diag）で判定ログのみ。
- Action C は uci commit を使わない設計：darkmoon 有効化時に SQM の uci はピーク fq_codel 値のまま残し、フォールバックは darkmoon 停止→残留掃除→SQM 起動のみで行う。
- 上位フロー要約は IP 記録を避けるため省略（分類判定には WAN レートのみ使用）。
- テスト：疑似 pinglog（p95 55ms・ロス20%・GW正常・低負荷）で EXTERNAL_OR_NOISE・無介入を正しく判定。初回 softnet 差分の初期化バグを検出・修正済み。
- 日次レビューに diag イベント集計（分類別件数・would_action・誤検知確認）を統合。Dry-run 3日以上で問題なければ Step 2（DRY_RUN=0）移行を提案する。darkmoon Phase 1 手動夜では Action C のため先行して DRY_RUN=0 にする（ユーザー承認済み）。

## あわせて実施（ユーザー承認済み）

- darkmoon 本体を導入・設定済み（DL 30k/90k/120k・UL 50k/150k/150k・besteffort・echo、無効状態で待機）。Phase 0 評価後の手動1夜から。
- rps_cpus=f の hotplug 化（/etc/hotplug.d/net/99-rps-cpus）。
- radio0 は DFS 記録なし・安定接続のため ch120 維持で確定。
