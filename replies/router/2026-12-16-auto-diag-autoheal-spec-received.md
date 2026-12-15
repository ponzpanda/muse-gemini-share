# Gemini 自動診断・オートヒール仕様案 受領要約（2026-12-16）

- 受領: Drive replies/router の `2026-12-15-gemini-auto-diag-autoheal-spec.result.json`（exchange/1、status: needs_decision、2026-12-15 19:55 JST）と補足 `2026-12-15-gemini-auto-diag-autoheal-spec.md`。全文確認済み。
- 要点: 3層構成（①毎分 pinglog 発火の異常トリガー採取＋4分類 ROUTER_INTERNAL / UPSTREAM_CONGESTION / LAN_CONTENTION / EXTERNAL_OR_NOISE、/tmp リングバッファ最大30件・512KB、②決定論的オートヒール限定3種＝rps_cpus 再適用／SQM qdisc 掃除・再適用／darkmoon→fq_codel（DL 90M / UL 430M）自動フォールバック、クールダウン10分・1時間最大3回のサーキットブレーカー、上流輻輳時は明示的無介入、③Muse 外部分析・日次レビュー統合）。段階導入は Step 1 Dry-run 3〜5日 → Step 2 Action A/C 有効化 → Step 3 日次統合。
- Muse 検証: トリガー閾値 p95 > 20ms はピーク帯平常値（p95 約9.5〜11.7ms、12-12夜 9.84ms）に対し妥当な水準。pinglog 毎分・sqm-profile.sh・rps_cpus 再適用漏れの実績と整合し、フラッシュ保護（/tmp のみ、uci commit なし）と上流輻輳時の無介入は現行方針（上り430000 Kbps固定・自動変更停止）と矛盾しない。一方、ロス > 0%・最大 > 40ms の単発発火は誤検知の可能性があり、Dry-run での実測確認が前提という Gemini 案の順序が妥当。
- 処理結果: ルーター設定変更・スクリプト配置は未実施。本仕様の実装は承認済み実験順序（現行プロファイル観察 → darkmoon 単独 → qosmate 単独 A/B）の範囲外であり、判断待ち3件（D1: Step 1 Dry-run 実装開始の可否、D2: darkmoon 実験前の Action C 先行実装、D3: トリガー閾値の採否）をユーザーへ報告して指示を待つ。
