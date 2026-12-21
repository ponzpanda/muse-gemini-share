<#
.SYNOPSIS
    Pixel 9 Phase 1〜3 段階的最適化・ロールバックスクリプト（改訂版 / 非root ADB / デフォルト dry-run）

.DESCRIPTION
    確定方針（projects/pixel9-opt.md）および安全審査指摘（P9O-01..10）を反映した改訂版です。
    - デフォルトは完全な dry-run（変更コマンドのプレビューのみ、端末変更ゼロ）
    - -Apply 指定時のみ変更を実行し、事前に無害キー往復テスト＋フェーズ別読み取り権限疎通を実施 (P9O-10)
    - ハードブロックリスト（com.facebook.aura 含む）＆2026-12-21実機確定保護リストへの制限を強制拒否 (P9O-02)
    - Phase 2 で deviceidle whitelist（Doze完全免除）への追加は一切行わない（読み取り監査＋自作アプリ standby active 維持）(P9O-01)
    - Standby Bucket 冪等化・厳密コード変換 (5..50)・AppOps 未設定時の default 復元 (P9O-03, P9O-07)
    - 適用成功（exit=0）した変更のみロールバック対象として記録し、保護ホワイトリスト追加の誤巻き戻しを防止 (P9O-05, P9O-06)

.PARAMETER Phase
    実行するフェーズ番号（1: ネットワーク/データセーバー, 2: バッテリー/Standby Bucket/AppOps, 3: ART/アニメーション）。
    -Undo 指定時は省略可。

.PARAMETER Apply
    実際に変更を適用します（省略時は dry-run プレビューのみ）。

.PARAMETER Undo
    過去の実行時に生成されたロールバックJSONファイルのパスを指定し、成功した変更のみ逆順に復元します。

.PARAMETER Serial
    複数端末接続時に指定する ADB シリアル番号。

.PARAMETER LogDir
    ロールバックログの出力先ディレクトリ（省略時: .\pixel9_opt_logs）。

.PARAMETER ExtraProtected
    追加で保護対象に含めるパッケージ名の配列。

.PARAMETER ExtraExcluded
    自動保護（muse|sakiyomi 自動検出等）から除外する凍結アプリ等のパッケージ名配列。

.PARAMETER ExtraCompile
    Phase 3 で追加コンパイル（speed-profile）したいパッケージ名の配列。

.PARAMETER IncludeBrave
    Phase 2 で Brave (com.brave.browser) の standby working_set 変更も含める場合に明示指定（既定: オフ、active維持）。

.PARAMETER UndoProtectedWhitelist
    Phase 1 で新規追加した保護アプリの Data Saver whitelist を -Undo 時に削除対象へ含める場合のみ指定（既定: オフ）。

.PARAMETER SkipRoundTripTest
    事前往復テストをスキップします（通常は指定不要）。

.EXAMPLE
    .\pixel9_optimize.ps1 -Phase 1
    .\pixel9_optimize.ps1 -Phase 2
    .\pixel9_optimize.ps1 -Phase 2 -Apply
    .\pixel9_optimize.ps1 -Phase 2 -IncludeBrave -Apply
    .\pixel9_optimize.ps1 -Undo .\pixel9_opt_logs\rollback_phase2_20261221_193000.json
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
    [string[]]$ExtraExcluded = @(),
    [string[]]$ExtraCompile = @(),
    [switch]$IncludeBrave,
    [switch]$UndoProtectedWhitelist,
    [switch]$SkipRoundTripTest
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
function Write-Utf8File {
    param([string]$Path, [string]$Content)
    [System.IO.File]::WriteAllText($Path, $Content, $Utf8NoBom)
}

# --- ハードブロックリスト（制限・無効化を絶対禁止するシステム中核 + Claude/Muse本体）(P9O-02) ---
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
    "com.google.android.as",
    "com.facebook.aura"
)

# --- ユーザー保護アプリ（2026-12-21実機確定パッケージID一式）(P9O-02) ---
$ProtectedPackages = @(
    "app.muse.bandlimiter",
    "app.muse.puddingeq",
    "app.muse.sakiyomi",
    "app.sakiyomi.mobile",
    "com.facebook.aura",
    "com.google.android.gm",
    "com.ntt.ocnmobileone",
    "com.spotify.music",
    "jp.naver.line.android"
)

