<#
.SYNOPSIS
    Pixel 9 Phase 0 ベースライン計測・設定バックアップスクリプト（改訂版 / 非root ADB / デフォルト読み取り専用・機微情報マスク既定）

.DESCRIPTION
    USB接続した Pixel 9 から、最適化適用前の設定スナップショットと
    バッテリー・通信・メモリ・サーマルのベースラインデータを一括取得します。
    - デフォルトでは端末設定を一切変更しません（100% 読み取り専用）。
    - -ResetBatteryStats を明示指定した場合のみ、最後に `dumpsys batterystats --reset` を実行します。
    - P9O-02: 確定保護対象（com.facebook.aura / Gmail / OCN / サキヨミ両 等）を標準監視対象へ収録。
    - P9O-04: デフォルトで SSID / BSSID / MAC / android_id / IP / メールアドレス / シリアル番号等をマスク出力。
      生ダンプは -IncludeRawSensitive 明示時のみ別フォルダへ保存（公開リポジトリ厳禁）。
    - P9O-09: summary.txt に Data Saver whitelist (ds_white) と Doze whitelist (doze_white) の突合列を出力。

.PARAMETER Serial
    複数端末が接続されている場合に指定する ADB シリアル番号。

.PARAMETER OutDir
    出力先ディレクトリ（省略時はカレントディレクトリ配下に pixel9_baseline_YYYYMMDD_HHMMSS を作成）。

.PARAMETER ExtraPackages
    追加で状態（UID / Standby Bucket / AppOps）を確認したいパッケージ名の配列。

.PARAMETER ExtraExcluded
    muse|sakiyomi 自動検出から除外する凍結アプリ等のパッケージ名配列。

.PARAMETER ResetBatteryStats
    全バックアップ完了後に `adb shell dumpsys batterystats --reset` を実行します（デフォルト: オフ）。

.PARAMETER IncludeRawSensitive
    マスク前の生ダンプを `<OutDir>\raw_local_only` へ追加保存します（ローカル保管専用・共有厳禁）。

.EXAMPLE
    .\pixel9_phase0_baseline.ps1
    .\pixel9_phase0_baseline.ps1 -ResetBatteryStats
    .\pixel9_phase0_baseline.ps1 -Serial 4A1234567890 -ExtraPackages "com.amazon.avod.thirdpartyclient"
#>

