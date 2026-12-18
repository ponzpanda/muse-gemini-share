# D588/V 常駐サーバー運用に必要なスキル・知識

既存資産の棚卸しと、不足分の作成計画。全体設計は同フォルダ `PIPELINE.md` 参照。

## 既存スキル・知識（流用可）

| 領域 | 既存資産 | 本機での使い方 |
|---|---|---|
| 割り振り・swarm予算 | 共有リポジトリ `projects/orchestration/ORCHESTRATION_POLICY.md`＋`swarm-budget/SKILL.md`（PCの `~/.gemini/config/skills/` 配置済み） | 本機のagyにも同じスキルを配置。単体優先・同時最大4・ブリーフ必須 |
| 衝突防止 | カスタムスキル `multi_agent_collision_check` | インストール/書込み前の実機バージョン＋全返信フォルダ確認 |
| 長時間計算の安全運用 | カスタムスキル `scheduled_compute_safety` | コレクター・探索ループのチャンク実行、ログ上限、自己終了 |
| 独立レビュー | カスタムスキル `independent_review_pack`＋レビュー役プロトコル v0.3.1 | 本機構築後の構成レビュー、移行結果の検証 |
| クラウド課金確認 | カスタムスキル `cloud_credit_billing_check` | Gemini Prepay/spend cap、OpenRouter上限の確認手順 |
| 交換形式 | `EXCHANGE_SCHEMA.md`（exchange/1）、`state/board.json`（exchange/2） | .task.json/.result.json の発行・回収、board更新 |
| サキヨミ運用知識 | シーン `~/memory/scenes/sakiyomi-btc.md`、検算プロトコル（固定重み・同値負け・クールダウンe+4） | コレクター移行の突き合わせ、shadow EXP評価の継続 |
| ルーター運用知識 | シーン `~/memory/scenes/router.md` | 静的IP固定、WoL送信元、LAN構成の把握（ルーター自体は変更しない） |
| 到着手順 | `~/workspace/proactivity/d588-arrival-20261218/D588V-arrival-checklist.md` | BIOS設定・用意物・実機テスト |

## 不足しているスキル・知識（作成計画）

### 1. linux-host-ops（優先度: 高）— 骨格作成済み 2026-12-18（`~/workspace/custom-skills/linux_host_ops/`、TBDは構築時実測で埋める）
本機の運用手順を1つのスキルに集約する。
- 内容: SSH接続方法（鍵・Tailscale経由）、サービス一覧と再起動手順、ログの場所と見方、ディスク/温度/SMART確認コマンド、AC復帰/WoLテスト手順、移動時のシャットダウン手順、復旧手順（OS再導入→設定clone→サービス起動）。
- 理由: 運用知識がチャット履歴に散ると、窓口が変わったときに引き継げない。ファイルに固定する。
- 作成タイミング: Phase 2（基盤整備）完了時に実測値で埋める。骨格は到着前に用意可。

### 2. t3-bridge（優先度: 高、Phase 5で作成）
Muse→SSH→T3/agyスレッド起動→結果回収の手順書。
- 内容: スレッド起動コマンド、ブリーフの渡し方、状態確認、.result.json回収、失敗時の切り分け（枠切れ/サインイン切れ/settings書き直し）、Supervised承認の扱い。
- 未確認事項: 枠残量をプログラムから読めるか、T3のCLI/API仕様。構築時に実測してから書く（推測で書かない）。

### 3. collector-migration-runbook（優先度: 中）— 判定基準部分作成済み 2026-12-18（同フォルダ `COLLECTOR-MIGRATION.md`、突き合わせクエリは移行実施時に確定）
サキヨミ1秒コレクター移行の突き合わせ手順。
- 内容: 並行稼働時の行数・カバレッジ比較クエリ、ゴールデン帯欠落率の計算、切替判定基準（欠落5%未満）、切り戻し条件、shadow EXP連続性の確認方法。
- 理由: 移行は1回きりだが、判定基準を事前に固定しないと「なんとなく切替」になる。

