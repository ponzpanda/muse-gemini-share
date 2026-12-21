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

### 3) インストール（到着日）
1. BIOS: AC復帰=電源ON、Wakeup on LAN=有効、管理者パスワード未設定確認（到着チェックリスト参照）
2. インストーラUSB＋seed USBを挿し、F12でインストーラUSBから起動
3. GRUBで `e` を押し、linux行末に `autoinstall ds=nocloud` を追加して起動
   （追加しない場合は確認プロンプト `Continue with autoinstall?` が出る。yesで続行可）
4. インストールはディスク全体を消去する（directレイアウト、LUKSなし）
5. 再起動後、seed USBを抜く（再インストール誤爆防止）

### 4) 初回起動後
1. ルーターのDHCPリースからMACを確認し、<reserved-ip>で予約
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

## 調査方法
browser.search／Parallel／RustXNG併用（2026-12-21）。RustXNGは今回関連性の低い
結果が多く、採用判断の根拠には使っていない。単独ソース依存はしていない。