[CmdletBinding()]
param(
    [string]$Serial = "",
    [string]$OutDir = "",
    [string[]]$ExtraPackages = @(),
    [string[]]$ExtraExcluded = @(),
    [switch]$ResetBatteryStats,
    [switch]$IncludeRawSensitive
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

# --- 機微情報マスク関数 (P9O-04) ---
function Mask-SensitiveText {
    param(
        [AllowEmptyString()][string]$Text,
        [string]$DeviceSerial = "",
        [ValidateSet("generic", "settings", "wifi_networks")]
        [string]$Mode = "generic"
    )
    if ([string]::IsNullOrEmpty($Text)) { return $Text }

    $masked = $Text

    if (-not [string]::IsNullOrEmpty($DeviceSerial)) {
        $masked = $masked -replace [regex]::Escape($DeviceSerial), "[REDACTED_SERIAL]"
    }

    if ($Mode -eq "settings") {
        $masked = [regex]::Replace(
            $masked,
            '(?im)^(android_id|bluetooth_address|bluetooth_name|device_name|advertising_id|lock_screen_owner_info[^\s=]*|wifi_[^\s=]*(?:ssid|pass|key|mac)[^\s=]*|[^\s=]*(?:token|secret|password|passwd|auth_key|api_key|account)[^\s=]*)=.*$',
            '$1=[REDACTED]'
        )
    }

    if ($Mode -eq "wifi_networks") {
        $lines = $masked -split "`r?`n"
        $outLines = foreach ($line in $lines) {
            if ($line -match '^\s*"[^"]+"\s+(true|false)\b(.*)$') {
                "`"[REDACTED_SSID]`" $($Matches[1])$($Matches[2])"
            } elseif ($line -match '^\s*(?!===|#|Restrict|No\s)\S+\s+(true|false)\b(.*)$') {
                "[REDACTED_SSID] $($Matches[1])$($Matches[2])"
            } else {
                $line
            }
        }
        $masked = $outLines -join "`n"
    }

    # SSID / Wi-Fi network identifiers / extra info
    $masked = [regex]::Replace($masked, '(?i)(\bSSID:\s*)"[^"]*"', '$1"[REDACTED_SSID]"')
    $masked = [regex]::Replace($masked, '(?i)(\bSSID:\s*)([^\s,"]+)', '$1[REDACTED_SSID]')
    $masked = [regex]::Replace($masked, '(?i)\b(wifiNetworkKey|networkId|ssid)=("[^"]*"|[^\s,}\]]+)', '$1=[REDACTED_SSID]')
    $masked = [regex]::Replace($masked, '(?i)(\bextra:\s*)"[^"]*"', '$1"[REDACTED_SSID]"')

    # Subscriber / IMSI / ICCID
    $masked = [regex]::Replace($masked, '(?i)\b(subscriberId|imsi|iccid)=("[^"]*"|[^\s,}\]]+)', '$1=[REDACTED_SUBSCRIBER_ID]')

    # MAC / BSSID
    $masked = [regex]::Replace($masked, '\b(?:[0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}\b', '[REDACTED_MAC]')

    # Email addresses
    $masked = [regex]::Replace($masked, '\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b', '[REDACTED_EMAIL]')

    # IPv4 (preserve 0.0.0.0, 127.0.0.1, BandLimiter TUN 172.19.0.x, public DNS 8.8.8.8/8.8.4.4/1.1.1.1)
    $masked = [regex]::Replace($masked, '\b(?:\d{1,3}\.){3}\d{1,3}\b', {
        param($m)
        $ip = $m.Value
        if ($ip -in @("0.0.0.0", "127.0.0.1", "8.8.8.8", "8.8.4.4", "1.1.1.1") -or $ip -match '^172\.19\.0\.\d+$') {
            return $ip
        }
        return "[REDACTED_IPV4]"
    })

    # IPv6 (preserve ::/0, ::1, :: and avoid masking HH:MM:SS timestamps)
    $masked = [regex]::Replace($masked, '(?<![0-9A-Fa-f:])(?:(?:[0-9A-Fa-f]{1,4}:){3,7}[0-9A-Fa-f]{1,4}|[0-9A-Fa-f:]*::[0-9A-Fa-f:]*)(?:/\d{1,3})?(?![0-9A-Fa-f:])', {
        param($m)
        $v6 = $m.Value
        if ($v6 -in @("::/0", "::1", "::")) { return $v6 }
        return "[REDACTED_IPV6]"
    })

    return $masked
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
        [string]$Header = "",
        [ValidateSet("none", "generic", "settings", "wifi_networks")]
        [string]$MaskMode = "generic",
        [string]$RawOutDir = ""
    )
    $res = Invoke-Adb -ArgsList @("shell", $ShellCommand)

    if ($RawOutDir -ne "") {
        $rawBody = ""
        if ($Header -ne "") { $rawBody += "# $Header (RAW LOCAL ONLY)`n" }
        $rawBody += "# cmd: adb shell $ShellCommand`n"
        $rawBody += "# exit_code: $($res.ExitCode)`n"
        $rawBody += "# ----------------------------------------`n"
        $rawBody += $res.Output
        if (-not $rawBody.EndsWith("`n")) { $rawBody += "`n" }
        $rawPath = Join-Path $RawOutDir ([System.IO.Path]::GetFileName($FilePath))
        Write-Utf8File -Path $rawPath -Content $rawBody
    }

    $contentOut = if ($MaskMode -eq "none") {
        $res.Output
    } else {
        Mask-SensitiveText -Text $res.Output -DeviceSerial $script:Serial -Mode $MaskMode
    }

    $body = ""
    if ($Header -ne "") {
        $body += "# $Header`n"
    }
    $body += "# cmd: adb shell $ShellCommand`n"
    $body += "# exit_code: $($res.ExitCode)`n"
    $body += "# mask_mode: $MaskMode`n"
    $body += "# ----------------------------------------`n"
    $body += $contentOut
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
    $script:Serial = $onlineDevices[0]
    $script:AdbBaseArgs = @("-s", $script:Serial)
} else {
    if ($onlineDevices -notcontains $Serial) {
        Write-Error "指定されたシリアル '$Serial' はオンラインではありません。接続中: $($onlineDevices -join ', ')"
        exit 1
    }
    $script:Serial = $Serial
}

# --- 2. 出力ディレクトリ作成 ---
$timestamp = Get-Date -Format "yyyyMMdd_HHmmss"
if ($OutDir -eq "") {
    $OutDir = Join-Path (Get-Location).Path "pixel9_baseline_$timestamp"
}
New-Item -ItemType Directory -Path $OutDir -Force | Out-Null

$rawDir = ""
if ($IncludeRawSensitive) {
    $rawDir = Join-Path $OutDir "raw_local_only"
    New-Item -ItemType Directory -Path $rawDir -Force | Out-Null
}

Write-Host "[Phase 0] 対象端末: $script:Serial" -ForegroundColor Cyan
Write-Host "[Phase 0] 出力先  : $OutDir" -ForegroundColor Cyan
Write-Host "[Phase 0] マスク  : 有効（SSID/MAC/IP/android_id/シリアルを自動マスク）" -ForegroundColor Cyan
if ($IncludeRawSensitive) {
    Write-Warning "[Phase 0] -IncludeRawSensitive 指定: 生ダンプを $rawDir へ保存します。公開リポジトリへ絶対に置かないでください。"
}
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
adb_serial: [REDACTED_SERIAL]
model: $model
device: $device
android_release: $androidVer
sdk_int: $sdkVer
security_patch: $secPatch
build_id: $buildId
uptime: $uptime

--- dumpsys battery ---
$(Mask-SensitiveText -Text $batteryDump -DeviceSerial $script:Serial -Mode "generic")
"@
Write-Utf8File -Path (Join-Path $OutDir "00_device_info.txt") -Content $deviceInfoText

# --- 4. Settings バックアップ (global / system / secure) ---
Write-Host "[2/9] settings (global / system / secure) をバックアップ中..."
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_global.txt") -ShellCommand "settings list global" -Header "settings list global" -MaskMode "settings" -RawOutDir $rawDir | Out-Null
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_system.txt") -ShellCommand "settings list system" -Header "settings list system" -MaskMode "settings" -RawOutDir $rawDir | Out-Null
Save-AdbShell -FilePath (Join-Path $OutDir "01_settings_secure.txt") -ShellCommand "settings list secure" -Header "settings list secure" -MaskMode "settings" -RawOutDir $rawDir | Out-Null

# --- 5. NetPolicy (データセーバー / 従量制Wi-Fi / ホワイトリスト) ---
Write-Host "[3/9] cmd netpolicy 状態を取得中..."
$npRestrict  = Invoke-Adb @("shell", "cmd", "netpolicy", "get", "restrict-background")
$npWhite     = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-whitelist")
$npBlack     = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-blacklist")
$npWifi      = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "wifi-networks")

$npWifiMasked = Mask-SensitiveText -Text $npWifi.Output -DeviceSerial $script:Serial -Mode "wifi_networks"

$netpolicyText = @"
=== cmd netpolicy get restrict-background (exit=$($npRestrict.ExitCode)) ===
$($npRestrict.Output)

=== cmd netpolicy list restrict-background-whitelist (exit=$($npWhite.ExitCode)) ===
$($npWhite.Output)

=== cmd netpolicy list restrict-background-blacklist (exit=$($npBlack.ExitCode)) ===
$($npBlack.Output)

=== cmd netpolicy list wifi-networks [SSID MASKED] (exit=$($npWifi.ExitCode)) ===
$npWifiMasked
"@
Write-Utf8File -Path (Join-Path $OutDir "02_netpolicy.txt") -Content $netpolicyText
if ($rawDir -ne "") {
    Write-Utf8File -Path (Join-Path $rawDir "02_netpolicy_wifi_networks_raw.txt") -Content $npWifi.Output
}

# Data Saver ホワイトリスト UID セット構築 (P9O-09)
$dsWhitelistUids = New-Object 'System.Collections.Generic.HashSet[string]'
foreach ($tok in ($npWhite.Output -split '\s+')) {
    if ($tok -match '^\d+$') {
        [void]$dsWhitelistUids.Add($tok)
    }
}

# --- 6. Doze / DeviceIdle ホワイトリスト ---
Write-Host "[4/9] deviceidle ホワイトリストを取得中..."
$dozeRes = Save-AdbShell -FilePath (Join-Path $OutDir "03_deviceidle_whitelist.txt") -ShellCommand "dumpsys deviceidle whitelist" -Header "dumpsys deviceidle whitelist" -MaskMode "none" -RawOutDir $rawDir

# Doze whitelist パッケージ別マップ構築 (P9O-09)
$dozeMap = @{}
$dozeUserList = New-Object System.Collections.Generic.List[string]
foreach ($line in ($dozeRes.Output -split "`r?`n")) {
    $trimmed = $line.Trim()
    if ($trimmed -match '^(user|system-ex|system),([^,\s]+)(?:,\d+)?$') {
        $dtype = $Matches[1]
        $dpkg  = $Matches[2]
        if (-not $dozeMap.ContainsKey($dpkg) -or $dtype -eq "user") {
            $dozeMap[$dpkg] = $dtype
        }
        if ($dtype -eq "user") {
            $dozeUserList.Add($dpkg)
        }
    }
}

# --- 7. パッケージ一覧・UID マッピング・無効化済み一覧 ---
Write-Host "[5/9] パッケージ・UID一覧を取得中..."
$pkgUidsRes = Save-AdbShell -FilePath (Join-Path $OutDir "04_packages_uids.txt") -ShellCommand "pm list packages -U" -Header "pm list packages -U" -MaskMode "none" -RawOutDir $rawDir
Save-AdbShell -FilePath (Join-Path $OutDir "04_packages_disabled.txt") -ShellCommand "pm list packages -d" -Header "pm list packages -d" -MaskMode "none" -RawOutDir $rawDir | Out-Null

# UID マップを構築
$pkgUidMap = @{}
foreach ($line in ($pkgUidsRes.Output -split "`r?`n")) {
    if ($line -match "^package:([^\s]+)\s+uid:(\d+)") {
        $pkgUidMap[$Matches[1]] = $Matches[2]
    }
}

# 対象アプリ（2026-12-21実機確定パッケージID一式 + muse/sakiyomi 系自動検出）(P9O-02)
$basePackages = @(
    "app.muse.bandlimiter",
    "app.muse.puddingeq",
    "app.muse.sakiyomi",
    "app.sakiyomi.mobile",
    "com.facebook.aura",
    "com.google.android.gm",
    "com.ntt.ocnmobileone",
    "com.spotify.music",
    "jp.naver.line.android",
    "com.brave.browser",
    "com.google.android.youtube",
    "com.twitter.android"
)
# 自動検出から除外する凍結アプリ等 (DRY-02)
$ExcludedAutoProtectPackages = @(
    "app.muse.keibamonitor"
)
$allExcluded = @($ExcludedAutoProtectPackages + $ExtraExcluded) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Sort-Object -Unique
$autoMatchedRaw = @($pkgUidMap.Keys | Where-Object { $_ -match "muse|sakiyomi" })
foreach ($exPkg in ($autoMatchedRaw | Where-Object { $allExcluded -contains $_ })) {
    Write-Host "[Phase 0 / Exclude] 除外リスト対象のため自動監視から除外: $exPkg" -ForegroundColor DarkGray
}
$autoMatched = @($autoMatchedRaw | Where-Object { $allExcluded -notcontains $_ })
$targetPackages = @($basePackages + $autoMatched + $ExtraPackages) | Sort-Object -Unique

# Doze 完全免除禁止対象 (projects/pixel9-opt.md 確定方針)
$dozeProhibited = @(
    "app.muse.bandlimiter",
    "app.muse.puddingeq",
    "app.muse.sakiyomi",
    "app.sakiyomi.mobile",
    "com.spotify.music",
    "com.facebook.aura",
    "com.ntt.ocnmobileone"
)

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

    $dsWhite = if ($dsWhitelistUids.Contains($uidStr)) { "yes" } else { "no" }
    $dozeWhite = if ($dozeMap.ContainsKey($pkg)) { $dozeMap[$pkg] } else { "no" }

    $bucketRes = Invoke-Adb @("shell", "am", "get-standby-bucket", $pkg)
    $bucketVal = ($bucketRes.Output -split "`r?`n" | Where-Object { $_.Trim() -ne "" } | Select-Object -First 1)
    if (-not $bucketVal) { $bucketVal = "(empty)" }

    $appOpsRes = Invoke-Adb @("shell", "cmd", "appops", "get", $pkg)
    $appStateLines.Add("ds_white: $dsWhite | doze_white: $dozeWhite")
    $appStateLines.Add("standby_bucket (exit=$($bucketRes.ExitCode)): $bucketVal")
    $appStateLines.Add("--- cmd appops get $pkg (exit=$($appOpsRes.ExitCode)) ---")
    $appStateLines.Add($appOpsRes.Output)

    $bgOp = ($appOpsRes.Output -split "`r?`n" | Where-Object { $_ -match "RUN_ANY_IN_BACKGROUND|RUN_IN_BACKGROUND" }) -join "; "
    if ($bgOp -eq "") { $bgOp = "(default/unset)" }
    $summaryAppLines.Add((
        "  - {0,-28} uid={1,-7} bucket={2,-6} ds_white={3,-3} doze_white={4,-9} bg_ops={5}" -f
        $pkg, $uidStr, $bucketVal.Trim(), $dsWhite, $dozeWhite, $bgOp.Trim()
    ))
}
Write-Utf8File -Path (Join-Path $OutDir "05_target_apps_state.txt") -Content (($appStateLines -join "`n") + "`n")

