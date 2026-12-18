# D588/V セットアップ チェックリスト

到着日から稼働までの手順。到着日の用意物・BIOS設定・動作確認テストは
`~/workspace/proactivity/d588-arrival-20261218/D588V-arrival-checklist.md` が正本。本書はその先（OS導入以降）を扱う。

全体設計は同フォルダ `PIPELINE.md` 参照。

## Phase 0: 到着日（到着チェックリスト参照）
- [ ] 外観・同梱物確認、Windows起動確認（個人情報は入れない）
- [ ] BIOS: 管理者パスワード未設定確認、「AC通電再開時の動作」=「電源ON」、Wakeup on LAN 有効、CPU/RAM/SSD認識確認
- [ ] ハブ（TL-SG105S等）経由でLAN接続。構成はルーター→ハブ→ゲーミングPC＋D588/V
- [ ] Bluetooth有無を確認（Gadget SDK初回BLEペアリング用。なければUSB子機の要否を判断）
- [ ] linux-host-price-watch はPhase 3合格まで保留/低頻度扱い（合格後に正式停止）

## Phase 1: OS導入（ユーザー＋Muse）
- [ ] Ubuntu Server（LTS）導入。デスクトップなし、OpenSSH Server入り
  - ホスト名・ユーザー名・パスワードは導入時に決める（パスワードはチャットに書かない）
  - **LUKSフルディスク暗号化はなし**（無人起動完了を必須条件とする。AC復帰・WoLでパスフレーズ待ちに止まるため）
  - ディスク全体を使用。将来の再導入に備え、パーティション構成を記録する
- [ ] 静的IP設定（ルーター側DHCP固定 or 本体固定。どちらにしたか記録）
- [ ] SSH疎通確認 → Museへ連絡。以降はClaude担当
- [ ] SSD SMART確認（使用時間・総書き込み量・代替処理済みセクタ）を記録

## Phase 2: 基盤整備（Muse担当）
- [ ] SSH鍵ログイン化、パスワード認証OFF、rootログイン禁止
  - 変更後に `sudo sshd -T | grep -E 'passwordauthentication|permitrootlogin'` で実効設定を確認（ssh.socket / sshd_config.d の優先に注意）
  - 既存SSHセッションを開いたまま、別ターミナルで鍵ログイン疎通を確認してから閉じる（ロックアウト防止）
- [ ] Tailscale参加（サインインはユーザー操作）。SSHはTailscale内＋LAN内のみ許可
- [ ] 自動更新設定（セキュリティ更新自動。再起動は低ボラ帯固定 JST 06:00-08:00 か、自動再起動OFF＋週次メンテ窓。どちらか決めて記録）
- [ ] 時刻同期（chrony/systemd-timesyncd）。コレクターのタイムスタンプ精度に直結するので必須
- [ ] ログ基盤: 専用フォルダ＋ローテーション＋上限。高頻度ログはtmpfs（size=256M等の明示上限付き）/バッファリング
- [ ] 監視: ディスク80%警告、温度、死活、コレクターheartbeat。異常時のみ報告
- [ ] 省電力: powertop --auto-tune のservice化、ガバナーpowersave、C-state/ASPM確認
  - NICの `power/control=on` 維持＋ `ethtool -s <iface> wol g` をpowertop適用後に固定するunit/udevルール
  - 適用後にWoL実機テスト＋24時間WS連続性テスト
- [ ] 設定一式をGit管理開始（秘密情報は含めない）

## Phase 3: 実機テスト（ユーザー立会い）
- [ ] AC復帰: 電源ケーブルを抜いて30秒→挿し直すと自動起動するか
- [ ] WoL: シャットダウン状態からWake-on-LANで起動できるか
- [ ] 再起動後にSSHで入れるか、全サービスが自動起動するか
- [ ] ゲームPCを切った状態で常駐サービスが回り続けるか

