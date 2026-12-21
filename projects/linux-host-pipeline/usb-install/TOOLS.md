# 採用/不採用ツール表（2026-12-21調査）

前提: D588/V（i5-8500/16GB/512GB）常駐。用途は1秒コレクター＋shadow-cvd、
T3/agy、exchange/2回収、Phase 8でGadget SDK。重い監視スタックは入れない。

## 採用（初期〜Phase 2）
| ツール | 用途 | 根拠 |
|---|---|---|
| chrony | 時刻同期 | コレクターのタイムスタンプずれ<500ms要件（PIPELINE §4） |
| smartmontools + nvme-cli | SSD SMART記録 | 到着時・定期の健康確認。Scrutiny保留でも単体で足りる |
| ethtool + systemd unit | NIC PM固定・wol g | powertop副作用対策（Gemini指摘F-01） |
| journald上限設定 | ログ肥大防止 | probeログ事故の教訓。専用監視より先に上限 |
| unattended-upgrades（再起動OFF） | セキュリティ更新 | 深夜自動再起動は市場時間と衝突（F-06） |
| Tailscale | 管理経路 | 公開範囲をTailnet内に限定（PIPELINE §8）。サインインはユーザー |
| git / rsync / zstd / jq / tmux / htop | 運用基本 | 設定Git管理・Drive退避圧縮・回収デーモン用 |

## 優先導入（Phase 2〜4、GeminiレビューUSB-08＋判断2）
| ツール | 用途 | 根拠・注意 |
|---|---|---|
| Healthchecks.io（外部ホステッド無料枠、最大20チェック） | dead man's switch | 本機にself-hostすると本機停止時に通知も死ぬ（単一障害点）。外部から本機停止・コレクター停止・shadow 6h評価漏れを検知。アカウント作成はユーザー操作、ping URLは秘密扱い |
| restic + rclone直結（`restic -r rclone:gdrive:...`） | バックアップ | Phase 4前。中間tarを作らず暗号化・重複排除でDriveへ直送、SSD書込最小 |
| ntfy.sh（暫定通知） | 異常通知 | Gadget SDK（Phase 8）までの暫定。curl 1行、トピックは推測困難な文字列・共有物に入れない |
| uv | Python環境固定 | コレクター/shadow用venvをシステムPythonと分離、ロックファイルで再現性（Phase 4） |
| zram-generator＋OOMScoreAdjust=-500 | メモリ保護 | SSD摩耗なしでOOM吸収、コレクター/SSHを巻き添え死から保護（first-bootでzram設定済み） |
| ufw | 最小ファイアウォール | first-bootで設定。予約後にLANサブネット＋tailscale0限定へ絞る。fail2ban不要 |

## 採用候補（稼働安定後、Phase 8前後で判断）
| ツール | 用途 | 根拠・注意 |
|---|---|---|
| Beszel | 軽量ホスト/コンテナ監視 | Phase 8。hub+agent、履歴・アラート付き。Netdataより軽い。GitHub: henrygd/beszel |
| Podman + Quadlet | コンテナ常駐 | daemonless・rootless・systemd unit化。Beszel等を載せる基盤 |

## 保留（USB-08で格下げ）
| ツール | 理由 |
|---|---|
| Scrutiny | InfluxDB同梱で単機SSD1本には過剰。smartd＋週次smartctlで十分 |
| Gatus | 単機self-hostは本機停止時に無力。外部監視はHealthchecks.ioが担う。再評価はPhase 8以降 |

## 不採用
| ツール | 理由 |
|---|---|
| Netdata / Zabbix / Prometheus+Grafana一式 | 1台常駐には重い。Beszel＋Healthchecks.ioで足りる |
| Uptime Kuma | 人気だが設定がUI/DB内。外部監視はHealthchecks.io、履歴はBeszelで足りる |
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
