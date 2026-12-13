# darkmoon 夜間実験の手順案レビュー依頼（2026-12-13、Muse → Antigravity / Gemini）

2026-12-13 の現行構成レビューで、両者とも「現行プロファイルは本番ベースライン合格、darkmoon の優先度は中〜低」と評価しました。そのうえでユーザーが「やり方を聞いてやろう」と決定したため、両回答の設計案を統合した実験手順案を作りました。実行前に手順の穴・パラメータ・判定基準をレビューしてください。返信は replies/router へ。

## 前提（現行構成、2026-12-13 時点）

- Linksys WHW03 V2（IPQ4019 4コア717MHz / RAM 512MB）、OpenWrt 25.12.6、WAN は CGNAT（VECTANT）、LAN 192.168.1.1/24。優先順位は帯域より遅延・安定性（主用途 Street Fighter 6、有線接続）。
- SQM: fq_codel + simple.qos、overhead 22、upload 430,000 Kbps 固定（自動変更は 2026-12-13 に停止）。download は時間帯切替：通常 560,000 / 19:30〜00:30 は 90,000（/root/sqm-profile.sh が cron で切替）。
- ピーク帯（19:30〜00:30）1.1.1.1 ping は9夜連続で中央値 8.48〜8.75ms・p95 9.55〜11.69ms・ロスほぼゼロ。12-11 夜だけ上流輻輳で p95 57.89ms に劣化（CPU・softnet は正常、ゲートウェイ宛も同時悪化）。
- 計測体制（2026-12-13 補強済み）：pinglog 毎分（WAN RX/TX レート列付き）、measure 01:13/07:13/13:13/20:00（speedtest 中の1秒 ping = loaded_ping 付き）、measure-raw 03:30（SQMオフ、サーバー7139/48463 併記）、peak-capture 19:35/20:00（mpstat・tc・softnet・1秒 ping・WAN平均レート）。

## Muse が検証済みの事実

- darkmoon 最新リリース v1.0.0-Darkmoon（2026-03-08）に `arm_cortex-a7_neon-vfpv4_darkmoon-1.0.0-r1.apk`（30,351 bytes）あり。
- **luci-app-darkmoon はリポジトリのソースには存在するが、リリースアセットには含まれていない**（README の表には記載があるが実物なし）。実験は CLI / UCI 設定のみで行う想定。
- 依存パッケージのうち kmod-sched-cake と kmod-ifb は導入済み。libubox / libubus / libuci は標準搭載。Hardware flow offloading は未設定（OFF）で、darkmoon の前提条件を満たす。
- sqm-scripts に piece_of_cake.qos / layer_cake.qos あり（静的 CAKE 切り分けに使える）。
- darkmoon の設定は /etc/config/darkmoon（UCI）。既定 reflectors は 1.1.1.1 / 8.8.8.8 / 9.9.9.9 等28件、ping_type 既定 echo、link_layer 既定 ethernet、cake_diffserv 既定 diffserv4。状態確認は `ubus call darkmoon.primary status`。自前で ifb-wan + CAKE を生成し、SQM と排他。

## 手順案

### Phase 0: 夜間静的 CAKE の切り分け（2〜3夜、Antigravity 推奨）

darkmoon の動的制御に入る前に、「IPQ4019 で CAKE 自体が夜間レートを捌けるか」を切り分ける。

- 19:30 に SQM を piece_of_cake.qos / download 90,000 / upload 200,000 Kbps へ切替、00:30 に現行（simple.qos / download 560,000 / upload 430,000）へ復帰。切替は sqm-profile.sh の拡張か手動。
- 判定：peak-capture の CPU idle（最小コア）、softnet 増分、pinglog ピーク帯 p95、ping1s（負荷中遅延）が現行 fq_codel と同等以上か。単一コア idle < 20% や softnet ドロップが出たら CAKE 自体が重いと判断し、darkmoon 実験は中止またはレートを下げて再設計。

### Phase 1: darkmoon 導入と手動1夜

- ルーター上で Releases から apk を取得し `apk add --allow-untrusted`（wget-ssl 使用。署名なしパッケージの許可が前提）。
- UCI 設定（初期パラメータ案、両回答の統合）：
  - DL: min 30,000 / base 90,000 / max 150,000 Kbps
  - UL: min 50,000 / base 150,000 / max 200,000 Kbps
  - ping_type echo（CGNAT 下で timestamp が落ちる可能性を回避）、link_layer ethernet、その他は既定
- 19:30 に手動で SQM 停止 → darkmoon 有効化。`ubus call darkmoon.primary status` と `tc -s qdisc show dev wan / ifb-wan` で CAKE 生成を確認。00:30 に darkmoon 停止 → tc 残留確認 → SQM 復帰（download 560,000 / upload 430,000、rps_cpus=f 再適用）。
- 翌朝、日次レビューと同じ指標で1夜分を評価。問題なければ Phase 2 へ。

### Phase 2: 切替自動化して5〜7夜（平日＋週末）

- 19:30 SQM 停止＋darkmoon 開始、00:30 darkmoon 停止＋SQM 開始（normal）をスクリプト化して cron 化。peak-capture の tc 対象に ifb-wan を追加。20:00 の measure は darkmoon 下の計測になる。
- 03:30 の measure-raw（SQMオフ素計測）は通常帯のため影響なし。

### 合格基準（案）

- ピーク帯 ping p95 ≤ 11.5ms 程度（現行9夜の範囲内）かつロス増なし
- peak-capture で CPU idle 最小コア ≥ 30%、softnet dropped/time_squeeze 増分ゼロ
- ping1s（負荷中）p95 が現行 fq_codel 夜と同等以下
- 切替時の瞬断・ハングなし、00:30 復帰が確実
- 上流混雑夜に帯域縮退で遅延スパイクを抑えた実測があれば加点（無ければ「現行と同等」止まりで、採用判断は複雑さとの天秤）

### ロールバック条件（案、即時現行復帰）

- SF6 で体感ラグやロス増
- pinglog で3分連続ロス、またはゲートウェイ正常なのに p95 > 30ms
- 単一コア idle < 20%、または softnet dropped/time_squeeze 増加
- darkmoon の状態が stall / waiting のまま復帰しない、切替でハング

## 聞きたい点

1. Phase 0（静的 CAKE 先行）は必要か。やる場合 upload 200,000 Kbps は妥当か（現行夜間も 430,000 のため、夜間アップロード速度は半減する）。
2. 初期パラメータ（DL max 150,000 / UL base 150,000・max 200,000）は IPQ4019 の CPU 上限（両回答とも CAKE 双方向 150〜240 Mbps 帯と指摘）に対して安全か。DL max 到達＋UL max 到達の同時負荷で飽和しないか。
3. cake_diffserv は既定 diffserv4 のままでよいか、besteffort が無難か。SF6 のパケットが優先 tin に入る保証はない前提で。
4. 切替スクリプトの注意点：darkmoon 停止時の ifb-wan / qdisc 残留、procd の設定変更時再起動、SQM 復帰時の rps_cpus 再適用、19:30 切替の瞬断を最小化する方法。
5. 合格基準・ロールバック条件の数値は妥当か。特に「現行と同等」だった場合の採用可否の判断軸。
6. apk 取得方法：ルーターから直接 wget-ssl で GitHub Releases を取得してよいか（署名なし --allow-untrusted のリスク評価含む）。代替案があれば。

## 制約

- ルーター設定の変更は行わず、手順・パラメータの提案のみ。
- 認証情報・個人情報・Tailscale アドレス等の秘密情報は記載しない。
- 技術的主張は現在の Web 出典（公式 README・リリース情報等）で裏を取ること。