## Phase 4: サキヨミ1秒コレクター移行（Muse担当、欠落なし優先）
- [ ] VM側と本機側の出力IP異同・出力先DB/ファイル完全分離を確認（同一WAN IPなら429/IP制限対策）
- [ ] 両機chrony同期・タイムスタンプずれ<500msを確認
- [ ] コレクターを本機に配置（先物WS /public・/market分離＋spot RESTフォールバック構成を移植）
- [ ] 本機側shadow EXP出力は独立パス（dry-run/staging）へ分離（二重計上防止）
- [ ] ログ上限・最大稼働・残留掃除・heartbeat を付けて常駐化
- [ ] VM側と並行稼働24〜48時間、ユニーク1秒バケット/重複除外カバレッジで突き合わせ
- [ ] 本機側がゴールデン欠落5%未満＋単一最大連続欠落60秒未満（ゴールデン帯）を確認してVM側停止
- [ ] 14日/30〜40日データ結合時刻（seam）を定義してから切替。VM停止後にshadow EXPを本番パスへ切替
- [ ] shadow EXP の事後評価（6時間ごと）が途切れていないか確認
- [ ] 本番発火ルール・しきい値には触れていないことを確認（凍結維持）

## Phase 5: T3 Code / agy 導入（サインインはユーザー操作）
- [ ] T3 Code 導入、コード6プロジェクト登録（router/hardware-watchは提案のみ）
- [ ] Antigravity サインイン（ユーザー本人操作。OAuthは代行しない）
  - ヘッドレス手順: `ssh -L` ポートフォワードでOAuthコールバックを返す（device code方式が使えるかも確認）
  - keyring不在時の認証ファイル保存先・パーミッション（600、Git管理外）を特定して記録
  - `loginctl enable-linger <user>` またはシステムunit化で、SSHログアウト後も常駐が続くことを確認
- [ ] rules/skills 読込を実測確認（user_global、swarm-budget、defect系スキル）
  - 注意: T3 provider は別プロファイルの settings.json を書き直す。permissions が引き継がれない前提で確認する
- [ ] Supervised既定を確認。権限を緩める変更はユーザー承認必須
- [ ] スレッド起動ブリッジ疎通: Muse→SSH→T3スレッド起動→.result.json回収→検算、を1件通す
- [ ] 枠残量をプログラムから読めるか実測。読めなければユーザー申告運用を継続
- [ ] board.json の hosts.linux-sff を実稼働状態へ更新（秘密情報は書かない）

## Phase 6: 探索ループ移行（Muse担当）
- [ ] 排他切替: VM側timer/cron完全停止確認 → 状態・データのSHA-256前後照合 → manifest再生成 → 本機起動
- [ ] ループ本体・データ（発見窓/ホールドアウト/vision243）を移行。停止操作は `systemctl stop` に統一
- [ ] 設計文書を触ったら manifest 再生成 → 起動確認（順序厳守）
- [ ] チャンク実行を systemd timer / cron 化。連続失敗3回で即終了・報告
- [ ] Gemini成功60回/日上限＋402クールダウン維持を確認
- [ ] ローカル9B段が無効のままであることを確認（自動復帰させない）
- [ ] ホールドアウト分離・照会予算・OHLCV-GA照会凍結が維持されているか確認

## Phase 7: exchange/2 回収デーモン
- [ ] Drive outbox-v2/ ＋ GitHub 新規 .result.json の定期回収を常駐化
- [ ] 冪等管理（task_id+sha256キー）と、board.json競合時は強制上書きせず停止して通知する挙動を実装
- [ ] 24hソーク（取りこぼし・二重処理なし）を確認
- [ ] exchange/1 からの切替判断をユーザーへ提示

## Phase 8: 稼働安定後
- [ ] Gadget SDKでD588/Vをガジェット登録（初回BLEペアリング、認証ファイルは本機1台で保持・600・Git管理外）。異常・欠落・agy完了通知の疎通確認
- [ ] 1週間稼働レビュー: 稼働率、コレクター欠落率、ディスク、温度、電気代目安
- [ ] linux-host-price-watch 正式停止可否をユーザー判断（Phase 3合格までは保留/低頻度）
- [ ] RAM 32GB増設（DDR4 UDIMM 8GB×2）の要否を負荷実測で判断
- [ ] バックアップ復旧手順を1回テスト（設定clone→サービス起動まで）

## 線引き（全Phase共通）
- サインイン/OAuth/課金操作はユーザー本人のみ。Museは代行しない。
- 権限を緩める変更（自動承認拡大、公開範囲拡大、パスワード認証有効化等）はユーザー承認必須。
- PC側既存agy環境は勝手に触らない。
- 購入・入札・カート追加はしない。部品が要る場合は候補提示まで。
- SF6の時間帯（19〜24時）に重い移行・再起動を入れない。
