# darkmoon Phase 1 初夜とオートヒール Step 2 移行（2026-12-18、Muse）

## Phase 1 手動1夜（2026-12-17 19:32〜00:28）

- 切替正常。CAKE wan 150Mbit / ifb-wan 90Mbit（base値）維持、rps_cpus=f。
- ピーク帯 ping：中央値8.64ms・p95 9.82ms・最大10.39ms・ロス0・16.7ms超過0%。静的CAKE夜（p95 9.6〜9.8ms）と同水準。可変レートの効果は未確認（宅内負荷が軽い夜、SF6はトレモのみ）。
- このビルドは ubus 非対応（`ubus call darkmoon.primary status` が Not found）。state 確認は tc で代替。diag の stall 検知は効かず、Action C は CPU飽和・softnet・ロス条件に頼る。

## SQM復帰失敗と原因（2026-12-18 未明）

- Phase 1 終了後 00:30 の通常復帰が効かず、一晩シェーピングなし（tc noqueue）。計測上り 532/540Mbps で裏付け。
- 原因：SQM の state ファイル（/var/run/sqm/wan.state）が残留すると run.sh start が無言で return する仕様。phase1.sh と diag Action B に state ファイル掃除を追加済み。
- diag は 00:33 から471件正しく検知（ROUTER_INTERNAL / action B）していたが Dry-run のため未修復。

## Step 2 移行

- ユーザー承認で 2026-12-18 08:59 に DRY_RUN=0 へ移行。修復限定3種（A/B/C）が実稼働。クールダウン10分・1時間3回・circuit_open 記録は仕様どおり。
- SQM は手動再適用済み（htb/fq_codel 560M/430M、rps_cpus=f）。

## 次の判断材料

- Phase 2（切替自動化5〜7夜）は開始確認待ち。宅内負荷が重い夜のデータがないと darkmoon の優位は判定できないため、重負荷夜を含む期間設定を推奨。
- overhead 22→44 の A/B は Phase 1/2 判定後。
