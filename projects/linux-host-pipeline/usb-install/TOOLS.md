# 採用/不採用ツール表（2026-12-21調査）

前提: D588/V（i5-8500/16GB/512GB）常駐。用途は1秒コレクター＋shadow-cvd、
T3/agy、exchange/2回収、Phase 8でGadget SDK。重い監視スタックは入れない。

## 採用（初期〜Phase 2）
| ツール | 用途 | 根拠 |
|---|---|---|
| chrony | 時刻同期 | コレクターのタイムスタンプずれ<500ms要件（PIPELINE §4） |
| smartmontools + nvme-cli | SSD SMART記録 | 到着時・定期の健康確認。Scrutiny導入前でも単体で足りる |
| ethtool + systemd unit | NIC PM固定・wol g | powertop副作用対策（Gemini指摘F-01） |
| journald上限設定 | ログ肥大防止 | probeログ事故の教訓。専用監視より先に上限 |
| unattended-upgrades（再起動OFF） | セキュリティ更新 | 深夜自動再起動は市場時間と衝突（F-06） |
| Tailscale | 管理経路 | 公開範囲をTailnet内に限定（PIPELINE §8）。サインインはユーザー |
| git / rsync / zstd / jq / tmux / htop | 運用基本 | 設定Git管理・Drive退避圧縮・回収デーモン用 |

## 採用候補（稼働安定後、Phase 8前後で判断）
| ツール | 用途 | 根拠・注意 |
|---|---|---|
| Beszel | 軽量ホスト/コンテナ監視 | hub+agent、履歴・アラート付き。Netdataより軽い。GitHub: henrygd/beszel |
| Gatus | YAML定義の死活チェック | 設定がGit管理できる。Uptime KumaはUI設定で再現性が劣る |
| Healthchecks（self-host or hosted） | cron/バックアップのdead man's switch | 「実行されなかった」検知。shadow評価6時間ごとの監視に合う |
| Scrutiny | SMART履歴ダッシュボード | 履歴と閾値アラート。ただしInfluxDB同梱でやや重い。smartd単体で足りる間は保留可 |
| restic | バックアップ | スナップショット・暗号化・重複排除。Drive退避の前段として |
| Podman + Quadlet | コンテナ常駐 | daemonless・rootless・systemd unit化。Beszel/Gatus等を載せるならこちら。Docker Compose資産が多い場合はDockerも可 |
| ntfy | 通知 | Gadget SDK（Phase 8）と役割が重なるため、どちらか一方でよい |

## 不採用
| ツール | 理由 |
|---|---|
| Netdata / Zabbix / Prometheus+Grafana一式 | 1台常駐には重い。Beszel+Gatusで足りる |
| Uptime Kuma | 人気だが設定がUI/DB内。Git管理・再構築の観点でGatus優先 |
| Cockpit | Web管理UIは攻撃面が増える。SSH+Tailscaleで足りる |
| Watchtower（自動イメージ更新） | 常駐収集機で無断更新は事故源。更新は計画的に |
| powertop --auto-tune 無条件適用 | NIC PM auto化でWoL/WS破壊（F-01）。適用するならNIC固定unit併用＋実機テスト必須 |
| LUKS | 無人起動破綻（F-02） |
| Proxmox等の仮想化基盤 | 分離構成確定済み。本機は単体常駐で十分 |

## 出典（代表）
- Ubuntu autoinstall reference: https://www.ubuntu.com/server/docs/install/autoinstall-reference
- Ubuntu Server 26.04 autoinstall guide: https://learn.computingforgeeks.com/read/ubuntu-server-26-04/install-autoinstall
- Autoinstall complete guide (NoCloud/CIDATA): https://www.andrewmercer.net/docs/iac/autoinstall/
- Beszel: https://github.com/henrygd/beszel
- 監視スタック比較: https://selfhostatlas.com/self-host/category/monitoring
- Podman vs Docker 2026: https://butlermindhub.com/blogs/podman-vs-docker-2026
- Scrutiny解説: https://diylabhub.com/scrutiny/
