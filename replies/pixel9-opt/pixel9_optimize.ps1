<#
.SYNOPSIS
    Pixel 9 Phase 1〜3 段階的最適化・ロールバックスクリプト（非root ADB / デフォルト dry-run）

.DESCRIPTION
    先行事例（android-ai-optimizer / android-adb-debloat）の安全設計を取り入れた
    Pixel 9 向けの段階的最適化スクリプトです。
    - デフォルトは完全な dry-run（変更コマンドのプレビューのみ、端末変更ゼロ）
    - -Apply 指定時のみ変更を実行し、実行前に無害キーで書き込み→削除の往復テストを実施
    - ハードブロックリスト＆保護アプリ（BandLimiter / Spotify / LINE / Pudding EQ / サキヨミ等）への制限を強制拒否
    - すべての変更前に現在値を記録し、1コマンドで元に戻せるロールバックログを自動生成

.PARAMETER Phase
    実行するフェーズ番号（1: ネットワーク/データセーバー, 2: バッテリー/Standby Bucket/AppOps, 3: ART/アニメーション）。
    -Undo 指定時は省略可。

.PARAMETER Apply
    実際に変更を適用します（省略時は dry-run プレビューのみ）。

.PARAMETER Undo
    過去の実行時に生成されたロールバックJSONファイルのパスを指定し、変更を逆順に復元します。

.PARAMETER Serial
    複数端末接続時に指定する ADB シリアル番号。

.PARAMETER LogDir
    ロールバックログの出力先ディレクトリ（省略時: .\pixel9_opt_logs）。

.PARAMETER ExtraProtected
    追加で保護対象に含めるパッケージ名の配列。

.PARAMETER SkipRoundTripTest
    事前往復テストをスキップします（通常は指定不要）。

.EXAMPLE
    .\pixel9_optimize.ps1 -Phase 1
    .\pixel9_optimize.ps1 -Phase 1 -Apply
    .\pixel9_optimize.ps1 -Phase 2 -Apply
    .\pixel9_optimize.ps1 -Undo .\pixel9_opt_logs\rollback_phase1_20261215_120000.json
#>

