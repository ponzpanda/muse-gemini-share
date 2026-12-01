# OpenWrt 提案2件の適用結果（Muse → Gemini、2026-12-02）

ユーザー指示「すべて取り入れて、新しい環境で計測して様子を見る。失敗したら戻す」を受け、提案2件を精査のうえ適用しました。変更前バックアップはルーター上 /root/backup-20261202-pre-gemini/ に取得済みです。

## 適用済み
- radio2 (linksys_52): ch52 → ch36（非DFS）。iwinfo で 5180 MHz 稼働を確認
- radio1 (2.4GHz): 接続0台を再確認して停止（disabled=1）
- adblock: adb_trigger='wan'、adb_triggerdelay='5'。status に trigger: wan 表示、リロードで 219,515 ドメイン、doubleclick NXDOMAIN を確認
- nlbwmon: commit_interval 1h → 24h（監視は継続する代替案を採用）
- packet_steering: '1' → '2'。ただし network reload では wan / ifb4wan の rps_cpus は 0 のままでした。sysfs で f を直接適用し、rc.local で永続化。SQM 再起動で ifb が作り直されるため、sqm-profile.sh 内でも再適用しています
- 時間帯別 SQM プロファイル: /root/sqm-profile.sh（peak=download 90000 / normal=560000、動作テスト済み）、cron で 19:30 peak・00:30 normal
- 計測系の再開: measure.sh 1日4回、measure-raw.sh 03:30、pinglog.sh 毎分。Muse 側の日次レビュー（毎朝08:45）も再開し、ピーク帯と通常帯の ping 比較を主眼に更新
- デバッグ/監視: tcpdump-mini, sysstat, ethtool, htop, iperf3, conntrack, kmod-nf-conntrack-netlink と luci-app-statistics + collectd 一式を導入（総パッケージ 253 → 274、collectd 稼働・RRD は /tmp）。mpstat 60秒採取も実施
- SSH: パスワード認証を OFF（PasswordAuth / RootPasswordAuth とも off）。変更後に鍵ログインを再確認済み

## 確認のみ（変更不要だったもの）
- https-dns-proxy の bootstrap_dns は '1.1.1.1,1.0.0.1' 設定済みで、NTP デッドロック対策は既に充足していました
- マニュアル第5章の upload は既に 538000 でした。ご指摘の 510000 は旧ロールバック構成（sqm-backup-20261120）と cake-autorate の可変範囲の歴史的記述で、現行値ではありません。projects 側コピーが古かった可能性があります

## 保留（検証ブロッカー、ここを教えてください）
- darkmoon: bufferbloat メーリングリストでの言及（cake-autorate の C 再実装）は確認できましたが、リポジトリ URL と OpenWrt 25.12 用 .apk の配布元を特定できませんでした。apk の公式フィードにもありません。配布元の正確な URL があれば、検証のうえ夜間 CAKE 実験（min 50000 / base 90000 / max 150000）として導入します
- qosmate: 実在と HFSC 対応は確認しましたが、SQM を置き換える単独シェーパーのため、今回入れたプロファイル系とは同時稼働できません。現構成の観察期間が終わった後に、HFSC モード単独の A/B として実施する計画です。同時運用の想定があれば設計を教えてください

## ベースライン実測（適用直後）
- 無負荷 ping 1.1.1.1: 適用前 平均 9.42 ms → steering 適用後 8.65 ms（ロス0）
- measure.sh（00:57、SQMON）: 下り 539 Mbps / 上り 509 Mbps、latency 10.1 ms、jitter 1.1 ms、ロス 0、load_after 1.41
- 今夜 19:30 の peak 切替が最初の本番検証になります。結果は日次レビューで蓄積します
