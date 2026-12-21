# D588/V USBインストール一式

作成: 2026-12-21。実書き込みはユーザーのPCで行う（このフォルダは素材置き場）。

## 同梱ファイル
| ファイル | 用途 |
|---|---|
| `nocloud/user-data` | autoinstall設定（要プレースホルダ記入） |
| `nocloud/meta-data` | NoCloud seed用メタデータ |
| `scripts/first-boot.sh` | 初回起動後スクリプト案（SSHで内容確認してから実行） |
| `TOOLS.md` | 採用/不採用ツール表（根拠・出典） |

ISO本体は同梱しない（約2.9GB）。公式から取得しSHA256照合すること:
https://ubuntu.com/download/server （Ubuntu Server 26.04.1 LTS）

## USBの作り方（推奨: 2本構成）
autoinstallは「インストーラUSB」と「NoCloud seed（ラベルCIDATA）」を分けるのが定石。
USBが1本しかない場合は、RufusでISOを書いた後に残り容量へCIDATAパーティションを
作る方法もあるが、事故りやすいので2本目（小容量で可）を推奨。

### 1) インストーラUSB
1. ISOをダウンロードし、公式SHA256SUMSと照合
2. RufusでISOを選択、パーティション構成 **GPT**、ターゲット **UEFI (non CSM)**
3. 書き込みモードはISOイメージモードでよい

### 2) NoCloud seed USB（FAT32、ボリュームラベル `CIDATA`）
1. USBをFAT32でフォーマットし、ラベルを `CIDATA` にする（大文字）
2. `nocloud/user-data` と `nocloud/meta-data` を**ルート直下**にコピー
3. **コピー前に user-data のプレースホルダ2件を必ず記入**
   - `identity.password`: `openssl passwd -6` の出力（ハッシュ、`$6$`始まり）。
     Windows標準には無いのでWSL/Git Bashで生成。**平文パスワードはsudoに必須なので
     秘密管理（パスワードマネージャ等）に控えること（D2-06）**
   - `ssh.authorized-keys`: 自分のSSH公開鍵（`ssh-ed25519`始まり、秘密鍵でないこと）
   - 未記入のまま実行するとログイン不能になる
4. **コピー前の機械チェック必須（USB-03/D2-06、ロックアウト防止）**。
   Windows（PowerShell）で動く版:
   ```powershell
   Select-String -Path user-data -Pattern 'REPLACE_WITH'  # ヒットしたらNG
   Get-Content user-data -TotalCount 1  # 先頭行が #cloud-config であること
   Select-String -Path user-data -Pattern '\$6\$'        # ハッシュ記入確認
   Select-String -Path user-data -Pattern 'ssh-ed25519'  # 公開鍵記入確認
   python -c "import yaml; yaml.safe_load(open('user-data')); print('OK: YAML valid')"  # 要 pip install pyyaml
   ```
   WSL/Git Bashなら `grep -q 'REPLACE_WITH' user-data` 等でも可。
   全部OKになるまでUSBへコピーしない。`meta-data`はinstance-id/local-hostnameのみの最小構成（USB-09確認済み）。
5. **拡張子注意（D2-06）**: Explorerの拡張子表示をONにし、USBルートで `dir` を実行して
   `user-data` / `meta-data` が**拡張子なし**（`.txt`が付いていない）ことを確認。
   `.txt`付きだとcloud-initがseedを読めずautoinstallが不発になる。

### 3) インストール（到着日）
0. **有線LAN接続必須（D2-09）**: packages取得とsecurity更新でインストール中にミラー接続が要る。
   LANケーブルをハブのD588用ポートへ接続してから始める
1. BIOS: AC復帰=電源ON、Wakeup on LAN=有効、管理者パスワード未設定確認（到着チェックリスト参照）。
   あわせてブートモードUEFI・Secure Boot状態・CSMオフを確認（D2-04）
2. **まずautoinstallなしで実測（D2-01）**: seed USBを挿さずインストーラUSBのみで起動し、
   シェル（Ctrl+Alt+F2等）で `lsblk -o NAME,SIZE,MODEL,SERIAL,TRAN,RM,ROTA` を実行。
   対象SSDのmodel/serialを確認し、user-dataのstorage matchをmodel/serial/pathで固定して
   seedを作り直す（暫定は `ssd: true`＋`size: largest`）。USBメモリは非回転と報告され
   `ssd: true`に該当しうるため、この実測固定が安全担保の本体
