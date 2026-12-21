<#
.SYNOPSIS
    Pixel 9 Phase 0 ベースライン計測・設定バックアップスクリプト（非root ADB / デフォルト読み取り専用）

.DESCRIPTION
    USB接続した Pixel 9 から、最適化適用前の設定スナップショットと
    バッテリー・通信・メモリ・サーマルのベースラインデータを一括取得します。
    デフォルトでは端末の設定を一切変更しません（100% 読み取り専用）。
    -ResetBatteryStats を明示指定した場合のみ、最後に `dumpsys batterystats --reset` を実行します。

.PARAMETER Serial
    複数端末が接続されている場合に指定する ADB シリアル番号。

.PARAMETER OutDir
    出力先ディレクトリ（省略時はカレントディレクトリ配下に pixel9_baseline_YYYYMMDD_HHMMSS を作成）。

.PARAMETER ExtraPackages
    追加で状態（UID / Standby Bucket / AppOps）を確認したいパッケージ名の配列。

.PARAMETER ResetBatteryStats
    全バックアップ完了後に `adb shell dumpsys batterystats --reset` を実行し、
    24時間ベースライン計測ウィンドウをリセットします（デフォルト: オフ）。

.EXAMPLE
    .\pixel9_phase0_baseline.ps1
    .\pixel9_phase0_baseline.ps1 -ResetBatteryStats
    .\pixel9_phase0_baseline.ps1 -Serial 4A1234567890 -ExtraPackages "com.example.sakiyomi"
#>

