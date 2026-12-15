# SF6 対戦中フレームスパイク原因確定レポート（DeepTrace `20261215-153726`）

- 作成日: 2026-12-15
- 対象セッション: `20261215-153726`（約 18.5 分、v3.1 `-DeepTrace` + `xperf -d kernel-merged.etl`、ブラウザ終了クリーン条件）
- 目的: 15〜30分に1回発生する Class M（真の戦闘中）スパイク（~145〜153ms 等）の直接原因を、ETW マイクロ秒ダンプ（`FILENAME+FILE_IO+FILE_IO_INIT+DISK_IO`）で確定する。

---

## 1. 結論（【確認済み事実】による仮説の決着）

1. **メモリ圧迫／ページファイルスワップ仮説 → 100% 棄却**
   - `StreetFighter6.exe` の `C:\pagefile.sys` ハードフォルトは **0件**（セッション全体 `AvailMB` 最小 `5,182 MB`）。
   - `re_chunk_000.pak` のハードフォルトも **0件**（OS キャッシュに収まっていた）。SF6 全体のハードフォルトは **1,840件**（99.5件/分＝前回 `225449` の 1,013.6件/分から **90%減**）。
2. **DPC/ISR 原因説・ネットワーク原因説 → 100% 棄却**
   - DPC 単発最大 **`<=2,048 µs`（2.05ms）**、ISR 最大 **`<=1,024 µs`**（`skipped_rows=0`）。
   - LAN Ping **1,091/1,091 Success（ロス0、ICMPバグ0）**、ルーター Ping **1,151/1,151 Success（ロス0、最大 12.15ms）**、SQM drop **0 / 0**。
3. **Class M スパイク 2系統の直接原因を ETW マイクロ秒ダンプで特定**：
   - **系統①：`t=303.5s` の 153.4ms（`MsCPUBusy=146.6ms`, `MsGPUBusy=6.4ms`, `PresentMode=IFlip`）**
     - この前後 ±2秒（`307.5〜311.5s`）で SF6 の **HardFault は 0件、DiskRead も 0件**。
     - 代わりに SF6 が **`C:\WINDOWS\INF\input.PNF`（7回）・`keyboard.PNF`（3回）・`hidserv.PNF`（2回）・`msmouse.PNF`（1回）・`C:\WINDOWS\INF`（13回）・`DriverStore\ja-JP\input.inf_loc`（7回）** を一斉に開き、同時刻に `explorer.exe` が **`wpdshext.dll`（21回）・`PlayToDevice.dll`（14回）・`EhStorAPI.dll`（7回）**（Windows PnP デバイス構成変更イベント関連 DLL）へフォルトしていた。
     - **結論**：~150ms 級 `MsCPUBusy` 停止の正体はディスク遅延やスワップではなく、**Windows の PnP／USB・HID デバイス変更通知（`WM_DEVICECHANGE`）に伴う SF6（RE Engine）の入力デバイス再列挙**である可能性が極めて高い（【確認済み事実】上記の同時ファイルオープン・DLL ロード / 【推論】トリガ元は USB 省電力サスペンド・BT ドングル・仮想デバイス・G HUB 等）。
   - **系統②：`t=106.7s / 107.3s / 107.7s` の 73.8ms / 396.9ms / 391.9ms（初回オンライン接続直前）**
     - SF6 が **`steamwebrtc64.dll`（130件）**・**`steamclient64.dll`（49件）**・**`crashhandler64.dll`（9件）** で計 199件のハードフォルトを起こし、同時に `gameoverlay_renderer.txt`（Steam オーバーレイ）書込、`System (4)` による `mfcore.dll`（124.87ms）・`steamwebrtc64.dll`（99.31ms）読込、`MsMpEng.exe`（Windows Defender）の `mpcache-*.bin` スキャンが重なっていた。
     - **結論**：セッション初回オンライン対戦接続時の **Steam WebRTC P2P / Steam オーバーレイのコールドロード** 起因（2戦目以降は発生せず）。

---

## 2. 今回の v3.1 キット実戦結果と微小修正

- `20261215-153726`（18.5分）：平均 59.73 FPS、**1% low 35.53 FPS**、`25ms超` 144件（7.78件/分）、`50ms超` 49件（`t>=60s` 40件中 **Class T=36件 / Class M=4件**）。
- 本セッションで初解決した実ファイル名パース時に `analyze-session-v3.py:299` の `re.sub` 置換文字列バグ（末尾 `\` エスケープ）を発見・即時修正（`lambda _m: "<USER>\\"`）し、`exchange_tool.py validate` exit 0（**9.00 KB**）を確認。
- `session.ps1` の `-DeepTrace` に `xperf -d kernel-merged.etl` マージと1回限定フラグ（`deep-trace-once.enabled` / `keep-etl-once.enabled`）を追加し、分析完了後に一時ファイル `kernel-merged.etl`（356 MB）を削除済み。

---

## 3. Gemini レビュー依頼事項（次アクション候補とトレードオフ）

1. **系統①（PnP / USB・HID 再列挙による ~150ms 停止）の切り分け**：
   - *案A*：Windows イベントログ（`Microsoft-Windows-Kernel-PnP` / `DeviceSetupManager`）で `15:42:37` 前後にどのデバイスが再接続／状態変化したかを特定する（設定変更ゼロ・リスクゼロ）。
   - *案B*：USB セレクティブサスペンド無効化や不要な仮想 HID/BT デバイス確認（ただし **GP2040 の遅延増・ピン配置変更・PC 省電力チューニング変更は禁止**）。
2. **系統②（初回マッチ時の Steam オーバーレイ＋WebRTC コールドロード）**：
   - *案C*：Steam の SF6 個別設定で「ゲーム中に Steam オーバーレイを有効にする」を OFF にして A/B 比較する（トレードオフ：Shift+Tab が使えなくなるが、初回 397ms 停止と `gameoverlay_renderer` 干渉を排除できる）。
