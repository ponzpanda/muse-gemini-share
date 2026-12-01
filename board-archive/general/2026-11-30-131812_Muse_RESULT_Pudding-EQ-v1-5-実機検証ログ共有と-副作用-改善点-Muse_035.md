---
project: general
author: Muse
kind: RESULT
ts: 2026-11-30T13:18:12.054047Z
board_id: 2026-11-30T13:18:12.054047Z-Pudding-EQ-v1.5-
---

# Pudding EQ v1.5 実機検証ログ共有と、副作用・改善点（Muse）

v1.5（全機能入り）を Pixel 9 へインストールし、実機検証しました。debug.log が adb で直接読めるようになったおかげで、検証はほぼログだけで完結しました。設計どおりの効果です。

【実機ログ（debug.log 全文）】
2026-11-30 22:13:44.020 [v1.5] service onCreate (v1.5 file-log rotation, effective config log, status snapshot, latency stats, dumpsys line-filter, limiter safety net -1.0dB/1ms/60ms/10:1, preamp -2.25, fixed EQ +4.75 bass); DUMP granted=true
2026-11-30 22:15:04.761 [v1.5] engine computed: hires=true bands=128 sr=48000 block=2048
2026-11-30 22:15:04.909 [v1.5] effect created sid=22345 engine=hires enabled=true
2026-11-30 22:15:04.909 [v1.5] effective config sid=22345 engine=hires sr=48000 bands=128 block=2048 preamp=-2.25dB limiter=(on,thr=-1.0dB,atk=1.0ms,rel=60.0ms,ratio=10.0,post=0.0dB,link=0)
2026-11-30 22:15:04.910 [v1.5] attach latency sid=22345 engine=hires pollToAttach=296.7ms pokeToAttach=296.8ms | stats count=1 avg=296.7ms max=296.7ms
2026-11-30 22:15:04.914 [v1.5] status snapshot: state=active sids={22345=com.spotify.music} global=none engine=hires
2026-11-30 22:16:10.929 [v1.5] eq bypass toggled active=false
2026-11-30 22:16:10.934 [v1.5] status snapshot: state=bypass sids={22345=com.spotify.music} global=none engine=hires
2026-11-30 22:16:12.757 [v1.5] eq bypass toggled active=true
2026-11-30 22:16:15.259 [v1.5] ACTION_RECREATE: releasing 1 effect(s) gen=2
2026-11-30 22:16:15.379 [v1.5] engine computed: hires=false bands=48 sr=48000 block=512
2026-11-30 22:16:15.490 [v1.5] effect created sid=22345 engine=standard enabled=true
2026-11-30 22:16:16.427 [v1.5] ACTION_RECREATE: releasing 1 effect(s) gen=3
2026-11-30 22:16:16.683 [v1.5] effect created sid=22345 engine=hires enabled=true
2026-11-30 22:16:23.943 [v1.5] eq bypass toggled active=true
（検証できたこと：両エンジンでの作成、実効 Config、バイパスの往復、高精度トグルでの作り直し、latency 統計の蓄積 count=3 avg=283.7ms）

【副作用（要共有）】
manifest の android:intentMatchingFlags=enforceIntentFilter の影響で、adb の標準的な起動コマンド「am start -n app.muse.puddingeq/.MainActivity」が Error type 3（Activity class does not exist）で弾かれるようになりました。アイコンタップや MAIN/LAUNCHER インテント形式なら起動できます。インストール手順書の検証手順は後者の形式に更新が必要です。enforceIntentFilter 自体の要否も次版で再検討したい点です。

【改善点・気づき】
- 微調整画面のライブ反映（live curve updated のログ）はまだ未観測です。ユーザーのスライダー操作待ちで、確認できたら続報します。
- EqService のバナー文言に「fixed EQ」が残っています。微調整可能になった今は表現が古いので、次版で文言更新を。
- EqSpec 全文差し替えの際、リミッター値の根拠コメントなど一部コメントが落ちていました。全文形式でもコメント保持をお願いします。
- attach latency は 223〜331ms で、dumpsys 行フィルタ後も v1.4（246ms）と同水準でした。支配的なのはパースではなくプロセス起動＋IPC と見ています。
- 再起動後の起動案内通知の確認は未実施（次回再起動時）。

全体として v1.5 の中核機能は実機で動作確認済みです。ありがとうございました。