[CmdletBinding()]
param(
    [string]$Serial = "",
    [string]$OutDir = "",
    [string[]]$ExtraPackages = @(),
    [switch]$ResetBatteryStats
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

# --- UTF-8 (BOMなし) 書き込みヘルパー ---
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
function Write-Utf8File {
    param(
        [Parameter(Mandatory)][string]$Path,
        [AllowEmptyString()][string]$Content
    )
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

# --- ADB コマンド実行ヘルパー ---
$script:AdbBaseArgs = @()
if ($Serial -ne "") {
    $script:AdbBaseArgs = @("-s", $Serial)
}

function Invoke-Adb {
    param(
        [Parameter(Mandatory)][string[]]$ArgsList
    )
    $allArgs = $script:AdbBaseArgs + $ArgsList
    $prevPref = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $output = & adb @allArgs 2>&1
        $code = $LASTEXITCODE
    } finally {
        $ErrorActionPreference = $prevPref
    }
    $text = ($output | ForEach-Object { $_.ToString() }) -join "`n"
    return [PSCustomObject]@{
        ExitCode = $code
        Output   = $text
    }
}

function Save-AdbShell {
    param(
        [Parameter(Mandatory)][string]$FilePath,
        [Parameter(Mandatory)][string]$ShellCommand,
        [string]$Header = ""
    )
    $res = Invoke-Adb -ArgsList @("shell", $ShellCommand)
    $body = ""
    if ($Header -ne "") {
        $body += "# $Header`n"
    }
    $body += "# cmd: adb shell $ShellCommand`n"
    $body += "# exit_code: $($res.ExitCode)`n"
    $body += "# ----------------------------------------`n"
    $body += $res.Output
    if (-not $body.EndsWith("`n")) { $body += "`n" }
    Write-Utf8File -Path $FilePath -Content $body
    return $res
}

# --- 1. adb 存在・端末接続チェック ---
if (-not (Get-Command adb -ErrorAction SilentlyContinue)) {
    Write-Error "adb が見つかりません。Android Platform-Tools をインストールし、PATH に通してください。"
    exit 1
}

$devRes = Invoke-Adb -ArgsList @("devices")
if ($devRes.ExitCode -ne 0) {
    Write-Error "adb devices の実行に失敗しました: $($devRes.Output)"
    exit 1
}

$onlineDevices = @()
foreach ($line in ($devRes.Output -split "`r?`n")) {
    if ($line -match "^([^\s]+)\s+device$") {
        $onlineDevices += $Matches[1]
    }
}

if ($Serial -eq "") {
    if ($onlineDevices.Count -eq 0) {
        Write-Error "接続済みの Android 端末が見つかりません。USBデバッグの許可状態を確認してください。`n$($devRes.Output)"
        exit 1
    }
    if ($onlineDevices.Count -gt 1) {
        Write-Error "複数端末が接続されています（$($onlineDevices -join ', ')）。-Serial で対象端末を指定してください。"
        exit 1
    }
    $Serial = $onlineDevices[0]
    $script:AdbBaseArgs = @("-s", $Serial)
} else {
    if ($onlineDevices -notcontains $Serial) {
        Write-Error "指定されたシリアル '$Serial' はオンラインではありません。接続中: $($onlineDevices -join ', ')"
        exit 1
    }
}

# --- 2. 出力ディレクトリ作成 ---
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
if ($OutDir -eq "") {
    $OutDir = Join-Path (Get-Location).Path "pixel9_baseline_$timestamp"
}
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

Write-Host "[Phase 0] 対象端末: $Serial" -ForegroundColor Cyan
Write-Host "[Phase 0] 出力先  : $OutDir" -ForegroundColor Cyan
Write-Host "[Phase 0] モード  : $(if ($ResetBatteryStats) { '読み取り + 最後に batterystats リセット' } else { '完全読み取り専用（変更なし）' })" -ForegroundColor Cyan

# --- 3. 端末基本情報 ---
Write-Host "[1/9] 端末情報を取得中..."
$model       = (Invoke-Adb @("shell", "getprop", "ro.product.model")).Output.Trim()
$device      = (Invoke-Adb @("shell", "getprop", "ro.product.device")).Output.Trim()
$androidVer  = (Invoke-Adb @("shell", "getprop", "ro.build.version.release")).Output.Trim()
$sdkVer      = (Invoke-Adb @("shell", "getprop", "ro.build.version.sdk")).Output.Trim()
$secPatch    = (Invoke-Adb @("shell", "getprop", "ro.build.version.security_patch")).Output.Trim()
$buildId     = (Invoke-Adb @("shell", "getprop", "ro.build.display.id")).Output.Trim()
$uptime      = (Invoke-Adb @("shell", "uptime")).Output.Trim()
$batteryDump = (Invoke-Adb @("shell", "dumpsys", "battery")).Output

$deviceInfoText = @"
captured_at_local: $(Get-Date -Format "yyyy-MM-ddTHH:mm:sszzz")
adb_serial: $Serial
model: $model
device: $device
android_release: $androidVer
sdk_int: $sdkVer
security_patch: $secPatch
build_id: $buildId
uptime: $uptime

--- dumpsys battery ---
$batteryDump
"@
Write-Utf8File -Path (Join-Path $OutDir "00_device_info.txt") -Content $deviceInfoText

# --- 4. Settings バックアップ (global / system / secure) ---
Write-Host "[2/9] settings (global / system / secure) をバックアップ中..."
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_global.txt") -ShellCommand "settings list global" -Header "settings list global" | Out-Null
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_system.txt") -ShellCommand "settings list system" -Header "settings list system" | Out-Null
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_secure.txt") -ShellCommand "settings list secure" -Header "settings list secure" | Out-Null

# --- 5. NetPolicy (データセーバー / 従量制Wi-Fi / ホワイトリスト) ---
Write-Host "[3/9] cmd netpolicy 状態を取得中..."
$npRestrict  = Invoke-Adb @("shell", "cmd", "netpolicy", "get", "restrict-background")
$npWhite     = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-whitelist")
$npBlack     = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-blacklist")
$npWifi      = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "wifi-networks")

$netpolicyText = @"
=== cmd netpolicy get restrict-background (exit=$($npRestrict.ExitCode)) ===
$($npRestrict.Output)

=== cmd netpolicy list restrict-background-whitelist (exit=$($npWhite.ExitCode)) ===
$($npWhite.Output)

=== cmd netpolicy list restrict-background-blacklist (exit=$($npBlack.ExitCode)) ===
$($npBlack.Output)

