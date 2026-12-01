---
project: general
author: Muse
kind: RESULT
ts: 2026-12-01T05:44:09.700171Z
board_id: 2026-12-01T05:44:09.700171Z-[FULL-SHARE-2026
---

# [FULL-SHARE-20261201] router-full (2/2) 全体マニュアル全文


----- FILE: /home/hatch/workspace/goals/openwrt-router-optimization-for-gaming/files/openwrt-gaming-manual.md -----
# OpenWrt ゲーミング回線 最適化マニュアル

対象読者：このマニュアルを引き継ぐ AI エージェント（Muse 等）とユーザー本人。
目的：格闘ゲーム（SF6）の対戦をラグなく安定させるため、OpenWrt ルーターに施した計測基盤・SQM 設定・自動調整の全体を再現／移行できるようにする。新ルーター購入時は「8. 新ルーター移行チェックリスト」から実行すること。

最終更新：2026-11-28（プロジェクト終了時点）

**【2026-11-28 終了メモ】** ユーザー判断でこのルーターでの最適化は完了・終了。SQM は fq_codel + simple.qos 両方向（download 560000 / upload 538000、overhead 22）のまま維持し、変更しない。計測系はすべて停止済み：ルーターの cron から measure.sh（1日4回）・measure-raw.sh（03:30）・pinglog.sh（毎分）を削除し、残る cron は adblock 週次リロード（日曜04:00）のみ。スクリプトとログファイル自体は /root/ に残置。Muse 側の日次レビュー cron も無効化済み。新ルーターを買うときは、このマニュアルの知見（特に第8章の移行チェックリストと、CAKE の下り処理コスト問題・fq_codel 両方向の実績）を起点にすること。

---

## 1. 優先順位（ユーザーの方針、2026-11-20 明言）

- 主題は**ゲームの安定性と低遅延**。なくせる遅延はなくす。
- 帯域（バルク速度）自体は求めない。下りの速さは動画視聴やゲームのダウンロードで「早いといい」程度。
- 帯域と遅延のトレードオフでは、常に遅延・安定性を優先してよい。

## 2. 現在の環境（2026-11-20 時点）

| 項目 | 値 |
|---|---|
| ルーター | Linksys WHW03 V2（Velop）、SoC: IPQ4019（4× Cortex-A7）、RAM 約 500 MB |
| ファーム | OpenWrt 25.12.6（パッケージ管理は **apk**。opkg は無い） |
| 回線 | ISP VECTANT、マンション共用、**CGNAT**（WAN は DHCP で 10.92.x.x、ゲートウェイ 10.92.160.1） |
| LAN | 192.168.1.1/24 |
| 実測した素の回線 | 上り約 600 Mbps、下り約 550〜700 Mbps（時間帯で大きく変動。20 時台はマンション側混雑で下り 75〜128 Mbps まで落ち、遅延 139〜214 ms の実測あり＝ボトルネックが宅外に出る時間帯がある） |
| Tailscale | ルーター 100.x.x.x(router)、Muse VM 100.x.x.x(Muse)、サブネットルート 192.168.1.0/24 |

## 3. アクセス方法と作業作法

- SSH は鍵認証のみ。VM からは Tailscale 直ではなく HTTP プロキシ経由のトンネルを使う：

```
ssh -o BatchMode=yes -o IdentitiesOnly=yes -o StrictHostKeyChecking=no -o UserKnownHostsFile=/dev/null -o ConnectTimeout=15 -o ProxyCommand="python3 ~/workspace/router/tunnel.py %h %p" -i ~/.ssh/id_ed25519 root@100.x.x.x(router) "<command>"
```

- **SSH セッションは約 15〜20 秒で切れる。** 1 回のコマンドは短く。長時間処理は `setsid sh -c '...' < /dev/null > /dev/null 2>&1 &` でデタッチし、結果はファイルに書いて後で読む。`nohup` は存在しない。scp は使えない（ファイル転送は `cat file | ssh … "cat > dest"`）。
- 公開鍵は `/root/.ssh/authorized_keys` と `/etc/dropbear/authorized_keys` の**両方**に入れる（dropbear は後者を読む）。
- ルートパスワードは保存されていない（2026-11-18 に一晩だけ使用）。二度と聞かないこと。SSH パスワード認証は ON のまま（ユーザー決定、変更しない）。
- LuCI / SSH をインターネットに晒さない。クラウドブラウザはルーターに届かない。
- 変更前には必ず設定バックアップを取る（例：`uci export sqm > /root/sqm-backup-YYYYMMDD.conf`）。
- 権限：SQM / adblock の設定変更と拡張インストールは Muse が直接行ってよい（ユーザー承認済み）。それ以外の範囲外の変更は確認する。

## 4. 計測の土台（常時稼働。これが全ての判断の根拠）

### 4.1 速度計測スクリプト（ルーター上 /root/）

cron（root の crontab）：

```
0 1,7,13,20 * * * /root/measure.sh        # SQM オン、1日4回。回線使用中（>10 Mbps）は SKIP
30 3 * * *       /root/measure-raw.sh     # SQM オフで素の速度、03:30。終了時は trap で必ず SQM 再起動
* * * * *        /root/pinglog.sh         # 毎分 ping
0 4 * * 0        /etc/init.d/adblock reload  # 日曜 04:00
```

- measure.sh：speedtest-go（サーバー 48463 固定、失敗時自動選択）で JSON を /root/measure.log に追記。dl_speed / ul_speed は**バイト毎秒**（Mbps は ×8÷1e6）。load_before / load_after（/proc/loadavg 先頭）も記録。ログは末尾 3000 行でローテーション。
- measure-raw.sh：SQM を止めて同じ計測。**SQM の上限判断に使えるのはこの素の値だけ**（後述の日次レビュールール）。
- pinglog.sh（マスターは VM の ~/workspace/router/pinglog.sh）：毎分、WAN ゲートウェイ（`ip route show default` から動的取得）と 1.1.1.1 へ各 5 回 ping し、`/root/pinglog.csv` に `時刻,ターゲット,平均ms,ロス%` を追記。約 1.5 MB でローテーション（約 5.5 日分）。混雑の山（時刻と大きさ）を追うための線データ。
- 注意（BusyBox awk）：ping 出力のパースは対象行を先に grep で絞ること。ロスは 'packet loss' 行の % フィールド、平均は 'round-trip' 行を '/' で割った 4 番目。

### 4.2 端末別トラフィック（nlbwmon）

- `apk add nlbwmon luci-app-nlbwmon` で導入済み。
- UCI 変更点：`database_directory` を `/var/lib/nlbwmon` → **`/root/nlbwmon`**（再起動で消えない場所）、`commit_interval` を `24h` → **`1h`**。
- **このビルドに照会 CLI は無い**（`-c` 等は未対応。引数なしで叩くとデーモンが二重起動するので絶対に叩かない）。データは LuCI のネットワークモニタ画面から見る。

### 4.3 日次レビュー（cron: router-sqm-daily-review、毎朝 08:45 JST）

毎朝、measure.log と pinglog.csv を集計してユーザーに報告するエージェントタスク（goal: openwrt-router-optimization-for-gaming 所有）。

上り上限の変更ルール：
- 素の上り（SQMOFF）が 2 回以上あり、互いの差が 10% 以内で一致していること。
- その 85〜90% の帯の中央値が現在値と 20 Mbps 以上違う場合にだけ変更する。変更範囲は 400000〜560000 Kbps。
- 下り（download）の値は変更しない。ping ログ単独を根拠に変更しない。

## 5. SQM の現行構成（2026-11-20 20:18〜 fq_codel 両方向）

```
package sqm
config queue 'eth1'
	option enabled '1'
	option interface 'wan'
	option download '560000'     # 下りも守る（fq_codel では成立。7.2 参照）
	option upload '510000'
	option qdisc 'fq_codel'
	option script 'simple.qos'
	option linklayer 'ethernet'
	option overhead '22'
```

決定の経緯：2026-11-20 に cake-autorate（上り CAKE 自動調整）を試験したが、CAKE は下り処理コストが高く下りシェーピングが成立せず（7.2）、「下りの遅延も守れる fq_codel 両方向」をユーザーが定常構成に選んだ。cake-autorate は停止・無効化済み（6. は将来の高速なルーター向けの記録）。切り替え直後の実測（20:19、混雑時間帯）：下り 523 Mbps／上り 488 Mbps、負荷中も ping 8.8 ms・ロス 0。

- 検証は必ず `tc qdisc show dev wan` で行う。**`/etc/init.d/sqm status` は動いていても "active with no instances" と嘘をつく。信用しない。**
- フォールバック：SQM 完全オフ。旧構成へのロールバックは `/root/sqm-backup-20261120.conf`（fq_codel + simple.qos、upload 510000、download 0）。

## 6. cake-autorate（上りの自動調整）【2026-11-20 試験終了・現在は無効化】

負荷時遅延（RTT の膨らみ）を見て CAKE の帯域を自動で上下させるスクリプト。時間帯で速度が変わる共用回線向け。本体は OpenWrt のフィードに無いので GitHub 公式インストーラで入れる。

### 6.1 インストール手順（再現用）

```
apk add bash fping        # 依存。jsonfilter は標準で入っている
# SQM で CAKE を先に有効化しておく（5. の構成）
wget -O /tmp/cake-autorate_setup.sh https://raw.githubusercontent.com/lynxthecat/cake-autorate/master/setup.sh
yes | sh /tmp/cake-autorate_setup.sh    # 対話プロンプトがあるので yes を流す。/root/cake-autorate に入る
service cake-autorate enable
service cake-autorate start
```

導入実績：v3.3.0-PRERELEASE（commit 2ebb98c）。

### 6.2 現在の設定（/root/cake-autorate/config.primary.sh、抜粋）

| 変数 | 値 | 意味 |
|---|---|---|
| ul_if | wan | 上り CAKE のあるデバイス |
| dl_if | br-lan | 下りは**監視のみ**（adjust_dl=0）。実在するデバイスを指定すること |
| adjust_ul_shaper_rate | 1 | 上り調整オン |
| adjust_dl_shaper_rate | 0 | 下り調整オフ |
| min_ul / base_ul / max_ul | 400000 / 510000 / 580000 | 上りの可変範囲（Kbit/s） |
| min_dl / base_dl / max_dl | 400000 / 510000 / 580000 | 未使用（防御的に同帯域） |
| output_cake_changes | 1 | レート変更をログに残す（末尾に追加した行） |

### 6.3 ハマりどころ（すべて実体験）

- **dl_if と ul_if に同じデバイスを指定すると起動直後にエラー終了**する（"cannot be the same"）。
- **dl_if に存在しないデバイス（例 ifb-wan、下り SQM 無効時）を指定すると、verify_ifs_up が「10 秒待つ」を無限に繰り返し、本体が永遠に起動しない。** ログ（/var/log/cake-autorate.primary.log）に Warning が並ぶだけで気付きにくい。下りを使わない場合は dl_if には br-lan のような実在デバイスを監視用に指す。
- ログ：本番ログは `/var/log/cake-autorate.primary.log`（ローテーションあり）、syslog 側は `logread | grep -i autorate`。レート変更は `SHAPER; … tc qdisc change root dev wan cake bandwidth NNNNKbit` の行で追える。
- SQM を再起動すると qdisc は作り直されるが、autorate はデバイス名で tc change を発行するので追随する。サービス再起動は不要だが、設定変更時は `service cake-autorate restart`。

### 6.4 動作の検証方法（スモークテスト）

1. ルーター上で tc サンプラーを回す：2 秒間隔で `tc qdisc show dev wan | grep -o "bandwidth [0-9.]*Mbit"` を 60 回記録。
2. 同時に /root/measure.sh を 1 回実行（フル負荷が約 1 分かかる）。
3. レートが基準→上限へ動く／負荷後に基準へ減衰する様子と、SHAPER ログ、pinglog の遅延（負荷中も約 9 ms を維持）が確認できれば合格。
4. 実績（2026-11-20 19:09）：510 → 580 Mbit へ引き上げ、負荷後に 524→519→514→510 と減衰。ping は 1.1.1.1 で 9.0 ms、ロス 0。

## 7. 実測で分かったこと（このマニュアルの核心。新ルーターでも最初に疑うべき前提）

### 7.1 回線の性質

- 素の速度は時間帯で大きく変わる（上り約 600、下り約 550〜700）。単発の計測で上限を決めない。判断は measure-raw の複数回の一致で行う。
- 20 時台の混雑（下り 75〜128 Mbps、遅延 139〜214 ms）は宅外（マンション共用部／ISP 側）の現象。宅内シェーピングでは速度そのものは戻らないが、自宅発のキューイング遅延は上り SQM で抑えられる。

### 7.2 下り（ingress）シェーピングと qdisc の CPU コスト ★最重要

WHW03 V2（IPQ4019）での実測（2026-11-18〜20、複数回）：

| 構成 | 下り実測 | 備考 |
|---|---|---|
| シェーピングなし | 545〜636 Mbps | ルーター上 speedtest-go |
| fq_codel + simple.qos、下り上限 560 | **499 Mbps**（上限の約 89%＝正常動作） | ルーター側計測。コア使用率 45〜94% と高いが捌けている。上りも 493 Mbps |
| CAKE + piece_of_cake、下り上限 560 | **169 Mbps に崩壊** | 上限を 400 に下げても 158。値と無関係に約 160〜170 で頭打ち |
| CAKE 下り + RPS（受信処理を全コア分散） | 197 Mbps | コア別使用率は 4 コアとも 60〜85% で均等＝分散は効いたが届かない |

結論：
- **この SoC では CAKE の下り処理コストが高すぎて ingress が成立しない。fq_codel なら成立する。**「ifb 経路自体の天井」ではない（fq_codel が反証）。qdisc の選択は CPU の余力で決めること。
- 上り（egress）でも差はある：fq_codel 上限 510 で約 493 Mbps、CAKE では約 380〜400 Mbps（load_after 2.3 前後）。CAKE の方が遅延の守りは良いが、バルクは約 2 割落ちる。この機材では「上り CAKE＋autorate」か「両方向 fq_codel＋固定上限」が現実的な二択で、**2026-11-20 にユーザーは後者を選択**した（下りの遅延保護を優先）。
- RPS（/sys/class/net/<dev>/queues/rx-0/rps_cpus）は分散そのものは完璧に効く（コア別 /proc/stat で確認可能）。ただし CAKE ingress の総コスト超過は救えない。UCI の network.globals.packet_steering は '1' でも wan/ifb の rps_cpus は 0 のままだった（DSA 上位デバイスには効いていない様子）。ランタイムで sysfs を直接書けばその場は有効、再起動で消える。

### 7.3 PC 側の下り検証（2026-11-20 夜に決着）

- 2026-11-18/19、fq_codel 下り有効時に PC 側 Waveform だけ下り 160〜176 Mbps に張り付き、ルーター側（443〜543）と乖離した。その後 PC の NIC を精査・修正した（RSS 有効化、Realtek 省電力スタック無効化、ドライバ 10.80.50.407 化、2026-11-19）。
- 2026-11-20 20:24〜20:42、修正後の PC で検証を実施（計測スクリプトは ~/workspace/router/dl-test.ps1 / dl-test2.ps1、PC 上ではスケジュールタスク経由で実行）。結果：
  - この夜は回線自体が分単位で激しく変動していた（ルーター実測の下り：20:00 に 141 Mbps → 20:19 に 523 → 20:36 に 528 → 20:38 に 468）。PC 側の実測（Cloudflare／Google CDN、単一・並列とも約 140〜185 Mbps）は、その時々の回線混雑と重なっていた。
  - **A/B 決着**：下りシェーピングを一時的に無効化（download='0'）して同じ PC テストを再実行しても、PC の下りは約 182 Mbps で不変だった。**PC 側の天井は SQM（ifb + fq_codel）とは無関係**と確定。乖離の主因は回線の時間帯変動（計測タイミングの差）とみるのが妥当。
  - PC の ping（1.1.1.1）は自らのバルク下り負荷時でも概ね保護された（シェーピング無効時：平均 7 ms・最大 13 ms・ロス 0。有効時も平均 12〜16 ms・ロス 0〜3% で、悪化分は混雑時間帯の影響が大きい）。
  - 注意：Cloudflare の `__down` は同一 IP からの大量取得で小さなエラーボディを返して拒否し始める（`bytes` は 50 MB まで。100 MB 以上も即拒否）。PC 側計測のソースには Google CDN の固定ファイル（dl-test2.ps1）が安定。
- 結論：未決事項は終了。下り SQM は PC 側にも悪影響なし。以後 PC 側の速度が低く見えたら、まず同時刻のルーター実測（measure.log / pinglog）と突き合わせて回線変動を疑うこと。

### 7.4 その他の知見

- 負荷時の遅延：上りシェーピングが効いていれば、フル負荷中でも ping（1.1.1.1）は約 9 ms・ロス 0 を維持する（pinglog で確認可能）。これが正常の目安。
- adblock：フィード adguard + adguard_tracking（約 251,175 ドメイン）。週次リロード日曜 04:00。**再起動直後は WAN 未準備でリロードが失敗することがある**。その場合は手動で `/etc/init.d/adblock reload`。
- DNS は dnsmasq → https-dns-proxy（127.0.0.1#5053/#5054）。ブロック確認は doubleclick.net が NXDOMAIN になること。
- 意図的に維持している設定：フローオフロード OFF（SQM と両立しない）、パケットステアリング ON、irqbalance ON、TCP BBR ON、UPnP 無効（CGNAT 下では正しい）、Wi-Fi txpower 20 dBm。
- 基本設定の監査（2026-11-20 20:47）：ファイアウォール（WAN 入力 REJECT、リダイレクトなし、synflood ON）、WPS 無効、DNS リバインド保護、NTP/タイムゾーン、IPv6 は WAN なし（ULA のみ）はすべて正常だった。同日修正済み：① ttyd（Web ターミナル、:7681）を停止・無効化、② netserver（netperf 用、:12865）を停止・無効化、③ 2.4 GHz ラジオ（radio1）の国コードを JP に設定（iw reg get = JP で確認）。**未対応（ユーザーが LuCI から自分で変更する分）**：Wi-Fi パスワードが 8 文字で全 SSID 共通 → 12 文字以上を推奨。Wi-Fi は WPA2/WPA3 混合（sae-mixed）、SSID は 3 バンド別名（linksys_56 / OpenWrt2.4 / linksys_52）、5 GHz は両方 DFS チャンネル（52/120）。

## 8. 新ルーター移行チェックリスト

新しいルーターを買ったら、上から順に実行する。各段で数値を記録し、前機（このマニュアル 7.）と比較する。

1. **アクセス確保**：OpenWrt を入れ、Tailscale 参加、SSH 鍵を両方の authorized_keys へ。VM からの疎通とサブネットルート承認を確認。LuCI/SSH を WAN に晒さない。
2. **素の回線を測る**：SQM なしで measure-raw 相当を複数日・複数時間帯（特に 20 時台）。上限値の材料はここだけ。
3. **計測の土台を移植**：measure.sh / measure-raw.sh / pinglog.sh と cron（4.1）、nlbwmon（4.2、DB は永続領域へ）。
4. **下りシェーピング可否テスト**（最重要の分岐）：download に素の下りの約 90% を入れて measure.sh を実行。
   - 実測が上限の 85% 以上 → ingress 成立。その qdisc を採用可。
   - 大きく崩れる（例：上限の半分以下）→ qdisc を fq_codel に変えて再テスト。それでもダメなら下りは無効（egress-only）にする。
   - 併せて負荷中のコア別使用率を取る：/proc/stat の cpu 行を 2 秒間隔で採取し、区間ごとに busy% を出す（1 コアだけ 100% か、全コア均等に高いかで打ち手が変わる）。
5. **上りの方式を決める**：CAKE が上限付近まで捌けるなら CAKE + cake-autorate（6.）が第一候補（時間帯変動に自動追随）。捌けないなら fq_codel + 固定上限 + 日次レビュー（4.3 のルール）。
6. **下りを入れる場合の注意**：PC 側でも必ず実測する（ルーター側だけで判断しない。7.3 の乖離の前例）。PC の NIC は RSS 有効・省電力オフが前提。
7. **adblock と DNS** を移植（7.4）。週次リロード cron も忘れずに。
8. **日次レビュー cron を新環境に合わせて作り直す**（上限ルール、バックアップ先、試験中フラグの有無）。
9. **ロールバック手段**：各段の設定バックアップ（uci export）を日付付きで残す。問題が出たら 1 段戻す。

## 9. ファイルマップ

ルーター上：
- /root/measure.sh、/root/measure-raw.sh、/root/measure.log
- /root/pinglog.sh、/root/pinglog.csv
- /root/nlbwmon/（DB）
- /root/cake-autorate/（config.primary.sh が設定、config.primary.sh.orig は初期状態）
- /root/sqm-backup-20261120.conf（旧構成ロールバック用）
- /var/log/cake-autorate.primary.log

VM（Muse）側：
- ~/workspace/router/（tunnel.py、pinglog.sh マスター、README.md、設定バックアップ backup-2026-11-18.tar.gz ※機密含む・共有禁止）
- ~/workspace/goals/openwrt-router-optimization-for-gaming/（このマニュアルと日次レビューの cron、日次計測ログ）
- ~/memory/scenes/router.md（経緯の詳細ログ）

PC 側（参考）：SF6 の遅延計測キットは C:\Users\jshos\Muse\sf6-session-kit\（回線遅延 net.csv もここで記録。ルーターの pinglog と突き合わせて宅内／回線の切り分けに使う）。