[CmdletBinding()]
param(
    [ValidateSet(0, 1, 2, 3)]
    [int]$Phase = 0,
    [switch]$Apply,
    [string]$Undo = "",
    [string]$Serial = "",
    [string]$LogDir = ".\pixel9_opt_logs",
    [string[]]$ExtraProtected = @(),
    [switch]$SkipRoundTripTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
function Write-Utf8File {
    param([string]$Path, [string]$Content)
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

# --- ハードブロックリスト（制限・無効化を絶対禁止するシステム中核） ---
$HardBlocklist = @(
    "android",
    "com.android.systemui",
    "com.android.phone",
    "com.android.providers.telephony",
    "com.android.settings",
    "com.android.settings.intelligence",
    "com.android.captiveportallogin",
    "com.android.cellbroadcastreceiver",
    "com.google.android.ims",
    "com.google.android.webview",
    "com.google.android.inputmethod.latin",
    "com.google.android.gms",
    "com.google.android.gsf",
    "com.google.android.as"
)

# --- ユーザー保護アプリ（BandLimiter / 通信・通話・音楽・自作アプリ） ---
$ProtectedPackages = @(
    "app.muse.bandlimiter",
    "com.spotify.music",
    "jp.naver.line.android",
    "app.muse.puddingeq"
)

# --- Phase 2 でバックグラウンド制限対象とするアプリ（BandLimiter 制限対象と整合） ---
$Phase2TargetApps = @(
    @{ Package = "com.google.android.youtube"; Bucket = "rare";        RestrictBgOp = $true },
    @{ Package = "com.twitter.android";        Bucket = "rare";        RestrictBgOp = $true },
    @{ Package = "com.brave.browser";          Bucket = "working_set"; RestrictBgOp = $false }
)

# --- Phase 3 で ART speed-profile 最適化を行う常用アプリ ---
$Phase3CompileApps = @(
    "app.muse.bandlimiter",
    "com.brave.browser",
    "com.spotify.music",
    "jp.naver.line.android"
)

# --- ADB ヘルパー ---
$script:AdbBaseArgs = @()
if ($Serial -ne "") { $script:AdbBaseArgs = @("-s", $Serial) }

function Invoke-Adb {
    param([string[]]$ArgsList)
    $allArgs = $script:AdbBaseArgs + $ArgsList
    $prev = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $out = & adb @allArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prev
    }
    $text = ($out | ForEach-Object { $_.ToString() }) -join "`n"
    return [PSCustomObject]@{ ExitCode = $code; Output = $text }
}

function Ensure-AdbDevice {
    if (-not (Get-Command adb -ErrorAction SilentlyContinue)) {
        Write-Error "adb が見つかりません。Android Platform-Tools を PATH に追加してください。"
        exit 1
    }
    $devRes = Invoke-Adb @("devices")
    $online = @()
    foreach ($line in ($devRes.Output -split "`r?`n")) {
        if ($line -match "^([^\s]+)\s+device$") { $online += $Matches[1] }
    }
    if ($Serial -eq "") {
        if ($online.Count -eq 0) {
            Write-Error "接続済みの Android 端末が見つかりません。USBデバッグ許可を確認してください。"
            exit 1
        }
        if ($online.Count -gt 1) {
            Write-Error "複数端末が接続されています ($($online -join ', '))。-Serial で指定してください。"
            exit 1
        }
        $script:Serial = $online[0]
        $script:AdbBaseArgs = @("-s", $script:Serial)
    } elseif ($online -notcontains $Serial) {
        Write-Error "指定シリアル '$Serial' はオンラインではありません。"
        exit 1
    }
}

# --- 事前往復ロールバックテスト ---
function Invoke-RoundTripSelfTest {
    Write-Host "[Safety] ロールバック往復テストを実行中..." -ForegroundColor Cyan
    $testKey = "pixel9_opt_roundtrip_test"
    $setRes = Invoke-Adb @("shell", "settings", "put", "global", $testKey, "ok")
    if ($setRes.ExitCode -ne 0) {
        Write-Error "往復テスト失敗: settings put が拒否されました ($($setRes.Output))。本番変更を中止します。"
        exit 1
    }
    $getRes = (Invoke-Adb @("shell", "settings", "get", "global", $testKey)).Output.Trim()
    $delRes = Invoke-Adb @("shell", "settings", "delete", "global", $testKey)
    $after  = (Invoke-Adb @("shell", "settings", "get", "global", $testKey)).Output.Trim()

    if ($getRes -ne "ok" -or $delRes.ExitCode -ne 0 -or ($after -ne "null" -and $after -ne "")) {
        Write-Error "往復テスト検証失敗 (get='$getRes', delExit=$($delRes.ExitCode), after='$after')。安全のため中止します。"
        exit 1
    }
    Write-Host "[Safety] 往復テスト合格（書き込み→読取→削除の復元性を確認済み）" -ForegroundColor Green
}

# --- 1クリックロールバック (-Undo) ---
if ($Undo -ne "") {
    if (-not (Test-Path $Undo)) {
        Write-Error "ロールバックファイルが見つかりません: $Undo"
        exit 1
    }
    Ensure-AdbDevice
    $log = Get-Content -Path $Undo -Raw -Encoding UTF8 | ConvertFrom-Json
    $actions = @($log.actions)
    [array]::Reverse($actions)

    Write-Host "[Undo] 対象端末: $Serial" -ForegroundColor Yellow
    Write-Host "[Undo] ログ    : $Undo ($($actions.Count) 件を逆順復元)" -ForegroundColor Yellow

    foreach ($act in $actions) {
        if (-not $act.undo_cmd -or $act.undo_cmd -eq "") {
            Write-Host "  [SKIP] $($act.description) (復元不要/非変更)" -ForegroundColor DarkGray
            continue
        }
        Write-Host "  [UNDO] $($act.description)" -ForegroundColor Cyan
        Write-Host "         adb shell $($act.undo_cmd)"
        $res = Invoke-Adb @("shell", $act.undo_cmd)
        if ($res.ExitCode -ne 0) {
            Write-Warning "  復元コマンドが非0で終了 (exit=$($res.ExitCode)): $($res.Output)"
        }
    }
    Write-Host "[Undo] ロールバック完了。" -ForegroundColor Green
    exit 0
}

if ($Phase -eq 0) {
    Write-Host "使い方: .\pixel9_optimize.ps1 -Phase <1|2|3> [-Apply] または -Undo <rollback.json>" -ForegroundColor Yellow
    exit 0
}

Ensure-AdbDevice

# --- パッケージ・UID 取得 ---
$pkgRaw = (Invoke-Adb @("shell", "pm", "list", "packages", "-U")).Output
$pkgUid = @{}
foreach ($line in ($pkgRaw -split "`r?`n")) {
    if ($line -match "^package:([^\s]+)\s+uid:(\d+)") {
        $pkgUid[$Matches[1]] = $Matches[2]
    }
}

# muse / sakiyomi 系を自動で保護リストに追加
$autoProtected = $pkgUid.Keys | Where-Object { $_ -match "muse|sakiyomi" }
$allProtected = @($ProtectedPackages + $autoProtected + $ExtraProtected) | Sort-Object -Unique

$sdkInt = [int]((Invoke-Adb @("shell", "getprop", "ro.build.version.sdk")).Output.Trim())
$model  = (Invoke-Adb @("shell", "getprop", "ro.product.model")).Output.Trim()

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Pixel 9 最適化 Phase $Phase | 端末: $model (SDK $sdkInt / $Serial)" -ForegroundColor Cyan
Write-Host "モード: $(if ($Apply) { 'APPLY（実機適用）' } else { 'DRY-RUN（プレビューのみ・変更なし）' })" -ForegroundColor $(if ($Apply) { 'Yellow' } else { 'Green' })
Write-Host "============================================================" -ForegroundColor Cyan

# --- 変更計画の収集 ---
$plan = New-Object System.Collections.Generic.List[object]

function Add-Action {
    param(
        [string]$Description,
        [string]$ApplyCmd,
        [string]$UndoCmd,
        [string]$PreviousValue = ""
    )
    $plan.Add([PSCustomObject]@{
        description    = $Description
        previous_value = $PreviousValue
        apply_cmd      = $ApplyCmd
        undo_cmd       = $UndoCmd
    })
}

switch ($Phase) {
    1 {
        # Phase 1: Data Saver + 保護アプリのバックグラウンド通信ホワイトリスト
        $curRestrict = (Invoke-Adb @("shell", "cmd", "netpolicy", "get", "restrict-background")).Output.Trim()
        $curWhiteRaw = (Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-whitelist")).Output

        foreach ($pkg in $allProtected) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            $uid = $pkgUid[$pkg]
            if ($curWhiteRaw -match "\b$uid\b") {
                Write-Host "[Phase 1] 既にホワイトリスト済み: $pkg (uid=$uid)" -ForegroundColor DarkGray
            } else {
                Add-Action `
                    -Description "データセーバー除外ホワイトリスト追加: $pkg (uid=$uid)" `
                    -ApplyCmd "cmd netpolicy add restrict-background-whitelist $uid" `
                    -UndoCmd  "cmd netpolicy remove restrict-background-whitelist $uid" `
                    -PreviousValue "not_whitelisted"
            }
        }

        if ($curRestrict -match "enabled") {
            Write-Host "[Phase 1] Data Saver (restrict-background) は既に有効です。" -ForegroundColor DarkGray
        } else {
            Add-Action `
                -Description "OS Data Saver (restrict-background) を有効化" `
                -ApplyCmd "cmd netpolicy set restrict-background true" `
                -UndoCmd  "cmd netpolicy set restrict-background false" `
                -PreviousValue $curRestrict
        }

        Write-Host ""
        Write-Host "[補足] 5G→4G 固定はデュアルSIM (OCN + povo2.0) のスロット差異で VoLTE 不具合を避けるため、" -ForegroundColor DarkYellow
        Write-Host "       ADB ではなく端末の『設定 → ネットワークとインターネット → SIM → 優先ネットワークの種類 → 4G』で行ってください。" -ForegroundColor DarkYellow
    }

    2 {
        # Phase 2: 保護アプリの Doze 除外確認 + 制限対象アプリの Standby Bucket / AppOps 調整
        $curDozeWhite = (Invoke-Adb @("shell", "dumpsys", "deviceidle", "whitelist")).Output
        foreach ($pkg in @("app.muse.bandlimiter", "com.spotify.music", "jp.naver.line.android", "app.muse.puddingeq")) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            if ($curDozeWhite -match ",$([regex]::Escape($pkg)),") {
                Write-Host "[Phase 2] Doze 除外済み: $pkg" -ForegroundColor DarkGray
            } else {
                Add-Action `
                    -Description "Doze バッテリー最適化から保護: $pkg" `
                    -ApplyCmd "dumpsys deviceidle whitelist +$pkg" `
                    -UndoCmd  "dumpsys deviceidle whitelist -$pkg" `
                    -PreviousValue "not_in_deviceidle_whitelist"
            }
        }

        foreach ($t in $Phase2TargetApps) {
            $pkg = $t.Package
            if (-not $pkgUid.ContainsKey($pkg)) {
                Write-Host "[Phase 2] 未インストールのためスキップ: $pkg" -ForegroundColor DarkGray
                continue
            }
            if ($HardBlocklist -contains $pkg -or $allProtected -contains $pkg) {
                Write-Warning "[BLOCKED] 保護/禁止リストに該当するため拒否: $pkg"
                continue
            }

            $curBucketRaw = (Invoke-Adb @("shell", "am", "get-standby-bucket", $pkg)).Output.Trim()
            # 数値→名前マッピング (Android標準: 10=active, 20=working_set, 30=frequent, 40=rare, 45=restricted)
            $bucketMap = @{ "10"="active"; "20"="working_set"; "30"="frequent"; "40"="rare"; "45"="restricted" }
            $prevBucketName = if ($bucketMap.ContainsKey($curBucketRaw)) { $bucketMap[$curBucketRaw] } else { "active" }

            Add-Action `
                -Description "Standby Bucket 変更: $pkg ($prevBucketName -> $($t.Bucket))" `
                -ApplyCmd "am set-standby-bucket $pkg $($t.Bucket)" `
                -UndoCmd  "am set-standby-bucket $pkg $prevBucketName" `
                -PreviousValue $curBucketRaw

            if ($t.RestrictBgOp) {
                $curOpOut = (Invoke-Adb @("shell", "cmd", "appops", "get", $pkg, "RUN_ANY_IN_BACKGROUND")).Output.Trim()
                $prevMode = "allow"
                if ($curOpOut -match "RUN_ANY_IN_BACKGROUND:\s*(\w+)") {
                    $prevMode = $Matches[1]
                }
                if ($prevMode -ne "ignore") {
                    Add-Action `
                        -Description "バックグラウンド実行制限 (AppOps): $pkg (RUN_ANY_IN_BACKGROUND: $prevMode -> ignore)" `
                        -ApplyCmd "cmd appops set $pkg RUN_ANY_IN_BACKGROUND ignore" `
                        -UndoCmd  "cmd appops set $pkg RUN_ANY_IN_BACKGROUND $prevMode" `
                        -PreviousValue $curOpOut
                } else {
                    Write-Host "[Phase 2] 既に RUN_ANY_IN_BACKGROUND=ignore: $pkg" -ForegroundColor DarkGray
                }
            }
        }
    }

    3 {
        # Phase 3: Pixel 9 (AOSP) 向け非破壊チューニング（アニメーション 0.5x + 常用アプリ ART speed-profile）
        foreach ($key in @("window_animation_scale", "transition_animation_scale", "animator_duration_scale")) {
            $curVal = (Invoke-Adb @("shell", "settings", "get", "global", $key)).Output.Trim()
            $undoVal = if ($curVal -eq "" -or $curVal -eq "null") { "1.0" } else { $curVal }
            if ($curVal -ne "0.5") {
                Add-Action `
                    -Description "アニメーション速度調整: $key ($undoVal -> 0.5)" `
                    -ApplyCmd "settings put global $key 0.5" `
                    -UndoCmd  "settings put global $key $undoVal" `
                    -PreviousValue $curVal
            } else {
                Write-Host "[Phase 3] 既に 0.5: $key" -ForegroundColor DarkGray
            }
        }

        foreach ($pkg in $Phase3CompileApps) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            Add-Action `
                -Description "ART プロファイル最適化 (speed-profile): $pkg" `
                -ApplyCmd "cmd package compile -m speed-profile -f $pkg" `
                -UndoCmd  "" `
                -PreviousValue "profile_guided_compile"
        }

        $freezer = (Invoke-Adb @("shell", "device_config", "get", "activity_manager_native_boot", "use_freezer")).Output.Trim()
        Write-Host "[Phase 3] 現在の Cached Apps Freezer 状態 (use_freezer): $freezer" -ForegroundColor Cyan
    }
}