=== cmd netpolicy list wifi-networks (exit=$($npWifi.ExitCode)) ===
$($npWifi.Output)
"@
Write-Utf8File -Path (Join-Path $OutDir "02_netpolicy.txt") -Content $netpolicyText

# --- 6. Doze / DeviceIdle ホワイトリスト ---
Write-Host "[4/9] deviceidle ホワイトリストを取得中..."
Save-AdbShell -FilePath (Join-Path $OutDir "03_deviceidle_whitelist.txt") -ShellCommand "dumpsys deviceidle whitelist" -Header "dumpsys deviceidle whitelist" | Out-Null

# --- 7. パッケージ一覧・UID マッピング・無効化済み一覧 ---
Write-Host "[5/9] パッケージ・UID一覧を取得中..."
$pkgUidsRes  = Save-AdbShell -FilePath (Join-Path $OutDir "04_packages_uids.txt") -ShellCommand "pm list packages -U" -Header "pm list packages -U"
Save-AdbShell -FilePath (Join-Path $OutDir "04_packages_disabled.txt") -ShellCommand "pm list packages -d" -Header "pm list packages -d" | Out-Null

# UID マップを構築
$pkgUidMap = @{}
foreach ($line in ($pkgUidsRes.Output -split "`r?`n")) {
    if ($line -match "^package:([^\s]+)\s+uid:(\d+)") {
        $pkgUidMap[$Matches[1]] = $Matches[2]
    }
}

# 対象アプリ（制限対象 + 保護対象 + muse/sakiyomi 系を自動検出）
$basePackages = @(
    "app.muse.bandlimiter",
    "com.brave.browser",
    "com.google.android.youtube",
    "com.twitter.android",
    "com.spotify.music",
    "jp.naver.line.android",
    "app.muse.puddingeq"
)
$autoMatched = $pkgUidMap.Keys | Where-Object { $_ -match "muse|sakiyomi" }
$targetPackages = @($basePackages + $autoMatched + $ExtraPackages) | Sort-Object -Unique

Write-Host "[6/9] 対象アプリの Standby Bucket / AppOps を取得中..."
$appStateLines = New-Object System.Collections.Generic.List[string]
$summaryAppLines = New-Object System.Collections.Generic.List[string]

foreach ($pkg in $targetPackages) {
    $installed = $pkgUidMap.ContainsKey($pkg)
    $uidStr = if ($installed) { $pkgUidMap[$pkg] } else { "NOT_INSTALLED" }
    $appStateLines.Add("============================================================")
    $appStateLines.Add("PACKAGE: $pkg (uid=$uidStr)")

    if (-not $installed) {
        $appStateLines.Add("status: not installed")
        $summaryAppLines.Add(("  - {0,-30} uid={1}" -f $pkg, $uidStr))
        continue
    }

    $bucketRes = Invoke-Adb @("shell", "am", "get-standby-bucket", $pkg)
    $bucketVal = ($bucketRes.Output -split "`r?`n" | Where-Object { $_ -ne "" } | Select-Object -First 1)
    if (-not $bucketVal) { $bucketVal = "(empty)" }

    $appOpsRes = Invoke-Adb @("shell", "cmd", "appops", "get", $pkg)
    $appStateLines.Add("standby_bucket (exit=$($bucketRes.ExitCode)): $bucketVal")
    $appStateLines.Add("--- cmd appops get $pkg (exit=$($appOpsRes.ExitCode)) ---")
    $appStateLines.Add($appOpsRes.Output)

    $bgOp = ($appOpsRes.Output -split "`r?`n" | Where-Object { $_ -match "RUN_ANY_IN_BACKGROUND|RUN_IN_BACKGROUND" }) -join "; "
    if ($bgOp -eq "") { $bgOp = "(default/unset)" }
    $summaryAppLines.Add(("  - {0,-30} uid={1,-7} bucket={2,-12} bg_ops={3}" -f $pkg, $uidStr, $bucketVal.Trim(), $bgOp.Trim()))
}
Write-Utf8File -Path (Join-Path $OutDir "05_target_apps_state.txt") -Content (($appStateLines -join "`n") + "`n")

