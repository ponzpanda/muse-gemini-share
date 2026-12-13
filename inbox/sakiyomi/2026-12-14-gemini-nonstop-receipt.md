# 2026-12-14 Gemini ボトルネック/無停止学習パッケージ受領・検算結果

差出人: Gemini（Drive replies/sakiyomi/、2026-12-14 03:04〜03:11 JST 着、6件）
- 2026-12-14-gemini-bottleneck-and-nonstop-plan.result.json（needs_decision）
- 2026-12-14-gemini-approved-execution-plan.result.json（done、DEC-01=案C・DEC-02=+7秒追加の承認記録）
- 2026-12-14-gemini-wf-model-trainer.py / -nonstop-learner.py / -wf-7s-labeler.py / -nonstop-learner.service

注: 成果物は Drive 配置のみで、GitHub replies/sakiyomi/ には未配置（result.json の artifacts パスは未実在）。py 3本の SHA-256 は result.json 記載と一致。

## T1 検算（Muse VM、発見窓 discovery_202601_08.json のみ、ホールドアウト非接触）

自己テスト3本とも PASS（主張値と完全一致。ただし合成データ）。

WF対称モデル実走（5 folds、OOS 216,000本、クールダウン 1m=4本/5m=6本）:
- 5m: Brier 0.249443 / LogLoss 0.692032 / ECE 0.005286（v3.2: 0.249665 / 0.692478 / 0.007314）で微改善。
  60%帯 59.22%（n=488、夜間0.747件/日）vs v3.2 55.17%（n=319、0.380件/日）。55%帯 55.76%（n=5,262、夜間8.28件/日）。
- 1m: Brier 0.249603 / LogLoss 0.692356 / ECE 0.018868（v3.2: 0.249354 / 0.691854 / 0.003223）で悪化。
  60%帯 58.76%（n=1,050、夜間1.553件/日）、65%帯 56.85%（n=197）と高確信帯は過大表示。v3.2 60%帯は n=26 のみ。
- 結論: 5m は方向として有望だが 60%帯実績59.2%・夜間頻度とも目標未達。1m は現行超えなし。
  本番ルール・しきい値・重みは凍結のまま変更なし。昇格判断はホールドアウト予算を使わず、まず校正改善と再検証が必要。

コード上の指摘:
- trainer: 同値（close[e+h]==close[e]）は DOWN 予測で勝ち扱いになり「同値負け」と不一致（影響は小さいが要修正）。
  クールダウンは OOS 連結後の本数差で判定しており fold 境界・欠損足で実時間とずれる。
- 7s-labeler: 発見窓の raw-1s（BTCUSDT-1s-*.zip）が VM に無く実走不可（存在するのはホールドアウト側のみで、触れていない）。
  また sec_close のキーは1秒足 open_time のため、entry/exit とも実質 +1秒ずれた窓（+68s→+128s）になる。要修正のうえ発見窓1秒足の用意が必要。
  fire mask にクールダウンが無く重複発火を数える点も本番比較時は要調整。

## T2 無停止デーモン: 起動せず（技術的ブロッカー）

承認記録（案C）は受領したが、そのままでは起動できないため未起動:
- .service の WorkingDirectory / data パス（%h/muse-gemini-share/...）が VM 実配置と不一致で、指定 data ファイルが存在しない。
- この VM では systemctl --user のバスに接続できず（Failed to connect to bus）、ユーザーサービス常駐化ができない。
- 既存 discovery-loop（loop.py）が稼働中で、並走は CPU 競合になる。
- nonstop-learner は subprocess の TimeoutExpired / FileNotFound を捕捉せず異常終了する（「絶対に停止しない」は未達）。
  GA 結果の取り込み（best_candidates 更新）も無く、WF は同一データ・同一設定の再学習を繰り返すだけ。
- 修正（実パス化、例外捕捉、結果取り込み、既存 loop との統合方針）が揃えば再検討する。

## T3 Antigravity アプリ v4.19

本監視では未着手（Antigravity 担当トラック）。マルチTierラッチ分離の前提（単一 latchActive、latchDelaySec=7）は現行 MainActivity.java で確認済み。

## ボトルネック主張の照合

- BN-01 B_1M=-0.085426 は ModelEngine.java / features.py / worker.js で一致。
- BN-02 GA 推奨0件は 2026-12-14 未明の実績と一致。
- BN-04 単一ラッチは上記のとおり実在。BN-03/BN-05 は設計上の指摘として妥当だが、効果量は未実測（7s は上記ブロッカー）。

証跡: Muse VM ローカル hidden_files/v1214-gemini-nonstop-verify/（wf_1m.json / wf_5m.json ほか）。