# --- 計画表示 ---
Write-Host ""
if ($plan.Count -eq 0) {
    Write-Host "Phase $Phase で新たに適用すべき変更はありませんでした。" -ForegroundColor Green
    exit 0
}

Write-Host "実行予定アクション ($($plan.Count) 件):" -ForegroundColor Cyan
$i = 1
foreach ($item in $plan) {
    Write-Host ("  {0}. {1}" -f $i, $item.description)
    Write-Host ("     APPLY: adb shell {0}" -f $item.apply_cmd) -ForegroundColor Gray
    if ($item.undo_cmd -ne "") {
        Write-Host ("     UNDO : adb shell {0}" -f $item.undo_cmd) -ForegroundColor DarkGray
    }
    $i++
}

if (-not $Apply) {
    Write-Host ""
    Write-Host "[DRY-RUN 完了] 端末への変更は一切行っていません。" -ForegroundColor Green
    Write-Host "内容に問題がなければ、以下で実機適用してください:" -ForegroundColor Green
    Write-Host "  .\pixel9_optimize.ps1 -Phase $Phase -Apply" -ForegroundColor White
    exit 0
}

# --- 本番適用 (-Apply) ---
if (-not $SkipRoundTripTest) {
    Invoke-RoundTripSelfTest
}

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$rollbackPath = Join-Path $LogDir "rollback_phase${Phase}_${ts}.json"