# --- 8. ネットワーク・VPN・ルーティング ---
Write-Host "[7/9] ネットワーク・VPN状態を取得中..."
$ip4 = Invoke-Adb @("shell", "ip", "route")
$ip6 = Invoke-Adb @("shell", "ip", "-6", "route")
$conn = Invoke-Adb @("shell", "dumpsys", "connectivity")

$netRawText = @"
=== ip route (exit=$($ip4.ExitCode)) ===
$($ip4.Output)

=== ip -6 route (exit=$($ip6.ExitCode)) ===
$($ip6.Output)

=== dumpsys connectivity (exit=$($conn.ExitCode)) ===
$($conn.Output)
"@
if ($rawDir -ne "") {
    Write-Utf8File -Path (Join-Path $rawDir "06_network_vpn.txt") -Content $netRawText
}
Write-Utf8File -Path (Join-Path $OutDir "06_network_vpn.txt") -Content (Mask-SensitiveText -Text $netRawText -DeviceSerial $script:Serial -Mode "generic")

# --- 9. ベースライン計測 (batterystats / netstats / meminfo / thermal) ---
Write-Host "[8/9] batterystats / netstats を取得中（数秒かかります）..."
Save-AdbShell -FilePath (Join-Path $OutDir "07_batterystats_full.txt") -ShellCommand "dumpsys batterystats" -Header "dumpsys batterystats" -MaskMode "generic" -RawOutDir $rawDir | Out-Null
$blBattRes = Save-AdbShell -FilePath (Join-Path $OutDir "07_batterystats_bandlimiter.txt") -ShellCommand "dumpsys batterystats app.muse.bandlimiter" -Header "dumpsys batterystats app.muse.bandlimiter" -MaskMode "generic" -RawOutDir $rawDir
Save-AdbShell -FilePath (Join-Path $OutDir "08_netstats.txt") -ShellCommand "dumpsys netstats" -Header "dumpsys netstats" -MaskMode "generic" -RawOutDir $rawDir | Out-Null

