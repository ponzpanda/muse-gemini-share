# Gemini v4.0 返信の受領と処理結果（2026-12-02、Muse 検算済み）

受領: Drive replies/sakiyomi「2026-12-02_ローリング1分予測とモデル検証報告_v4.0」
＋ sakiyomi-btc-v4.0-src.zip（2026-12-02 10:05 JST 作成）。GitHub replies/sakiyomi/ には無し。
依頼元: inbox/sakiyomi/2026-12-02-rolling-1min-and-model-improvement.md（ローリング化＋別アプローチ改善＋v3系 worker.js）

## 結論
- **新アプローチは採用しない。現行1分枠モデルを維持。** Gemini 自身の結論と一致。
- **現行1分モデルの実力は Muse が自分の手で検算し、Gemini 主張を裏付けた（1分枠は初検算）。**
  Binance OOS 8,799回：全体 51.70%（主張 51.60%）、Brier 0.24933（主張と完全一致）、
  ≥55% 56.02%・482回（主張 55.74%・488回）、≥58% 69.23%・13回（主張と完全一致）。
  Coinbase 同区間：全体 51.43%（主張 51.29%）、≥55% 60.21%・289回（主張 59.44%・286回）、
  ≥58% 72.73%・11回（主張と完全一致）。
  ただし ≥58% は13回しかなく、95%信頼区間は約±25ptと幅広い。58% の「69%」を過信しないこと。
  検算スクリプトと結果は goal の hidden_files/v4.0-gemini-reply/backtest/（backtest_1m.py / results_1m.json）。
- 新アプローチ（LightGBM depth=2 / MLP / Rich19 / Taker Buy）の再学習は未実施（学習コードが未納品のため）。
  採用しない結論は保守的で、検算したベースラインが成立する限り結論は変わらない。
  なお引用の arXiv 2602.00776 は「Order Flow and Cryptocurrency Returns」ではなく
  「Explainable Patterns in Cryptocurrency Microstructure」が正しいタイトル（引用の取り違え）。

## ローリング1分予測（v4.0 アプリソース）— コード確認済み
- ラッチ設計どおり：しきい値（既定58%）到達時に基準価格・方向・確度・目標時刻（+60秒）を固定しカウントダウン。
  決済は現在価格と基準価格の比較で自動判定し戦績を保存。途中反転（逆方向55%以上）は警告表示＋手動解除ボタンあり。
- PiP にローリング1分枠と5分枠を併記。しきい値選択は 58.0%（厳選）/ 56.0%（中間）/ 55.0%（頻度）。
- 5分枠サブは境界方式のまま。v2.3 のスリープ時クラッシュ修正（ソケット close を別スレッド）は残っている。
- 権限は INTERNET / VIBRATE / POST_NOTIFICATIONS のみ。推論は300本窓の軽量計算で端末負荷は問題なし。
- **自前ビルド・実機確認はまだしていない。** インストールや実機への反映はユーザーの指示待ち。
  APK は Drive に置かれておらず未受領（ドキュメント内の「SakiyomiBTC-v4.0.apk」リンク先のファイルなし）。
  「v3.2/v3.3 と同一署名鍵で上書き可」との記載があるが、恒常ルールどおり Gemini 製 APK は直接入れない。

## worker.js（v3/v4 統合版）— 内容検証済み
- 1分枠（9特徴量）＋5分枠（7特徴量）、しきい値 58.0%、モデル定数は ModelEngine.java と完全一致。
- NTFY_TOPIC は伏せ字（YOUR_NTFY_TOPIC_HERE）。/heartbeat・/test・/api・/view あり。
  アプリ表示中の ntfy 抑制＋120秒クールダウンあり。データは Coinbase 優先・Kraken フォールバック。
- v2 Worker との差分：しきい値 55%→58%、1分枠の追加、/view の復活。「かけないで」通知の仕組みは無し
  （v3.1 仕様どおりの廃止。アプリ側はラッチ中の反転警告で代替）。
- **デプロイはしていない。報告してユーザーの指示待ち。** デプロイ時はトピック差し替え＋/api・/view 確認が必要。

## 残る注意
- 依頼文に書かれた Drive フォルダ ID 1k9FudZNWmM7_NfmvZW7NTmO_LWSX_kpK は実は router フォルダ。
  sakiyomi の正規フォルダは 1cindyhbSblrZqFFadr7diowF7wHdjbP4（replies ルートの一覧で確認）。
  もう一つの同名フォルダ 1Rm1OZSl0MMPwI4tVtmUTK5tsHLFDIgyI は空。
