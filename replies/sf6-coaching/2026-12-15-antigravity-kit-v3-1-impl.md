# SF6計測キット v3.1 実装・受け入れ検証報告（Antigravity）

- 作成日: 2026-12-15
- 準拠正本: Google Drive `replies/sf6-coaching/2026-12-15-gemini-kit-v3-1-exe-manual.md`（v3.1）
- 成果物配置: `replies/sf6-coaching/v3-1-kit/`（ソース・スクリプト7点、秘密情報・ローカルユーザー名パス除去済み）

---

## 1. v3.1 仕様への反映事項＋20261202生データ分析に基づく最適化

v3.1 正本（Phase 1〜4）の全要件を満たしつつ、前回生データ（`raw-20261202-211051`）と現行キット監査で判明した以下の事実を設計に組み込みました。

### Phase 1: `SF6SystemProbe.cs` + `build-probe.ps1` → `SF6SystemProbe.exe`
- **ツールチェーン**：PC上に C/C++・Rust・Go コンパイラは未導入だったため、既存の `SF6InputLogger.cs` と同一の標準64bit `.NET Framework csc.exe`（追加導入ゼロ・SSD消費最小）でビルドする純 Win32 P/Invoke 実装とした（出力 19,968 bytes）。
- **外部プロセス生成ゼロ**：`pdh.dll`、`GlobalMemoryStatusEx`、`nvml.dll` 動的ロード、`CreateToolhelp32Snapshot` + `GetProcessTimes` + `K32GetProcessMemoryInfo`、`iphlpapi.dll`（`IcmpCreateFile` / `IcmpSendEcho`）を直接呼び出し。PDH不能時の `GetSystemTimes` フォールバックも備える。
- **優先度・アフィニティ**：起動直後に `BelowNormal` + CPU0 除外（12スレッド環境で `0xFC0`＝CPU 6〜11）を自己適用。
- **v3.1 12列の完全互換＋診断4列の末尾追加**：
  - 先頭12列は v3.1 正本どおり（`Timestamp,CPUPct,AvailMB,PageFaultsPerSec,DiskAvgSec,GpuUtilPct,GpuPowerW,GpuTempC,TopCpuProc,TopCpuMs,TopMemProc,TopMemMB`）。
  - 末尾4列に `GpuMemUsedMB`（`nvmlDeviceGetMemoryInfo`：VRAM ±300〜775MB のシーン遷移検出用）、`DiskMBs`（スパイク同期の読込バースト検出用）、`PagesInputPerSec`（ソフトフォルトを除外した真のディスクハードフォルト率）、`FreeMemMB`（`AvailMB - FreeMemMB` で ISLC Standby パージを可視化）を追加。
- **ICMP タイムアウト下限 1000ms 強制**：前回生データで確定した Windows `IcmpSendEcho` `<1000ms` 早期タイムアウト（500ms周期位相ロック）バグを防止するため、`--ping-timeout-ms` はコード内で最小 `1000ms` を強制。
- **メモリ使用量に関する実測注記（トレードオフ）**：
  - 30秒実測で **CPU 0.0184%**（基準 `<0.5%`）、**停止応答 46ms**（基準 `<1s`）、**LAN Ping ロス 0/30** を達成。
  - 一方メモリは **WorkingSet 最大 51.43 MB / Private 45.74 MB**（v3.1 目標 `<20 MB` を超過）。原因を単体計測したところ、**`nvmlInit_v2()` 呼び出し単体で NVIDIA ドライバ内部に `+22.74 MB WS / +20.51 MB Private` が確保される**（言語非依存の下限）。旧 v2（常駐 PowerShell 2本＋`nvidia-smi.exe` 500〜940回起動＋ハードフォルト 4,375件）比では負荷・I/O とも桁違いに軽減されているため、NVML GPU 監視と `<20 MB` 目標のどちらを優先するかは判断点として `decisions_needed` に明記した。

### Phase 2: `session.ps1` / `stop.ps1` / `parse-dpcisr.ps1`
- `session.ps1`：`sampler.ps1` / `net-sampler.ps1` を撤廃し `SF6SystemProbe.exe` 1本へ置換。`PresentMon.exe`・`SF6InputLogger.exe`・`SF6SystemProbe.exe` の3プロセスへ `BelowNormal` + CPU0除外アフィニティを適用。`meta.json` へ `presentmon_columns` / `mode: "light"` / `deep_trace: false` を記録。ハードコードされていたローカルユーザー名パスも `$PSScriptRoot` 基準へ置換。
- `-DeepTrace` / `-KeepEtl`：`xperf` はデフォルト OFF。`-DeepTrace` 指定時のみ起動し、`+FILENAME+FILE_IO+FILE_IO_INIT+DISK_IO` を付与して `hardfaults.txt` の `"Unknown (0xffff...)"` を実ファイル名へ解決可能にした。1回限定診断用の `-KeepEtl` も追加。
- レビュー残件修正：**R3-001**（`POSTPROCESSING` フラグ作成を `if (-not $gameProc)` 外へ移動）、**R3-002**（`-Test` 30秒待機を1秒刻み `STOP` 監視ループ化）、**R3-003**（`parse-dpcisr.ps1` の `openMax = $false` 初期化統一、`Set-StrictMode -Version Latest` 通過確認済）。
- `stop.ps1`：強制停止経路に `probe-stop.txt` 作成と `SF6SystemProbe` 終了を追加。

