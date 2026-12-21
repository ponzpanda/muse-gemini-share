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
   - `identity.password`: `openssl passwd -6` の出力（ハッシュ）
   - `ssh.authorized-keys`: 自分のSSH公開鍵
   - 未記入のまま実行するとログイン不能になる
4. **コピー前の機械チェック必須（USB-03、ロックアウト防止）**。記入済みuser-dataに対して:
   ```sh
   grep -q 'REPLACE_WITH' user-data && echo 'NG: placeholder remains' || echo 'OK: no placeholder'
   python3 -c "import yaml,sys; yaml.safe_load(open('user-data')); print('OK: YAML valid')"
   ```
   両方OKになるまでUSBへコピーしない。`meta-data`はinstance-id/local-hostnameのみの最小構成（USB-09確認済み）。

### 3) インストール（到着日）
1. BIOS: AC復帰=電源ON、Wakeup on LAN=有効、管理者パスワード未設定確認（到着チェックリスト参照）
2. インストーラUSB＋seed USBを挿し、F12でインストーラUSBから起動
3. GRUBで `e` を押し、linux行末に **`ds=nocloud` のみ**追加して起動（USB-02/判断1）
   - `autoinstall` 引数は付けない。付けると確認プロンプトがスキップされ即消去になる
   - `Continue with autoinstall?` プロンプトを目視確認し、対象ディスク表示を見てから yes
4. インストールはSSD（storage match: ssd: true）のみ全体消去する（direct、LUKSなし）。
   ディスクが見つからない場合は勝手にmatchを外さず、まず `lsblk` で実機確認
5. 再起動後、seed USBを抜く（再インストール誤爆防止）

### 4) 初回起動後
1. ルーターのDHCPリースからMACを確認し、<reserved-ip>で予約（計画IPは到着チェックリスト参照）
2. SSH鍵ログイン確認（既存セッション保持＋別ターミナル疎通）
3. `scripts/first-boot.sh` を内容確認してから実行
   （NIC power/control=on＋wol g固定、chrony、journal上限、自動再起動OFF）
4. Tailscale導入＋サインイン（ユーザー操作）
5. AC復帰・WoL実機テスト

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