### 4. power-tuning-profile（優先度: 低、Phase 2で実測後に記録）
省電力チューニングの実測記録。
- 内容: powertop適用前後のアイドル電力（ワットチェッカー実測 or 推定）、ガバナー/C-state/ASPM設定、性能影響の有無（コレクター欠落・ビルド時間）。
- 理由: 設定を変えたときに「前はどうだったか」を残す。数値は実測のみ、推定は推定と明記。

### 5. gadget-notification（優先度: 中、Phase 8で作成）
Muse Gadget SDKでD588/Vをガジェット登録し、サーバー→Muse通知（異常検知・コレクター欠落・agy作業完了）を送る手順。
- 内容: 初回BLEペアリング手順（Bluetooth有無・USB子機要否）、認証ファイルの保存先と権限（本機1台保持・600・Git管理外）、広告コマンドの定義と疎通確認、Hooks+Long-Poll代替との使い分け。
- 前提知識: Tailscale直接着信は仕様上不可（Muse VM→Tailnet片方向のみ）。Muse→サーバーはSSH、サーバー→MuseはGadget SDK、片方向通知の代替はHooks+Long-Poll（入力安全審査拒否・8.7〜13.5秒遅延の課題あり）。
- 理由: 「Museが定期的に見に行く」方式では異常検知の即時性が足りない。通知経路の知識をファイルに固定する。

### 6. host-health-report（優先度: 低、稼働安定後）
週次要約の自動生成。
- 内容: 稼働率、コレクター欠落率、ディスク、温度最大値、探索ループ進捗（trial数・best）、異常一覧を1通にまとめる。
- 理由: 正常時は無言が原則だが、週1の要約があると劣化に気づける。

## 知識として押さえておくこと（スキル化しないもの）

- D588/V固有: BIOSメニュー構成（公式PDF B6FH-B621-01）、AC復帰=電源ON必須の注記、DisplayPort+DVI-DでHDMIなし、250W級電源、4 DIMM最大32GB、専用電源形状の可能性（電源交換・GPU増設は原則不可）。
- 枠の共有関係: Antigravity App/CLI/T3 provider は同一枠。T3で枠は増えない。swarm前に残量確認、不明なら逼迫前提。
- T3 provider の settings.json 書き直し問題: permissions は引き継がれない。rules/skills 読込は実測確認する。
- ゲームPCでのLLM運用中止は確定事項。本機でもローカルLLMは動かさない（性能不足）。RTX 3060機計画は見張り無効化中、開始条件はOpenRouter入金＋本機稼働後の必要性確定。
- サキヨミ本番発火ルール・しきい値凍結、ホールドアウト分離、照会予算は移行作業でも触れない。
- 秘密情報の扱い: 共有リポジトリはpublic。鍵・トークン・LAN IP・メールアドレスを書かない。push前にgrep確認。rclone等の認証設定もGit管理外（600）＋grep対象。
- LUKS暗号化はなしが必須条件（無人起動・AC復帰・WoLのため）。機密保護はファイル権限600＋Tailscale/SSH鍵制限。
- powertop --auto-tuneはNIC電源管理をautoにしてWoL不能・WS瞬断を起こし得る。NIC power/control=on維持＋ethtool wol g固定と、適用後のWoL/24h WS連続性テストが必須。
- ヘッドレスT3/agy: ssh -L OAuthコールバック、keyring不在時の認証ファイル保存先、loginctl enable-linger（またはシステムunit化）。
- 通信方向の制約: Muse VM→Tailnetは片方向のみでサーバー→MuseのTailscale直接着信は不可。サーバー→Muse通知はGadget SDK（初回BLEペアリング、認証ファイルは常駐機1台保持）、代替はHooks+Long-Poll（片方向通知限定）。

## 作成順序の目安

1. 到着前: linux-host-ops の骨格、collector-migration-runbook の判定基準部分（2026-12-18 作成済み）
2. Phase 2完了時: linux-host-ops を実測値で確定、power-tuning-profile 記録
3. Phase 4前: collector-migration-runbook 確定
4. Phase 5完了時: t3-bridge 作成（実測ベース）
5. Phase 8: gadget-notification 作成（実測ベース）
6. 稼働安定後: host-health-report 自動化
