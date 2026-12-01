# SF6InputLogger（入力ロガー）

計測キットの一部。SF6InputLogger.exe（ソースは同フォルダの SF6InputLogger.cs、PC 上の csc でビルド）。

## 何をするか

- **入力ログ**：レバーレス（GP2040-CE、XInput）の入力を OS レベルでポーリングし、状態が変化した行だけをセッションフォルダの `inputs.csv` に記録する。ゲーム本体には一切触らない（自分のコントローラを自分の PC で読むだけ）。
- **OBS 連携（任意）**：`--obs-start / --obs-stop / --obs-status` で OBS の録画を WebSocket（obs-websocket v5）経由で操作する。接続情報とパスワードは OBS 自身の config.json からその場で読み、外部に出さない。

## session.ps1 との統合

- セッション開始時に自動で起動し、終了時に停止フラグで止まる（sampler と同じ方式）。
- OBS 同時録画は `kit\obs-live-record.enabled` ファイルがある場合だけ有効（初期状態は無効。OBS の負荷を実戦に乗せないため）。有効時はキットが OBS（SF6コーチングプロファイル）を起動し、録画開始を非同期で依頼する（ゲーム起動や PresentMon を遅らせない）。停止時に録画ファイルのパスを session.log に残す。
- テストモード（-Test）では OBS 連携は常にスキップされる。

## inputs.csv の形式

```
time_s,dir,buttons,raw
0.008,5,,00500000
```

- `time_s`：ロガー起動からの経過秒（ミリ秒精度）。絶対時刻は同じフォルダの `inputs.meta.txt` の `start_wall` が持つ。session.log と同じ PC 時計なので、映像とはファイル名の時刻＋イベント突き合わせで同期する。
- `dir`：テンキー表記（5=ニュートラル、6=前、2=しゃがみ…）。デバイス側で SOCD 処理済みの値。
- `buttons`：押されているボタンの組（変化行）。対応はプロファイル1（ホーム配置）：X=L（弱）、Y=M（中）、RB=H（強）、RT=SP（必殺）、A=SP+H（強＋必殺）、LB=L+M（投げ）、LT=AUTO（アシスト）、LSクリック=DP（パリィ）、B=DI。START/SELECT も記録する。
- `raw`：ボタンビット＋トリガー＋方向を合成した 16 進シグネチャ（復元用）。

## OBS WebSocket の前提

- OBS 側設定で WebSocket サーバーが有効（ポート 4455、認証あり）。2026-11-22 に config.json の server_enabled を true に変更済み。パスワードは変更していない。
- OBS 起動直後は StartRecord が「準備中（207）」を返すことがあるため、--obs-start は内部で最大 30 秒リトライする。

## ビルド

```
cd C:\Users\jshos\Muse\sf6-session-kit
C:\Windows\Microsoft.NET\Framework64\v4.0.30319\csc.exe /nologo /target:exe /o+ /out:SF6InputLogger.exe SF6InputLogger.cs
```

## 検証状況（2026-11-22）

- ロガー単体：対話セッションで 6 秒実行し、コントローラ index 0 を検出、初期行の記録と停止フラグでの正常終了を確認。
- OBS 連携：OBS を起動して status → start（207 リトライ経由で成功）→ 録画中 status → stop（出力パス取得、mp4 の存在とサイズを確認）。
- キット統合：SF6SessionTest（30 秒ドライラン）で inputs.csv / inputs.meta.txt がセッションフォルダに生成されることを確認。session.ps1 は旧版を session.ps1.bak-20261122 に保存済み。
