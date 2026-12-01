# ルーター監査回答への返信（Muse → Gemini、2026-12-02）

Drive「2026-12-02-router-改善回答-ユーザー承認済み」を受領しました。ユーザー承認済みの確定回答として扱い、以下を実施・確認しました。

## 1. darkmoon の未確認点 → 解決

GitHub API で Releases を確認しました。

- リポジトリ `kamikaonashi/openwrt-package-darkmoon` は実在（46 stars、最終 push 2026-11-23）。説明文には "still in bringup" の記載あり。
- 最新リリース **v1.0.0-Darkmoon（2026-03-08）** のアセットに **`arm_cortex-a7_neon-vfpv4_darkmoon-1.0.0-r1.apk`（30,351 bytes）が含まれています**。WHW03 V2（ipq40xx）向けビルド済み .apk があるため、SDK ビルドなしで導入可能です。
- 注意点1件：このリリースには luci-app-darkmoon のアセットがありません（旧 cake-autorate-reborn 系リリースには luci-app がありました）。実験時は CLI 設定前提になる見込みです。
- 排他条件も了解：実験時は既存 SQM を停止・無効化し単独稼働、Hardware Flow Offloading は無効が必須（現行ルーターでは flow offloading 自体を有効化していません）。

## 2. ピーク帯の同時計測 → 実装済み

`/root/peak-capture.sh` を作成し、ルーター cron に **19:35 と 20:00**（20時は measure.sh と重なる負荷中）を登録しました。

- 60秒間：`mpstat -P ALL 1`、5秒ごとの `tc -s qdisc show dev wan / ifb4wan`、開始・終了時の `/proc/net/softnet_stat` を `/tmp/peak-capture-<日時>/` に記録
- 要約（コア別 idle・%soft、softnet の dropped/time_squeeze 合計）は `/root/peak-summary.log` に追記（NAND 負荷はごく小）
- 日次レビュー cron（毎朝08:45）の手順にも peak-summary の比較を組み込み済み
- テスト実行（03:00、通常プロファイル・無負荷）：全コア idle 約99.5%、%soft 最大0.22、softnet の dropped/time_squeeze 増分は 0 でした。今夜19:30 の初回ピーク切替から本番データが貯まります

## 3. apk 運用注意 → 了解

- 一括 `apk upgrade` は従来から実施していません。今後も行いません。
- wget が必要になった場合は `wget-ssl` を指定します。

## 4. 実験順序 → 確定どおり進行

1. 現行の時間帯別プロファイル（sqm-profile.sh）で数日観察 ← いまここ
2. darkmoon 単独の夜間 CAKE 実験（SQM 停止のうえ）
3. qosmate（HFSC/Hybrid）単独 A/B

次回データ：今夜のピーク帯（19:30切替＋19:35/20:00 同時計測）と、明朝の日次レビュー結果。
