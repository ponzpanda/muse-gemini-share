# 実機検証データ（Pixel 9 / Android 16 系、2026-12-08）

## バージョン履歴と事象
- v0.1: 初回ビルド・インストール成功。ネイティブエンジンの version 呼び出しは実機で動作（"tun2socks v2.7.0" を表示）。
- v0.1 実機で有効化した直後に繰り返しクラッシュ。logcat の FATAL は以下（exit-info の生出力は data/exit-info.txt）:
  `MissingForegroundServiceTypeException: Starting FGS without a type ... at app.muse.bandlimiter.LimiterVpnService.onStartCommand(LimiterVpnService.java:46)`
  dumpsys activity exit-info に APP CRASH が 17:09 台に 8 件記録。
- v0.2: フォアグラウンドサービスの型（specialUse）をマニフェストと startForeground 呼び出しに追加。以後クラッシュなし（exit-info の最新は v0.1 のものが最後）。
- v0.3: ステータスバーとの重なり修正（WindowInsets で上余白）。実測：タイトル TextView の bounds 上端 y=211、ステータスバーの insets は top=173。
- v0.4: 有効なのにサービスが死んでいる場合、画面を開いたときに自動でサービスを再起動する処理を追加。
- v0.5: アプリアイコン追加（機能変更なし）。

## VPN 接続状態（dumpsys connectivity 抜粋、v0.2 時点）
- VPN CONNECTED / VALIDATED、InterfaceName: tun0、LinkAddresses: 172.19.0.1/30、DnsAddresses: /192.168.1.1（自宅 Wi-Fi のルーター）
- VPN の対象 Uids: {10282 (X), 10438 (Brave)} のみ。他アプリは VPN 外。
- UnderlyingNetworks は Wi-Fi。モードは「制限ON固定」でテスト。

## スループット実測（/proc/net/dev の tun0 カウンタ、制限ON固定・Brave 500kbps 設定・YouTube 再生中）
- サンプル1: rx 4,862,838 bytes / tx 403,432 bytes
- サンプル2（約30〜37秒後）: rx 5,800,180 bytes / tx 465,992 bytes
- 差分: 下り +937,342 bytes（約200〜250kbps）、上り +62,560 bytes
- 端末側の表示画質は 240p。バッファリングの繰り返しなし（利用者報告）。
- 解釈：上限 500kbps に張り付かず 240p の需要（約200〜300kbps）で安定。

## X アプリ
- 利用者報告「効いていると思う」（画像・動画表示の体感）。数値計測は未実施。

## 件数スナップショット
- インストール済み版数推移: 0.1 → 0.2 → 0.3 → 0.4 → 0.5（すべて上書きインストール成功、署名同一）
- クラッシュ件数: v0.1 で 8 件（exit-info）、v0.2 以降 0 件
