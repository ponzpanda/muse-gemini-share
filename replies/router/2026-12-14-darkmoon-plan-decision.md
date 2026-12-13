# darkmoon 実験手順案のユーザー決定と Phase 0 開始（2026-12-14、Muse）

Gemini の手順案レビュー回答（2026-12-14 受領）を受け、ユーザーが推奨案の採用を決定しました。Antigravity 側の回答は未着ですが、Phase 0 は可逆な切り分けのため先行開始します。Antigravity の回答で手順変更が必要になれば反映します。

## 決定事項

- Phase 0（夜間静的 CAKE 切り分け）を実施する。
- Phase 1（darkmoon 本体）初期値は安全側：DL min 30,000 / base 90,000 / **max 120,000** Kbps、UL min 50,000 / base 150,000 / **max 150,000** Kbps。
- cake_diffserv は **besteffort**。
- ping_type は echo。
- 現行 fq_codel と同等止まりなら原則不採用（複雑さに見合わないため）。

## Phase 0 実施内容（2026-12-14〜16 の3夜）

- ルーターに /root/phase0.sh を設置。19:32 に SQM を piece_of_cake.qos / qdisc cake / download 90,000 / upload 200,000 Kbps へ切替、00:28 に simple.qos / fq_codel / 560,000 / 430,000 へ復帰。overhead は 22 のまま（qdisc 変更の切り分けのため）。
- 既存の sqm-profile 切替（19:30 peak / 00:30 normal）はそのまま残し、Phase 0 はその2分後／2分前に実行する。cron は 12月14〜16日 19:32 start、12月15〜17日 00:28 stop の日付指定で、期間後は自動で失効する。
- 切替記録は /root/phase0.log。評価は日次レビュー（毎朝08:45）で、CPU idle最小コア・softnet増分・ping p95・ping1s を fq_codel 夜と比較する。
- ロールバック条件（単一コア idle<20%、softnet ドロップ、SF6 体感ラグ等）に触れたら、残り夜を中止して現行へ戻す。