3. インストーラUSB＋seed USBを挿し、F12でインストーラUSBから起動
4. まず引数なしで起動（CIDATAラベルの自動検出、D2-02）。`Continue with autoinstall?` が
   出なければ、GRUBで `e` を押し、linux行の **`---` の直前**に `ds=nocloud` を挿入して
   Ctrl-X/F10で起動（`---`の後ろはインストール先向け扱いで効かない恐れ）
   - `autoinstall` 引数は付けない。付けると確認プロンプトがスキップされ即消去になる
   - プロンプトは対象ディスクを表示しない可能性がある（D2-01）。yesの判断根拠は
     手順2のlsblk実測で固定したmatch条件と、seed USB以外の内蔵ディスクが想定通りであること
5. インストールは対象SSDのみ全体消去する（direct、LUKSなし）。
   ディスクが見つからない場合は勝手にmatchを外さず、まず `lsblk` で実機確認
6. **完了表示後、再起動の直前に両USB（インストーラ＋seed）を抜く（D2-04）**。
   `shutdown: reboot` で自動再起動するため「再起動後に抜く」では遅く、USB優先の
   ブート順だとインストーラへ戻る。BIOSでSSD（UEFI）がブート順先頭であることも確認

### 4) 初回起動後
1. ルーターのDHCPリースからMACを確認し、<reserved-ip>で予約（計画IPは到着チェックリスト参照）
2. **予約後は再起動して新IPで再SSH（D2-09）**: 予約でIPが変わる場合がある。
   再起動→新IPへSSH→known_hosts警告が出たらホスト鍵が同一か確認してから更新
3. SSH鍵ログイン確認（既存セッション保持＋別ターミナル疎通）
4. `scripts/first-boot.sh` を内容確認してから実行。**LF改行で転送すること（D2-03）**:
   転送後に `file first-boot.sh` と `bash -n first-boot.sh` で確認。CRLFだと
   `set -euo pipefail\r` 等で破綻する。`.gitattributes`でeol=lf固定済みだが
   作業ツリー経由コピーは要注意
   （NIC power/control=on＋wol g固定・assert、chrony、journal上限、自動再起動OFF）
5. Tailscale導入＋サインイン（ユーザー操作）
6. AC復帰・WoL実機テスト（D2-05）:
   - `sudo ethtool <iface> | grep 'Wake-on'` が `Wake-on: g` であること（first-bootでassert済み）
   - `poweroff` 後、**同一LANの別機から** magic packetを送って起動すること
     （Tailscale経由ではmagic packetは届かない）
   - 再起動後も `Wake-on: g` が維持されること。BIOS側WoL/ErP設定は到着チェックリスト参照

## 設計判断メモ
- **LUKSなし**: 無人AC復帰/WoLが必須条件（PIPELINE §8）
- **静的IPはDHCP予約**: MAC判明前なのでautoinstallではDHCP。予約は到着後
- **SSH鍵のみ**: allow-pw: false＋sshd drop-in二重化。実効設定は `sshd -T` で検証
- **powertop無条件適用禁止**: NIC電源管理がautoになるとWoL不能・WS瞬断
- **自動再起動OFF＋週次メンテ窓**: 深夜は米国市場時間と重なるため
- 探索ループは移行しない。移行対象は1秒コレクター＋shadow-cvdのみ
- **locale en_US.UTF-8**（keyboard jp、timezone Asia/Tokyo維持、判断1）: ログ/grep解析の安定化
- **Healthchecks.io外部ホステッド無料枠**をPhase 2〜4で導入（判断2）: 本機停止を外部から検知。
  アカウント作成とチェックURL発行はユーザー操作。ping URLは秘密扱い（共有物に入れない）
- **ntfy.sh暫定通知**: Gadget SDK（Phase 8）までの異常通知はntfy.shへcurl 1行。トピック名は推測困難な文字列にし共有物に入れない
- **uv**: コレクター/shadow用Python環境はuvで固定（システムPythonと分離、Phase 4）
- **zram＋OOMScoreAdjust=-500**: first-bootでzram設定、コレクター/SSH unit作成時にOOM保護（Phase 4）
- **ufw**: first-bootで最小設定（SSH許可＋tailscale0）。DHCP予約後にLANサブネット限定へ絞る
- **restic+rclone直結**: Phase 4前に `restic -r rclone:gdrive:...` で中間ファイルなし暗号化バックアップ

## 調査方法
browser.search／Parallel／RustXNG併用（2026-12-21）。RustXNGは今回関連性の低い
結果が多く、採用判断の根拠には使っていない。単独ソース依存はしていない。
