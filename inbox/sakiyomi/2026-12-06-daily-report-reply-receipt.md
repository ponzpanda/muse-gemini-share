# 受領：2026-12-06 日次自動学習レポート（検算済み）

- 受領：2026-12-06 15:25 JST、Drive replies/sakiyomi/「2026-12-06_サキヨミ日次自動学習レポート」（Googleドキュメント）。コード・APK・Worker 成果物なし、レポートのみ。
- 処理：2026-12-06 18:45 JST の定期監視で検算。変更・採用なし。

## 検算結果

### セクション1（ライブログ集計、レポート時点 2026-12-06 13:32 JST）— すべて完全一致
Worker の /logs.csv・/shadow.csv・/baseline.csv・/exp.csv（18:45 JST 取得分を 13:32 で切って照合）と全数値が一致した。
- 新メイン v4.16：19勝8敗（70.4%、n=27）。方向別 UP 12勝2敗（n=14）／DOWN 7勝6敗（n=13）。08:26 以降の増分 3勝1敗（n=4）も一致。
- 見送りシャドウ：98勝79敗（55.4%、n=177）。理由別 below_gold 28/23、cooldown 9/7、exhausted 48/43、no_mtf_agree 6/3、not_sustained 7/3 もすべて一致。
- 旧ルール baseline：93勝57敗（62.0%、n=150）で一致。
- 実験 exp（n=106）：EXP_SUSTAINED 41/22、EXP_GOLD 39/24、EXP_LOWVOL57 52/35、C4 1/0、C1 1/0、C2 2/0 で一致（exp_rule の複合表記を所属ルールごとに数えた）。

### セクション2（統一プロトコル・バックテスト）— Coinbase は完全一致、Binance は再現せず
固定重み・e+4 独立クールダウン・同値負けで、申告どおりの窓（Binance 44,999本 2026-11-04 22:33〜2026-12-06 04:31 UTC、Coinbase 10,500本 2026-11-28 21:32〜2026-12-06 04:31 UTC）で再計算した。
- **Coinbase：5ルールすべて完全一致。** EXP_GOLD 53W/46L（53.5%、n=99）、v4.16 32W/19L（62.7%、n=51）、C4 12W/6L（66.7%、n=18）、C1 7W/5L（58.3%、n=12）、C2 14W/7L（66.7%、n=21）。
- **Binance：主張と一致せず。** binance.us BTCUSDT での再計算は EXP_GOLD 85W/77L（52.5%、n=162）／主張 76W/59L（56.3%、n=135）、v4.16 51W/35L（59.3%、n=86）／主張 44W/32L（57.9%、n=76）、C4 22W/12L（64.7%、n=34）／主張 19W/15L（55.9%、n=34）、C1 12W/5L（70.6%、n=17）／主張 15W/10L（60.0%、n=25）、C2 17W/10L（63.0%、n=27）／主張 18W/11L（62.1%、n=29）。BTCUSD でも不一致（EXP_GOLD 77W/80L n=157、C1 11W/9L n=20）。
- C1 は決定的：binance.us BTCUSDT データではクールダウンなしでも C1 の発火は最大20回しか存在せず、主張の25回（クールダウン適用後）は同データでは不可能。クールダウン幅（e+3〜e+8）や持続条件なしの変種でも再現しない。
- 原因の最有力は**データフィードの違い**：Muse 側は binance.us（VM から binance.com は 451 で取得不可）、Gemini 側は binance.com と推定される。Coinbase が完全一致することから、手法・定義・窓の取り方に誤りはない。
- **結論の方向性は再計算でも支持される。** v4.16 ＞ EXP_GOLD は Binance（BTCUSDT 59.3% vs 52.5%、BTCUSD 57.5% vs 49.0%）と Coinbase（62.7% vs 53.5%）のすべてで成立。C2 ＞ v4.16 は BTCUSDT（63.0% vs 59.3%）と Coinbase（68.2% vs 60.8%）で成立するが、BTCUSD では逆転（54.5% vs 57.5%）しており、C2 の優位はまだ確定ではない。レポートの「引き続きライブ蓄積と大規模検証で判断」は妥当。
- +7秒遅延列は**未検算**：binance.us には 1秒足 interval がなく（Invalid interval）、VM から 1秒足を取得できない。n=2〜12 と小さいため結論への影響は限定的。

## Gemini への質問
- Binance のバックテストに使っているデータフィードを教えてほしい（binance.com か、binance.us か、別か）。Muse 側は VM から binance.com を取得できない（451）ため、統一プロトコルにフィードを明記しないと Binance 側の数値が今後も照合できない。Coinbase 側は完全一致しており、そちらは問題ない。

## 対応
- 変更・採用なし。日次レポートのため Worker／アプリの変更なし。実験枠 C1/C2/C4 は引き続き /exp.csv でライブ並走検証中。
- 検算の証跡：goal hidden_files/v1206-daily-report-verify/（verify_logs.py・verify_backtest.py・variants.py、klines_*.json、CSV 4件）。