Write-Host "[9/9] meminfo / thermalservice を取得中..."
$memRes   = Invoke-Adb @("shell", "dumpsys", "meminfo")
$thermRes = Invoke-Adb @("shell", "dumpsys", "thermalservice")
$memThermText = @"
=== dumpsys thermalservice (exit=$($thermRes.ExitCode)) ===
$($thermRes.Output)

=== dumpsys meminfo (exit=$($memRes.ExitCode)) ===
$($memRes.Output)
"@
Write-Utf8File -Path (Join-Path $OutDir "09_meminfo_thermal.txt") -Content (Mask-SensitiveText -Text $memThermText -DeviceSerial $script:Serial -Mode "generic")

# --- 10. 読みやすいサマリー出力 (P9O-04, P9O-09) ---
$blExcerptRaw = ($blBattRes.Output -split "`r?`n" | Select-Object -First 40) -join "`n"
$blExcerpt = Mask-SensitiveText -Text $blExcerptRaw -DeviceSerial $script:Serial -Mode "generic"
$dozeUserLine = if ($dozeUserList.Count -gt 0) { ($dozeUserList | Sort-Object -Unique) -join ", " } else { "(none)" }
$dozeViolations = @($dozeUserList | Where-Object { $dozeProhibited -contains $_ } | Sort-Object -Unique)
$dozeAuditNote = if ($dozeViolations.Count -gt 0) {
    "WARNING: Doze免除禁止対象が user whitelist に含まれています -> $($dozeViolations -join ', ')"
} else {
    "OK（自作アプリ・Spotify・aura・OCNは user whitelist に未登録）"
}

$summaryText = @"
Pixel 9 Phase 0 ベースラインサマリー（機微情報マスク済み）
============================================================
取得日時      : $(Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz")
モデル        : $model ($device)
Android / SDK : $androidVer (SDK $sdkVer) / Patch $secPatch
Build ID      : $buildId
Uptime        : $uptime

[Data Saver / NetPolicy]
$($npRestrict.Output.Trim())

[Doze User Whitelist 監査（確定方針: 自作アプリ/Spotify等は追加禁止）]
user_whitelist: $dozeUserLine
audit_status  : $dozeAuditNote

[対象・保護アプリの UID / Standby Bucket / Data Saver / Doze / AppOps]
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
Write-Host "[注意] 公開リポジトリへバックアップフォルダ丸ごとをコミットしないでください。共有は内容確認済みの summary.txt に限定してください。" -ForegroundColor Yellow