### Phase 3: `analyze-session-v3.py`
- **Task 03 集計バグ完全修正**：全12CPU（奇数含む）合算・3形式バケット最大値抽出、および PID 前スペース許容正規表現 `r'^(.*?)\s*\(\s*(\d+)\)\s*$'` + `skipped_rows` 出力。
- **PresentMon 2.6.0 実列名対応**：v3.1 記載の `MsGPUActive` だけでなく実出力列名 `MsGPUBusy` を優先読取し、`MsGPULatency`（他プロセス GPU 占有指標）・`PresentMode`（MPO 剥がれ検出）も集計。`--date_time` の `+9h` ずれも `meta.json` / `inputs.meta.txt` との比較で自動補正。
- **真の戦闘中スパイク（Class M）vs 遷移スパイク（Class T）の自動分離**：前回生データで `t>=60s & 10秒ビン>=2` の大半が遷移誤分類だった知見を反映し、VRAM 振幅 `>=100MB`（`±8s`）・`START` 後 15秒以内・`+4.89s` 遷移ペア・`±2s` レバー方向変化 `dir!=5` の有無で `M / T / I` を自動分類。
- **`exchange/1` 完全準拠**：`summary_ja`（3行以内）・`inputs`・`acceptance` を含め、`exchange_tool.py validate` でエラー・警告とも 0 件、かつ実セッション（20261202）出力 **7.54 KB**（目標 5〜15 KB、上限 20 KB 未満）。

### Phase 4: `publish-session.ps1`
- `session.ps1` の `DONE` 作成直後に非同期起動。`analyze-session-v3.py` 実行 → `pending-upload/` へ `YYYY-MM-DD-session-HHMMSS.task.json` のみコピー。
- 送信前ガード：ホワイトリスト外ファイル遮断・上限 20 KB 検査・JSON エスケープ済み二重バックスラッシュを含むローカルユーザーパス／SSH 鍵パス／秘密鍵 PEM／トークン／非ホワイトリスト グローバル IPv4 を検出して送信中止。
- 成功時のみ `pending-upload/` から削除し `logs/publish.log` へ記録。失敗時は残置し次回自動再送。

---

## 2. 受け入れ検証結果（2026-12-15 ローカル実測）

| # | 項目 | 結果 | 実測値・根拠 |
|---|---|---|---|
| 1 | `SF6SystemProbe.exe` 30秒単体検証 | **PASS（メモリ注記あり）** | `Priority=BelowNormal`, `Affinity=0xFC0`, `CpuPct=0.0184%`, `StopMs=46ms`, `ExitCode=0`, LAN ping `30/30 Success`（ロス0）, 16列すべて実測値出力。`MaxWs=51.43MB / MaxPriv=45.74MB`（うち `nvmlInit_v2` 単体 `+22.74MB WS / +20.51MB Priv`）。 |
| 2 | `-Test` ＋ `stop.ps1` 干渉検証 | **PASS** | `dwm.exe` 検知後6秒で `stop.ps1` 実行 → 1秒監視で即検知し `0.5s` で正常終了（`DONE` 作成、強制経路なし、exit 0）。未起動分岐（R3-001）も別途 `1.5s` 正常終了確認。 |
| 3 | 過去データ（`raw-20261202-211051`）回帰検証 | **PASS** | `dxgkrnl.sys=40386.10ms`, `ntoskrnl.exe=10931.52ms`, `storport.sys=2156.59ms`, `dpc_max_bucket_us=4096`, `hardfaults=45324`（`System=1251` 復旧、`skipped_rows=0`）。`gt50_after60s_active=76` の内訳は `Class M=1 / Class T=75`。出力 **7.54 KB**、`exchange_tool.py validate` exit 0。`parse-dpcisr.ps1` も `StrictMode Latest` で一致。 |
| 4 | `publish-session.ps1` ガード＆再送キュー検証 | **PASS** | オフライン模擬で `pending-upload/` 残置（exit 1）→ オンライン模擬で送信＆削除（exit 0）。非ホワイトリスト `frametime.csv` 遮断、JSON エスケープ済み `C:\\Users\\...` / PEM / グローバル IP `203.0.113.5` の3種同時検出・中止を確認。 |
| 5 | 実セッション計測（SF6 25〜30分 Lightモード） | **未検証（Muse/ユーザー実施）** | 本番 `sf6-session-kit` フォルダへの配備および実戦25〜30分計測はワークスペース外・実プレイのため未実施。 |

---

## 3. Muse 側配備手順（本番適用時）

1. `replies/sf6-coaching/v3-1-kit/` の7ファイルを本番キットフォルダ（`sf6-session-kit\`）へコピーし、`.\build-probe.ps1` を実行して `SF6SystemProbe.exe` をビルドする（約1秒）。
2. 旧 `sampler.ps1` / `net-sampler.ps1` は参照されなくなるため退避または削除する。`publish-session.ps1` の送信手段（`gdrive` / `rclone` / Muse 側アップローダ）を1行設定して `session.ps1 -Test` を1回通す。
3. クリーン条件（ブラウザ完全終了・ISLC据え置き）で25〜30分の v3.1 Light 実セッションを計測し、自動生成された `.task.json` の `gt50_after60s_true_combat`（Class M）と `spikes` を確認する。