# --- 8. ネットワーク・VPN・ルーティング ---
Write-Host "[7/9] ネットワーク・VPN状態を取得中..."
$ip4 = Invoke-Adb @("shell", "ip", "route")
$ip6 = Invoke-Adb @("shell", "ip", "-6", "route")
$conn = Invoke-Adb @("shell", "dumpsys", "connectivity")

$netText = @"
=== ip route (exit=$($ip4.ExitCode)) ===
$($ip4.Output)

=== ip -6 route (exit=$($ip6.ExitCode)) ===
$($ip6.Output)

=== dumpsys connectivity (exit=$($conn.ExitCode)) ===
$($conn.Output)
"@
Write-Utf8File -Path (Join-Path $OutDir "06_network_vpn.txt") -Content $netText

# --- 9. ベースライン計測 (batterystats / netstats / meminfo / thermal) ---
Write-Host "[8/9] batterystats / netstats を取得中（数秒かかります）..."
Save-AdbShell -FilePath (Join-Path $OutDir "07_batterystats_full.txt") -ShellCommand "dumpsys batterystats" -Header "dumpsys batterystats" | Out-Null
$blBattRes = Save-AdbShell -FilePath (Join-Path $OutDir "07_batterystats_bandlimiter.txt") -ShellCommand "dumpsys batterystats app.muse.bandlimiter" -Header "dumpsys batterystats app.muse.bandlimiter"
Save-AdbShell -FilePath (Join-Path $OutDir "08_netstats.txt") -ShellCommand "dumpsys netstats" -Header "dumpsys netstats" | Out-Null

Write-Host "[9/9] meminfo / thermalservice を取得中..."
$memRes   = Invoke-Adb @("shell", "dumpsys", "meminfo")
$thermRes = Invoke-Adb @("shell", "dumpsys", "thermalservice")
$memThermText = @"
=== dumpsys thermalservice (exit=$($thermRes.ExitCode)) ===
$($thermRes.Output)

=== dumpsys meminfo (exit=$($memRes.ExitCode)) ===
$($memRes.Output)
"@
Write-Utf8File -Path (Join-Path $OutDir "09_meminfo_thermal.txt") -Content $memThermText

# --- 10. 読みやすいサマリー出力 ---
$blExcerpt = ($blBattRes.Output -split "`r?`n" | Select-Object -First 40) -join "`n"
$summaryText = @"
Pixel 9 Phase 0 ベースラインサマリー
============================================================
取得日時      : $(Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz")
モデル        : $model ($device)
Android / SDK : $androidVer (SDK $sdkVer) / Patch $secPatch
Build ID      : $buildId
Uptime        : $uptime

[Data Saver / NetPolicy]
$($npRestrict.Output.Trim())

[対象・保護アプリの UID / Standby Bucket / バックグラウンド AppOps]
$($summaryAppLines -join "`n")

[BandLimiter batterystats 先頭抜粋 (全量は 07_batterystats_bandlimiter.txt)]
$blExcerpt
"@
Write-Utf8File -Path (Join-Path $OutDir "summary.txt") -Content $summaryText

# --- 11. オプション: batterystats リセット ---
if ($ResetBatteryStats) {
    Write-Host "[オプション] dumpsys batterystats --reset を実行中..." -ForegroundColor Yellow
    $resetRes = Invoke-Adb @("shell", "dumpsys", "batterystats", "--reset")
    if ($resetRes.ExitCode -eq 0) {
        Write-Host "[完了] batterystats をリセットしました。ここから24時間ベースライン計測を開始できます。" -ForegroundColor Green
    } else {
        Write-Warning "batterystats リセットに失敗しました (exit=$($resetRes.ExitCode)): $($resetRes.Output)"
    }
}

Write-Host ""
Write-Host "Phase 0 スナップショット取得が完了しました。" -ForegroundColor Green
Write-Host "出力ディレクトリ: $OutDir"
Write-Host "まず summary.txt を確認してください。"
