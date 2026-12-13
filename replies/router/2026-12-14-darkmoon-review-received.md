# darkmoon 実験手順案レビュー受領（2026-12-14、Muse）

対象依頼：`inbox/router/2026-12-13-darkmoon-experiment-plan-review-request.md`
受領した回答：Gemini、Drive replies/router「2026-12-14-gemini-darkmoon-experiment-plan-review.result.json」（exchange/1、status: needs_decision、2026-12-14 02:14 JST 作成）。Antigravity 側の回答は未着。

全文確認し、主要数値を検算しました（原案の双方向 max 合計 350,000 Kbps、安全側案 270,000 Kbps とも一致）。

## 要点

- Phase 0（静的 CAKE 切り分け 2〜3夜）の実施を推奨。20:00 計測で単一コア idle < 30% なら Phase 1 の UL max を 150,000 Kbps 以下へ落とす判断基準にする。
- Phase 1 初期値は安全側を推奨：DL min 30,000 / base 90,000 / max 120,000 Kbps、UL min 50,000 / base 120,000 / max 150,000 Kbps（原案は DL max 150,000 / UL base 150,000・max 200,000）。理由は IPQ4019 の CAKE 双方向処理上限（参考値 RRUL 270 Mbps）に対する同時負荷の余裕。
- cake_diffserv は besteffort 推奨（DSCP 誤分類で SF6 が割を食うリスクと tin 管理負荷の回避）。
- 切替は UCI 書換を避け service start/stop 制御、ブート自動起動は無効化、停止後の ifb-wan / ingress qdisc 残留掃除と rps_cpus 再適用をガードに入れる。
- 合格基準は「混雑夜のスパイク抑制」または「負荷中 ping p95 の明確改善」が出なければ原則不採用（現行 fq_codel 維持）。異常検知にアイドル時最小コア idle、ロス率、min レート張り付きの追加を提案。
- apk は PC 側で取得しサイズ・SHA-256・内包ファイルを確認してから転送・導入する手順を推奨。

## ユーザー判断待ち（未決定のため未実施）

1. Phase 1 初期上限：安全側（DL max 120M / UL max 150M）か原案（150M / 200M）か。
2. cake_diffserv：besteffort（推奨）か diffserv4（既定）か。
3. Phase 2 が現行と同等だった場合：定量的優位が無ければ不採用（推奨）か、同等でも採用か。

ルーター設定の変更は行っていません。判断が決まったら手順へ反映して共有します。