# --- 自動保護対象から除外する凍結アプリ等 (DRY-02) ---
# muse|sakiyomi 自動検出および保護リスト・standby active 維持から除外し、現状（例: restricted）を維持する
$ExcludedAutoProtectPackages = @(
    "app.muse.keibamonitor"
)

# --- 自作アプリ群（Data Saver whitelist + standby active 維持、deviceidle whitelist 禁止）(P9O-01) ---
$SelfMadeActiveBase = @(
    "app.muse.bandlimiter",
    "app.muse.puddingeq",
    "app.muse.sakiyomi",
    "app.sakiyomi.mobile"
)

# --- Doze 完全免除禁止対象（読み取り監査で誤登録を検知する用）(P9O-01) ---
$DozeProhibitedPackages = @(
    "app.muse.bandlimiter",
    "app.muse.puddingeq",
    "app.muse.sakiyomi",
    "app.sakiyomi.mobile",
    "com.spotify.music",
    "com.facebook.aura",
    "com.ntt.ocnmobileone",
    "com.google.android.youtube",
    "com.twitter.android",
    "com.brave.browser"
)

# --- Phase 2 でバックグラウンド制限対象とするアプリ（Prime Video 等の既存手動設定は触らない） ---
$Phase2TargetApps = @(
    @{ Package = "com.google.android.youtube"; Bucket = "rare";        RestrictBgOp = $true;  Optional = $false },
    @{ Package = "com.twitter.android";        Bucket = "rare";        RestrictBgOp = $true;  Optional = $false },
    @{ Package = "com.brave.browser";          Bucket = "working_set"; RestrictBgOp = $false; Optional = $true  }
)

# --- Phase 3 で ART speed-profile 最適化を行う常用アプリ (P9O-10) ---
$Phase3CompileApps = @(
    "app.muse.bandlimiter",
    "com.brave.browser",
    "com.spotify.music",
    "jp.naver.line.android",
    "com.facebook.aura"
)

# --- Standby Bucket 厳密変換 (P9O-03) ---
function Resolve-StandbyBucketName {
    param([AllowEmptyString()][string]$RawOutput)
    if ([string]::IsNullOrWhiteSpace($RawOutput)) { return $null }
    $firstLine = ($RawOutput -split "`r?`n" | Where-Object { $_.Trim() -ne "" } | Select-Object -First 1)
    if (-not $firstLine) { return $null }
    $code = $firstLine.Trim()
    $bucketMap = @{
        "5"  = "exempted"
        "10" = "active"
        "20" = "working_set"
        "30" = "frequent"
        "40" = "rare"
        "45" = "restricted"
        "50" = "never"
    }
    if ($bucketMap.ContainsKey($code)) {
        return $bucketMap[$code]
    }
    return $null
}

# --- AppOps RUN_ANY_IN_BACKGROUND 厳密パース (P9O-07) ---
function Resolve-RunAnyBgMode {
    param([AllowEmptyString()][string]$RawOutput)
    if ([string]::IsNullOrWhiteSpace($RawOutput)) { return $null }
    if ($RawOutput -match "RUN_ANY_IN_BACKGROUND:\s*(allow|ignore|deny|default|foreground)\b") {
        return $Matches[1].ToLowerInvariant()
    }
    if ($RawOutput -match "(?i)No operations\.") {
        return "default"
    }
    return $null
}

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
    if ($devRes.ExitCode -ne 0) {
        Write-Error "adb devices の実行に失敗しました: $($devRes.Output)"
        exit 1
    }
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
    } else {
        $script:Serial = $Serial
    }
}

# --- 事前往復テスト + フェーズ別読み取り疎通確認 (P9O-10) ---
function Invoke-RoundTripSelfTest {
    param([int]$TargetPhase)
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

    switch ($TargetPhase) {
        1 {
            $npCheck = Invoke-Adb @("shell", "cmd", "netpolicy", "get", "restrict-background")
            if ($npCheck.ExitCode -ne 0) {
                Write-Error "事前疎通失敗: cmd netpolicy get が非0終了 ($($npCheck.Output))。中止します。"
                exit 1
            }
        }
        2 {
            $amCheck = Invoke-Adb @("shell", "am", "get-standby-bucket", "android")
            $opCheck = Invoke-Adb @("shell", "cmd", "appops", "get", "app.muse.bandlimiter", "RUN_ANY_IN_BACKGROUND")
            if ($amCheck.ExitCode -ne 0 -or $opCheck.ExitCode -ne 0) {
                Write-Error "事前疎通失敗: am/appops 読み取りに失敗 (am=$($amCheck.ExitCode), appops=$($opCheck.ExitCode))。中止します。"
                exit 1
            }
        }
        3 {
            $animCheck = Invoke-Adb @("shell", "settings", "get", "global", "window_animation_scale")
            if ($animCheck.ExitCode -ne 0) {
                Write-Error "事前疎通失敗: settings get window_animation_scale に失敗。中止します。"
                exit 1
            }
        }
    }

    Write-Host "[Safety] 往復テスト＋Phase $TargetPhase 疎通チェック合格" -ForegroundColor Green
}