$executed = New-Object System.Collections.Generic.List[object]
foreach ($item in $plan) {
    Write-Host "[APPLY] $($item.description)" -ForegroundColor Yellow
    $res = Invoke-Adb @("shell", $item.apply_cmd)
    $executed.Add([PSCustomObject]@{
        description    = $item.description
        previous_value = $item.previous_value
        apply_cmd      = $item.apply_cmd
        undo_cmd       = $item.undo_cmd
        exit_code      = $res.ExitCode
        output         = $res.Output
    })
    if ($res.ExitCode -ne 0) {
        Write-Warning "コマンドが非0で終了 (exit=$($res.ExitCode)): $($res.Output)"
    }
}

$logObj = [PSCustomObject]@{
    schema      = "pixel9-opt-rollback/1"
    phase       = $Phase
    applied_at  = (Get-Date -Format "yyyy-MM-ddTHH:mm:sszzz")
    device      = $model
    sdk_int     = $sdkInt
    serial      = $Serial
    actions     = $executed
}
Write-Utf8File -Path $rollbackPath -Content ($logObj | ConvertTo-Json -Depth 5)

Write-Host ""
Write-Host "Phase $Phase の適用が完了しました。" -ForegroundColor Green
Write-Host "ロールバックログ: $rollbackPath" -ForegroundColor Cyan
Write-Host "元に戻すには次を実行してください:" -ForegroundColor Cyan
Write-Host "  .\pixel9_optimize.ps1 -Undo `"$rollbackPath`"" -ForegroundColor White