# --- 1コマンドロールバック (-Undo) (P9O-06) ---
if ($Undo -ne "") {
    if (-not (Test-Path $Undo)) {
        Write-Error "ロールバックファイルが見つかりません: $Undo"
        exit 1
    }
    Ensure-AdbDevice
    $log = Get-Content -Path $Undo -Raw -Encoding UTF8 | ConvertFrom-Json
    $actions = @($log.actions)
    [array]::Reverse($actions)

    Write-Host "[Undo] 対象端末: $script:Serial" -ForegroundColor Yellow
    Write-Host "[Undo] ログ    : $Undo ($($actions.Count) 件を逆順確認)" -ForegroundColor Yellow

    foreach ($act in $actions) {
        $hasSucceededProp = $null -ne $act.PSObject.Properties["apply_succeeded"]
        if ($hasSucceededProp -and (-not $act.apply_succeeded)) {
            Write-Host "  [SKIP] $($act.description) (適用時失敗のため復元不要)" -ForegroundColor DarkGray
            continue
        }
        if (-not $act.undo_cmd -or $act.undo_cmd -eq "") {
            Write-Host "  [SKIP] $($act.description) (復元不要/保護対象)" -ForegroundColor DarkGray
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
    Write-Host "使い方: .\pixel9_optimize.ps1 -Phase <1|2|3> [-Apply] [-IncludeBrave] または -Undo <rollback.json>" -ForegroundColor Yellow
    exit 0
}

Ensure-AdbDevice

# --- パッケージ・UID 取得 ---
$pkgListRes = Invoke-Adb @("shell", "pm", "list", "packages", "-U")
if ($pkgListRes.ExitCode -ne 0) {
    Write-Error "pm list packages -U の取得に失敗しました: $($pkgListRes.Output)"
    exit 1
}
$pkgUid = @{}
foreach ($line in ($pkgListRes.Output -split "`r?`n")) {
    if ($line -match "^package:([^\s]+)\s+uid:(\d+)") {
        $pkgUid[$Matches[1]] = $Matches[2]
    }
}

# 除外リスト（凍結アプリ等）を構築し、muse / sakiyomi 自動検出・保護リスト・自作アプリ維持から除外 (DRY-02)
$allExcluded = @($ExcludedAutoProtectPackages + $ExtraExcluded) | Where-Object { -not [string]::IsNullOrWhiteSpace($_) } | Sort-Object -Unique
$autoMatchedRaw = @($pkgUid.Keys | Where-Object { $_ -match "muse|sakiyomi" })
foreach ($exPkg in ($autoMatchedRaw | Where-Object { $allExcluded -contains $_ })) {
    Write-Host "[Exclude] 除外リスト対象のため自動保護をスキップ: $exPkg" -ForegroundColor DarkGray
}
$autoProtected = @($autoMatchedRaw | Where-Object { $allExcluded -notcontains $_ })
$allProtected = @($ProtectedPackages + $autoProtected + $ExtraProtected) | Where-Object { $allExcluded -notcontains $_ } | Sort-Object -Unique
$selfMadeActiveApps = @($SelfMadeActiveBase + $autoProtected) | Where-Object { $allExcluded -notcontains $_ } | Sort-Object -Unique

$sdkIntRaw = (Invoke-Adb @("shell", "getprop", "ro.build.version.sdk")).Output.Trim()
$sdkInt = if ($sdkIntRaw -match '^\d+$') { [int]$sdkIntRaw } else { 0 }
$model  = (Invoke-Adb @("shell", "getprop", "ro.product.model")).Output.Trim()

Write-Host "============================================================" -ForegroundColor Cyan
Write-Host "Pixel 9 最適化 Phase $Phase (改訂版) | 端末: $model (SDK $sdkInt / $script:Serial)" -ForegroundColor Cyan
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
        # Phase 1: Data Saver + 保護アプリのバックグラウンド通信ホワイトリスト (P9O-02, P9O-05)
        $curRestrictRes = Invoke-Adb @("shell", "cmd", "netpolicy", "get", "restrict-background")
        $curWhiteRes    = Invoke-Adb @("shell", "cmd", "netpolicy", "list", "restrict-background-whitelist")
        if ($curRestrictRes.ExitCode -ne 0 -or $curWhiteRes.ExitCode -ne 0) {
            Write-Error "cmd netpolicy 状態の読み取りに失敗しました (restrict=$($curRestrictRes.ExitCode), whitelist=$($curWhiteRes.ExitCode))。安全のため中止します。"
            exit 1
        }
        $curRestrict = $curRestrictRes.Output.Trim()

        $curWhiteUidSet = New-Object 'System.Collections.Generic.HashSet[string]'
        foreach ($tok in ($curWhiteRes.Output -split '\s+')) {
            if ($tok -match '^\d+$') { [void]$curWhiteUidSet.Add($tok) }
        }

        foreach ($pkg in $allProtected) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            $uid = $pkgUid[$pkg]
            if ($curWhiteUidSet.Contains($uid)) {
                Write-Host "[Phase 1] 既にホワイトリスト済み: $pkg (uid=$uid)" -ForegroundColor DarkGray
            } else {
                $undoWhitelistCmd = if ($UndoProtectedWhitelist) { "cmd netpolicy remove restrict-background-whitelist $uid" } else { "" }
                $undoNote = if ($UndoProtectedWhitelist) { "" } else { " [保護設定のため既定undo対象外]" }
                Add-Action `
                    -Description "データセーバー除外ホワイトリスト追加: $pkg (uid=$uid)$undoNote" `
                    -ApplyCmd "cmd netpolicy add restrict-background-whitelist $uid" `
                    -UndoCmd  $undoWhitelistCmd `
                    -PreviousValue "not_whitelisted"
            }
        }

        if ($curRestrict -match "(?i)\benabled\b") {
            Write-Host "[Phase 1] Data Saver (restrict-background) は既に有効です。" -ForegroundColor DarkGray
        } elseif ($curRestrict -match "(?i)\bdisabled\b") {
            Add-Action `
                -Description "OS Data Saver (restrict-background) を有効化" `
                -ApplyCmd "cmd netpolicy set restrict-background true" `
                -UndoCmd  "cmd netpolicy set restrict-background false" `
                -PreviousValue $curRestrict
        } else {
            Write-Warning "[Phase 1] restrict-background の現在値が判定不能 ('$curRestrict') のため、変更をスキップします。"
        }

        Write-Host ""
        Write-Host "[補足] 5G→4G 固定はデュアルSIM (OCN + povo2.0) のスロット差異で VoLTE 不具合を避けるため、" -ForegroundColor DarkYellow
        Write-Host "       ADB ではなく端末の『設定 → ネットワークとインターネット → SIM → 優先ネットワークの種類 → 4G』で行ってください。" -ForegroundColor DarkYellow
    }

    2 {
        # Phase 2: Doze読み取り監査のみ + 自作アプリ standby active 維持 + 制限対象アプリ調整 (P9O-01, P9O-03, P9O-07)
        $dozeRes = Invoke-Adb @("shell", "dumpsys", "deviceidle", "whitelist")
        if ($dozeRes.ExitCode -eq 0) {
            $userDozePkgs = @()
            foreach ($line in ($dozeRes.Output -split "`r?`n")) {
                if ($line.Trim() -match '^user,([^,\s]+)(?:,\d+)?$') {
                    $userDozePkgs += $Matches[1]
                }
            }
            $violations = @($userDozePkgs | Where-Object { $DozeProhibitedPackages -contains $_ } | Sort-Object -Unique)
            Write-Host "[Phase 2 / Doze監査(読取専用)] 現行 user whitelist: $(if ($userDozePkgs.Count -gt 0) { ($userDozePkgs | Sort-Object -Unique) -join ', ' } else { '(none)' })" -ForegroundColor Cyan
            if ($violations.Count -gt 0) {
                Write-Warning "[Phase 2 / Doze監査] 確定方針で Doze 免除禁止のアプリが user whitelist に含まれています: $($violations -join ', ')（自動変更は行いません）"
            } else {
                Write-Host "[Phase 2 / Doze監査] OK（確定方針どおり deviceidle whitelist への追加は行いません）" -ForegroundColor DarkGray
            }
        } else {
            Write-Warning "[Phase 2 / Doze監査] dumpsys deviceidle whitelist の読み取りに失敗しました。"
        }

        # 自作アプリ群の standby active (10) 維持確認 (P9O-01)
        foreach ($pkg in $selfMadeActiveApps) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            $bRes = Invoke-Adb @("shell", "am", "get-standby-bucket", $pkg)
            if ($bRes.ExitCode -ne 0) {
                Write-Warning "[Phase 2] standby-bucket 取得失敗のためスキップ: $pkg ($($bRes.Output))"
                continue
            }
            $prevBucket = Resolve-StandbyBucketName -RawOutput $bRes.Output
            if (-not $prevBucket) {
                Write-Warning "[Phase 2] standby-bucket 値不明 ('$($bRes.Output.Trim())') のためスキップ: $pkg"
                continue
            }
            if ($prevBucket -eq "active") {
                Write-Host "[Phase 2] 自作アプリ standby active 維持済み: $pkg" -ForegroundColor DarkGray
            } elseif ($prevBucket -eq "exempted") {
                Write-Host "[Phase 2] 自作アプリ exempted のため変更スキップ: $pkg" -ForegroundColor DarkGray
            } else {
                Add-Action `
                    -Description "自作アプリ Standby Bucket を active へ維持: $pkg ($prevBucket -> active)" `
                    -ApplyCmd "am set-standby-bucket $pkg active" `
                    -UndoCmd  "am set-standby-bucket $pkg $prevBucket" `
                    -PreviousValue $bRes.Output.Trim()
            }
        }

        # 制限対象アプリ
        foreach ($t in $Phase2TargetApps) {
            $pkg = $t.Package
            if ($t.Optional -and (-not $IncludeBrave)) {
                Write-Host "[Phase 2] オプション対象のため既定スキップ: $pkg（working_set 変更を含める場合は -IncludeBrave を指定）" -ForegroundColor DarkGray
                continue
            }
            if (-not $pkgUid.ContainsKey($pkg)) {
                Write-Host "[Phase 2] 未インストールのためスキップ: $pkg" -ForegroundColor DarkGray
                continue
            }
            if ($HardBlocklist -contains $pkg -or $allProtected -contains $pkg) {
                Write-Warning "[BLOCKED] 保護/禁止リストに該当するため拒否: $pkg"
                continue
            }

            $curBucketRes = Invoke-Adb @("shell", "am", "get-standby-bucket", $pkg)
            if ($curBucketRes.ExitCode -ne 0) {
                Write-Warning "[Phase 2] standby-bucket 取得失敗のためスキップ: $pkg ($($curBucketRes.Output))"
            } else {
                $prevBucketName = Resolve-StandbyBucketName -RawOutput $curBucketRes.Output
                if (-not $prevBucketName) {
                    Write-Warning "[Phase 2] standby-bucket 値不明 ('$($curBucketRes.Output.Trim())') のためスキップ: $pkg"
                } elseif ($prevBucketName -eq "exempted") {
                    Write-Warning "[Phase 2] exempted のため変更スキップ: $pkg"
                } elseif ($prevBucketName -eq $t.Bucket) {
                    Write-Host "[Phase 2] 既に Standby Bucket=$($t.Bucket): $pkg" -ForegroundColor DarkGray
                } else {
                    Add-Action `
                        -Description "Standby Bucket 変更: $pkg ($prevBucketName -> $($t.Bucket))" `
                        -ApplyCmd "am set-standby-bucket $pkg $($t.Bucket)" `
                        -UndoCmd  "am set-standby-bucket $pkg $prevBucketName" `
                        -PreviousValue $curBucketRes.Output.Trim()
                }
            }

            if ($t.RestrictBgOp) {
                $curOpRes = Invoke-Adb @("shell", "cmd", "appops", "get", $pkg, "RUN_ANY_IN_BACKGROUND")
                if ($curOpRes.ExitCode -ne 0) {
                    Write-Warning "[Phase 2] appops 取得失敗のためスキップ: $pkg ($($curOpRes.Output))"
                    continue
                }
                $curOpOut = $curOpRes.Output.Trim()
                $prevMode = Resolve-RunAnyBgMode -RawOutput $curOpOut
                if (-not $prevMode) {
                    Write-Warning "[Phase 2] RUN_ANY_IN_BACKGROUND 状態不明 ('$curOpOut') のためスキップ: $pkg"
                    continue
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
        # Phase 3: Pixel 9 (AOSP) 向け非破壊チューニング（アニメーション 0.5x + 常用アプリ ART speed-profile）(P9O-10)
        foreach ($key in @("window_animation_scale", "transition_animation_scale", "animator_duration_scale")) {
            $curRes = Invoke-Adb @("shell", "settings", "get", "global", $key)
            if ($curRes.ExitCode -ne 0) {
                Write-Warning "[Phase 3] $key の読み取りに失敗したためスキップ。"
                continue
            }
            $curVal = $curRes.Output.Trim()
            $isAlreadyHalf = $false
            [double]$numVal = 0.0
            if ([double]::TryParse($curVal, [System.Globalization.NumberStyles]::Float, [System.Globalization.CultureInfo]::InvariantCulture, [ref]$numVal)) {
                if ([math]::Abs($numVal - 0.5) -lt 0.0001) {
                    $isAlreadyHalf = $true
                }
            }
            if ($isAlreadyHalf) {
                Write-Host "[Phase 3] 既に 0.5: $key ($curVal)" -ForegroundColor DarkGray
            } else {
                $undoCmd = if ($curVal -eq "" -or $curVal -eq "null") {
                    "settings delete global $key"
                } else {
                    "settings put global $key $curVal"
                }
                $displayPrev = if ($curVal -eq "" -or $curVal -eq "null") { "default(unset)" } else { $curVal }
                Add-Action `
                    -Description "アニメーション速度調整: $key ($displayPrev -> 0.5)" `
                    -ApplyCmd "settings put global $key 0.5" `
                    -UndoCmd  $undoCmd `
                    -PreviousValue $curVal
            }
        }

        $compileList = @($Phase3CompileApps + $ExtraCompile) | Sort-Object -Unique
        foreach ($pkg in $compileList) {
            if (-not $pkgUid.ContainsKey($pkg)) { continue }
            Add-Action `
                -Description "ART プロファイル最適化 (speed-profile): $pkg" `
                -ApplyCmd "cmd package compile -m speed-profile -f $pkg" `
                -UndoCmd  "" `
                -PreviousValue "profile_guided_compile"
        }

        $freezer = (Invoke-Adb @("shell", "device_config", "get", "activity_manager_native_boot", "use_freezer")).Output.Trim()
        Write-Host "[Phase 3] 現在の Cached Apps Freezer 状態 (use_freezer / 読取専用): $freezer" -ForegroundColor Cyan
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
    Invoke-RoundTripSelfTest -TargetPhase $Phase
}

New-Item -ItemType Directory -Path $LogDir -Force | Out-Null
$ts = Get-Date -Format "yyyyMMdd_HHmmss"
$rollbackPath = Join-Path $LogDir "rollback_phase${Phase}_${ts}.json"

$executed = New-Object System.Collections.Generic.List[object]
foreach ($item in $plan) {
    Write-Host "[APPLY] $($item.description)" -ForegroundColor Yellow
    $res = Invoke-Adb @("shell", $item.apply_cmd)
    $succeeded = ($res.ExitCode -eq 0)
    $recordedUndo = if ($succeeded) { $item.undo_cmd } else { "" }
    $executed.Add([PSCustomObject]@{
        description     = $item.description
        previous_value  = $item.previous_value
        apply_cmd       = $item.apply_cmd
        apply_succeeded = $succeeded
        undo_cmd        = $recordedUndo
        exit_code       = $res.ExitCode
        output          = $res.Output
    })
    if (-not $succeeded) {
        Write-Warning "コマンドが非0で終了 (exit=$($res.ExitCode))。ロールバック対象から除外しました: $($res.Output)"
    }
}

$logObj = [PSCustomObject]@{
    schema     = "pixel9-opt-rollback/2"
    phase      = $Phase
    applied_at = (Get-Date -Format "yyyy-MM-ddTHH:mm:sszzz")
    device     = $model
    sdk_int    = $sdkInt
    serial     = "[REDACTED_SERIAL]"
    actions    = $executed
}
Write-Utf8File -Path $rollbackPath -Content ($logObj | ConvertTo-Json -Depth 5)

Write-Host ""
Write-Host "Phase $Phase の適用が完了しました。" -ForegroundColor Green
Write-Host "ロールバックログ: $rollbackPath" -ForegroundColor Cyan
Write-Host "元に戻すには次を実行してください:" -ForegroundColor Cyan
Write-Host "  .\pixel9_optimize.ps1 -Undo `"$rollbackPath`"" -ForegroundColor White
