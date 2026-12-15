# SF6 session kit - main session script (v3.1).
# Replaces PowerShell samplers (sampler.ps1 / net-sampler.ps1 / nvidia-smi)
# with a single lightweight SF6SystemProbe.exe, defaults xperf to OFF
# (-DeepTrace opt-in), records PresentMon columns in meta.json, fixes
# R3-001/R3-002, and launches publish-session.ps1 asynchronously after DONE.
#
# Usage:
#   session.ps1 [-Test] [-DeepTrace] [-KeepEtl] [-SysIntervalMs 5000] [-NoPublish]
param(
  [switch]$Test,
  [switch]$DeepTrace,
  [switch]$KeepEtl,
  [int]$SysIntervalMs = 5000,
  [string]$KitDir = $PSScriptRoot,
  [string]$SessionsRoot = '',
  [switch]$NoPublish
)

$ErrorActionPreference = 'Continue'
$kit = $KitDir
$flags = Join-Path $kit 'flags'
if ([string]::IsNullOrWhiteSpace($SessionsRoot)) {
  $sessionsRoot = Join-Path (Split-Path $kit -Parent) 'sessions'
} else {
  $sessionsRoot = $SessionsRoot
}
$xperf = 'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe'
foreach ($d in @($flags, $sessionsRoot)) {
  if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}

$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
$sessionDir = Join-Path $sessionsRoot $stamp
New-Item -ItemType Directory -Path $sessionDir -Force | Out-Null
$logFile = Join-Path $sessionDir 'session.log'

function Log($m) {
  $line = '{0} {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
  Add-Content -Path $logFile -Value $line -Encoding utf8
}

function Get-Cpu0ExcludedMask {
  $n = [Environment]::ProcessorCount
  if ($n -le 1) { return [IntPtr]1 }
  $capped = [Math]::Min($n, 62)
  if ($capped -ge 6) {
    $lowHalf = [int][Math]::Floor($capped / 2)
    $all = ([int64]1 -shl $capped) - 1
    $lowMask = ([int64]1 -shl $lowHalf) - 1
    return [IntPtr]($all -band (-bnot $lowMask))
  }
  return [IntPtr]((([int64]1 -shl $capped) - 1) -band (-bnot [int64]1))
}

function Set-RecorderPriorityAndAffinity {
  param(
    [object]$Proc,
    [string]$Label
  )
  if ($null -eq $Proc) { return }
  try {
    $p = Get-Process -Id $Proc.Id -ErrorAction Stop
    $p.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal
    if ([Environment]::ProcessorCount -ge 2) {
      $mask = Get-Cpu0ExcludedMask
      $p.ProcessorAffinity = $mask
      Log ("{0} tuned: BelowNormal affinity=0x{1:X}" -f $Label, $mask.ToInt64())
    } else {
      Log ("{0} tuned: BelowNormal" -f $Label)
    }
  } catch {
    Log ("{0} priority/affinity tune skipped: {1}" -f $Label, $_.Exception.Message)
  }
}

# --- OpenWrt probe module ---
$Script:RouterHost = 'root@192.168.1.1'
$Script:RouterKeyPath = Join-Path $kit 'keys\openwrt_sf6_ed25519'
$Script:SshCommonOpts = @(
  '-i', $Script:RouterKeyPath,
  '-o', 'BatchMode=yes',
  '-o', 'StrictHostKeyChecking=accept-new',
  '-o', 'ConnectTimeout=4'
)

function Clear-StaleKernelTraces {
  param([string]$XperfExe)
  if (Test-Path $XperfExe) {
    & $XperfExe -stop 2>$null | Out-Null
    & $XperfExe -stop SF6KernelSession 2>$null | Out-Null
    & $XperfExe -stop 'NT Kernel Logger' 2>$null | Out-Null
  }
}

function Get-RunningBgApps {
  $watch = @(
    'chrome', 'brave', 'msedge', 'firefox', 'discord', 'obs64',
    'Antigravity', 'language_server', 'lghub_agent',
    'GPU Tweak III', 'Intelligent standby list cleaner ISLC'
  )
  $found = New-Object System.Collections.Generic.List[string]
  foreach ($name in $watch) {
    if (Get-Process -Name $name -ErrorAction SilentlyContinue) {
      $found.Add($name)
    }
  }
  return @($found)
}

function Write-SessionMeta {
  param(
    [Parameter(Mandatory=$true)][string]$SessionDir,
    [Parameter(Mandatory=$true)][string]$Stamp,
    [Parameter(Mandatory=$true)][string]$SessionMode,
    [Parameter(Mandatory=$true)][bool]$IsDeepTrace,
    [Parameter(Mandatory=$true)][bool]$IsKeepEtl,
    [Parameter(Mandatory=$true)][int]$SysInterval,
    [string[]]$PresentMonColumns = @()
  )
  $tz = [System.TimeZoneInfo]::Local
  $now = Get-Date
  $bgApps = Get-RunningBgApps
  $meta = [ordered]@{
    session_id          = $Stamp
    session_mode        = $SessionMode
    mode                = $(if ($IsDeepTrace) { 'deep' } else { 'light' })
    deep_trace          = $IsDeepTrace
    keep_etl            = $IsKeepEtl
    kit_ver             = 'v3.1'
    probe_type          = 'native_exe'
    cpu_count           = [Environment]::ProcessorCount
    sys_interval_ms     = $SysInterval
    bg_apps             = $bgApps
    start_local_iso     = $now.ToString('o')
    start_utc_iso       = $now.ToUniversalTime().ToString('o')
    timezone_id         = $tz.Id
    utc_offset_hours    = $tz.GetUtcOffset($now).TotalHours
    router_target       = $Script:RouterHost
    router_enabled      = (Test-Path $Script:RouterKeyPath)
    presentmon_columns  = $PresentMonColumns
    frametime_time_note = 'TimeInDateTime is JST+9h on PresentMon 2.6; subtract 9 hours for JST wall clock'
  }
  $metaPath = Join-Path $SessionDir 'meta.json'
  $meta | ConvertTo-Json -Depth 4 | Set-Content -Path $metaPath -Encoding UTF8
}

function Update-MetaPresentMonColumns {
  param(
    [Parameter(Mandatory=$true)][string]$SessionDir,
    [Parameter(Mandatory=$true)][string]$FrametimeCsv
  )
  $metaPath = Join-Path $SessionDir 'meta.json'
  if (-not (Test-Path $metaPath) -or -not (Test-Path $FrametimeCsv)) { return }
  try {
    $headerLine = Get-Content -Path $FrametimeCsv -TotalCount 1 -ErrorAction Stop
    if ([string]::IsNullOrWhiteSpace($headerLine)) { return }
    $cols = @($headerLine -split ',' | ForEach-Object { $_.Trim() } | Where-Object { $_ -ne '' })
    $metaObj = Get-Content -Path $metaPath -Raw -Encoding UTF8 | ConvertFrom-Json
    $metaObj | Add-Member -NotePropertyName 'presentmon_columns' -NotePropertyValue $cols -Force
    $metaObj | ConvertTo-Json -Depth 4 | Set-Content -Path $metaPath -Encoding UTF8
    Log ("meta.json updated with {0} PresentMon columns" -f $cols.Count)
  } catch {
    Log ("meta.json presentmon_columns update failed: {0}" -f $_.Exception.Message)
  }
}

function Start-OpenWrtProbeAsync {
  param([Parameter(Mandatory=$true)][string]$Stamp)
  if (-not (Test-Path $Script:RouterKeyPath)) { return $null }
  $job = Start-Job -ScriptBlock {
    param($Opts, $Target, $SessionStamp)
    & ssh.exe @Opts $Target "/root/sf6_net_probe.sh start $SessionStamp" 2>&1
  } -ArgumentList (, $Script:SshCommonOpts), $Script:RouterHost, $Stamp
  return $job
}

function Stop-AndCollectOpenWrtProbe {
  param(
    [Parameter(Mandatory=$true)][string]$Stamp,
    [Parameter(Mandatory=$true)][string]$SessionDir,
    [object]$StartJob = $null
  )
  if ($null -ne $StartJob) {
    Wait-Job -Job $StartJob -Timeout 3 | Out-Null
    $jobOut = Receive-Job -Job $StartJob -ErrorAction SilentlyContinue
    if ($jobOut) { Log ("router start job: " + ($jobOut -join ' ')) }
    Remove-Job -Job $StartJob -Force -ErrorAction SilentlyContinue
  }
  if (-not (Test-Path $Script:RouterKeyPath)) {
    Log 'router probe skipped (SSH key not found)'
    return
  }
  $remoteDir = "/tmp/sf6_probe_${Stamp}"
  $errFile = Join-Path $SessionDir 'router-ssh-stderr.txt'
  & ssh.exe @($Script:SshCommonOpts) $Script:RouterHost "/root/sf6_net_probe.sh stop $Stamp" 2>$errFile | Out-Null
  $stopExit = $LASTEXITCODE
  Log "router probe stop exit=$stopExit"
  if ($stopExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    Log ("router probe stop stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
  & scp.exe '-O' @($Script:SshCommonOpts) "${Script:RouterHost}:${remoteDir}/*" "$SessionDir" 2>$errFile | Out-Null
  $scpExit = $LASTEXITCODE
  Log "router probe scp exit=$scpExit"
  if ($scpExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    Log ("router probe scp stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
  if (($stopExit -eq 0) -and ($scpExit -eq 0)) { Remove-Item $errFile -Force -ErrorAction SilentlyContinue }
  if ($scpExit -eq 0) {
    & ssh.exe @($Script:SshCommonOpts) $Script:RouterHost "rm -rf $remoteDir" 2>$null | Out-Null
  } else {
    Log "router probe remote files KEPT at $remoteDir (scp failed)"
  }
}

# --- single-run lock -------------------------------------------------------
$lockFile = Join-Path $flags 'SESSION-RUNNING.txt'
if (Test-Path $lockFile) {
  $old = (Get-Content $lockFile -Raw).Trim()
  $stale = $false
  if ($old -match 'pid=(\d+)') {
    if (-not (Get-Process -Id ([int]$Matches[1]) -ErrorAction SilentlyContinue)) { $stale = $true }
  }
  if ($stale) {
    Log "stale lock found (owner pid not alive); taking over ($old)"
    Remove-Item $lockFile -Force -ErrorAction SilentlyContinue
  } else {
    Log "abort: another session seems to be running ($old)"
    return
  }
}
[IO.File]::WriteAllText($lockFile, "session=$sessionDir pid=$PID started=$stamp")

# --- flags for Muse --------------------------------------------------------
[IO.File]::WriteAllText((Join-Path $flags "STARTED-$stamp.txt"), $sessionDir)
Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

# One-shot flag files so elevated SF6SessionStart can run a single DeepTrace / KeepEtl
# session without modifying the scheduled task, then automatically revert to Light mode.
$deepOnceFlag = Join-Path $kit 'deep-trace-once.enabled'
if (Test-Path $deepOnceFlag) {
  $DeepTrace = $true
  Remove-Item $deepOnceFlag -Force -ErrorAction SilentlyContinue
  Log 'one-shot deep-trace-once.enabled detected and consumed'
}
$keepEtlOnceFlag = Join-Path $kit 'keep-etl-once.enabled'
if (Test-Path $keepEtlOnceFlag) {
  $KeepEtl = $true
  Remove-Item $keepEtlOnceFlag -Force -ErrorAction SilentlyContinue
  Log 'one-shot keep-etl-once.enabled detected and consumed'
}

Log "session start v3.1 (test=$Test deepTrace=$DeepTrace keepEtl=$KeepEtl sysIntervalMs=$SysIntervalMs) dir=$sessionDir"

# --- session meta & OpenWrt probe start -------------------------------------
$sessionMode = if ($Test) { 'test' } else { 'live' }
Write-SessionMeta -SessionDir $sessionDir -Stamp $stamp -SessionMode $sessionMode -IsDeepTrace ([bool]$DeepTrace) -IsKeepEtl ([bool]$KeepEtl) -SysInterval $SysIntervalMs
$routerJob = Start-OpenWrtProbeAsync -Stamp $stamp
if ($null -ne $routerJob) { Log "router probe job started id=$($routerJob.Id)" } else { Log 'router probe skipped (SSH key not found)' }

# --- optional xperf kernel trace (-DeepTrace only) ---------------------------
$etlFile = Join-Path $sessionDir 'kernel.etl'
$xperfStarted = $false
if ($DeepTrace) {
  if (Test-Path $xperf) {
    Clear-StaleKernelTraces -XperfExe $xperf
    # Include FILENAME+FILE_IO+FILE_IO_INIT+DISK_IO so hardfaults.txt resolves real file paths instead of Unknown (0xffff...).
    & $xperf -on PROC_THREAD+LOADER+DPC+INTERRUPT+HARD_FAULTS+FILENAME+FILE_IO+FILE_IO_INIT+DISK_IO -f $etlFile -BufferSize 1024 -MinBuffers 32 -MaxBuffers 128 2>$null | Out-Null
    if ($LASTEXITCODE -eq 0) {
      $xperfStarted = $true
      Log 'xperf deep trace started (with FILENAME+FILE_IO+DISK_IO)'
    } else {
      Log "xperf start FAILED exit=$LASTEXITCODE"
    }
  } else {
    Log "xperf.exe NOT found at $xperf; deep trace skipped"
  }
} else {
  Log 'xperf skipped (v3.1 light mode; pass -DeepTrace to enable)'
}

# --- start single native system & LAN probe (replaces sampler.ps1 + net-sampler.ps1) ---
$probeStop = Join-Path $sessionDir 'probe-stop.txt'
$sysCsv = Join-Path $sessionDir 'system.csv'
$netCsv = Join-Path $sessionDir 'net.csv'
$probeExe = Join-Path $kit 'SF6SystemProbe.exe'
$probeProc = $null
if (Test-Path $probeExe) {
  $probeArgs = @(
    '--sys-out', $sysCsv,
    '--net-out', $netCsv,
    '--stopflag', $probeStop,
    '--lan-target', '192.168.1.1',
    '--sys-interval-ms', $SysIntervalMs.ToString(),
    '--net-interval-ms', '1000',
    '--ping-timeout-ms', '1000',
    '--maxseconds', '21600'
  )
  $probeProc = Start-Process $probeExe -ArgumentList $probeArgs -WindowStyle Hidden -PassThru
  Log "system probe pid=$($probeProc.Id)"
  Set-RecorderPriorityAndAffinity -Proc $probeProc -Label 'SF6SystemProbe'
} else {
  Log 'SF6SystemProbe.exe NOT found; system/net recording skipped'
}

# --- start controller input logger (OS-level XInput log; game is untouched) ------
$inputCsv = Join-Path $sessionDir 'inputs.csv'
$inputStop = Join-Path $sessionDir 'inputlog-stop.txt'
$inputProc = $null
$inputExe = Join-Path $kit 'SF6InputLogger.exe'
if (Test-Path $inputExe) {
  $inputArgs = '--out "' + $inputCsv + '" --stopflag "' + $inputStop + '" --maxseconds 21600'
  $inputProc = Start-Process $inputExe -ArgumentList $inputArgs -WindowStyle Hidden -PassThru
  Log "input logger pid=$($inputProc.Id)"
  Set-RecorderPriorityAndAffinity -Proc $inputProc -Label 'SF6InputLogger'
} else {
  Log 'input logger exe NOT found; skipped'
}

# --- optional OBS live recording (enabled by kit\obs-live-record.enabled) --------
$obsEnabled = Test-Path (Join-Path $kit 'obs-live-record.enabled')
if ($obsEnabled -and -not $Test -and (Test-Path $inputExe)) {
  if (-not (Get-Process obs64 -ErrorAction SilentlyContinue)) {
    Start-Process 'C:\Program Files\obs-studio\bin\64bit\obs64.exe' -ArgumentList '--profile', 'SF6コーチング' -WorkingDirectory 'C:\Program Files\obs-studio\bin\64bit'
    Log 'OBS launched by kit (profile SF6コーチング)'
  }
  Start-Process $inputExe -ArgumentList '--obs-start' -WindowStyle Hidden -RedirectStandardOutput (Join-Path $sessionDir 'obs-start-result.txt') | Out-Null
  Log 'OBS record start requested (async)'
} elseif ($obsEnabled -and $Test) {
  Log 'test mode: OBS live recording skipped'
}

# --- launch game / pick PresentMon target ------------------------------------
if ($Test) {
  $targetName = 'dwm'
  Log 'test mode: target dwm.exe, up to 30 s (1s STOP polling)'
} else {
  $targetName = 'StreetFighter6'
  Start-Process 'steam://rungameid/1364780'
  Log 'SF6 launch requested via steam'
}

$gameProc = $null
$stopFlagPath = Join-Path $flags "STOP-$stamp.txt"
$waitDeadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $waitDeadline) {
  if (Test-Path $stopFlagPath) { Log 'stop flag detected while waiting for target process'; break }
  $gameProc = Get-Process $targetName -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($gameProc) { break }
  Start-Sleep -Seconds 2
}

$pmCsv = Join-Path $sessionDir 'frametime.csv'
if (-not $gameProc) {
  Log "target process $targetName never appeared; wrapping up"
} else {
  Log "target process up: $($gameProc.ProcessName) pid=$($gameProc.Id) at $(Get-Date -Format 'HH:mm:ss')"
  if ($null -ne $routerJob) {
    Wait-Job -Job $routerJob -Timeout 5 | Out-Null
    if ($routerJob.State -eq 'Completed') {
      $jobOut = Receive-Job -Job $routerJob -ErrorAction SilentlyContinue
      if ($jobOut) { Log ("router start job: " + ($jobOut -join ' ')) }
      Remove-Job -Job $routerJob -Force -ErrorAction SilentlyContinue
      $routerJob = $null
    }
  }

  # --- start PresentMon now that the target exists ---
  $pmArgs = @('--process_name', "$targetName.exe", '--output_file', $pmCsv,
              '--no_console_stats', '--date_time',
              '--session_name', 'SF6Kit', '--stop_existing_session',
              '--terminate_on_proc_exit')
  $pmExe = Join-Path $kit 'PresentMon.exe'
  $pmProc = $null
  if (Test-Path $pmExe) {
    $pmProc = Start-Process $pmExe -ArgumentList $pmArgs -WindowStyle Hidden -PassThru
    Log "presentmon pid=$($pmProc.Id)"
    Set-RecorderPriorityAndAffinity -Proc $pmProc -Label 'PresentMon'
  } else {
    Log 'PresentMon.exe NOT found; frametime recording skipped'
  }

  # --- wait for game exit / stop flag / timeout ---
  if ($Test) {
    # Review R3-002: poll STOP flag every 1s during the 30s dry run instead of a blind sleep.
    for ($sec = 0; $sec -lt 30; $sec++) {
      if (Test-Path $stopFlagPath) { Log "stop flag detected during test mode at ${sec}s"; break }
      Start-Sleep -Seconds 1
    }
  } else {
    $maxEnd = (Get-Date).AddHours(4)
    while ((Get-Date) -lt $maxEnd) {
      if (-not (Get-Process $targetName -ErrorAction SilentlyContinue)) { Log 'game process exited'; break }
      if (Test-Path $stopFlagPath) { Log 'stop flag detected'; break }
      Start-Sleep -Seconds 2
    }
  }
  Log "play phase ended at $(Get-Date -Format 'HH:mm:ss')"
}

# Review R3-001: create POSTPROCESSING flag outside the if (-not $gameProc) branch
# so stop.ps1 never races post-processing even when the target process never appeared.
[IO.File]::WriteAllText((Join-Path $flags "POSTPROCESSING-$stamp.txt"), $sessionDir)

# --- stop PresentMon (if started) ---
if ($gameProc -and (Test-Path (Join-Path $kit 'PresentMon.exe'))) {
  & (Join-Path $kit 'PresentMon.exe') --session_name SF6Kit --terminate_existing_session 2>$null
  Start-Sleep -Seconds 2
  Stop-Process -Name PresentMon -Force -ErrorAction SilentlyContinue
  if (Test-Path $pmCsv) {
    Log "frametime.csv lines: $((Get-Content $pmCsv | Measure-Object -Line).Lines)"
    Update-MetaPresentMonColumns -SessionDir $sessionDir -FrametimeCsv $pmCsv
  } else {
    Log 'frametime.csv NOT created'
  }
}

# --- stop OBS live recording (if enabled) ----------------------------------------
if ($obsEnabled -and -not $Test -and (Test-Path $inputExe)) {
  $obsStopOut = & $inputExe --obs-stop 2>$null
  Log "OBS record stop: $obsStopOut"
  $obsStartResult = Join-Path $sessionDir 'obs-start-result.txt'
  if (Test-Path $obsStartResult) { Log "OBS start result was: $((Get-Content $obsStartResult -Raw).Trim())" }
}

# --- stop input logger --------------------------------------------------------------
if ($inputProc) {
  [IO.File]::WriteAllText($inputStop, 'stop')
  if (-not $inputProc.WaitForExit(5000)) { Stop-Process -Id $inputProc.Id -Force -ErrorAction SilentlyContinue }
  if (Test-Path $inputCsv) { Log "inputs.csv lines: $((Get-Content $inputCsv | Measure-Object -Line).Lines)" }
  else { Log 'inputs.csv NOT created' }
}

# --- stop native system & LAN probe -------------------------------------------------
if ($probeProc) {
  [IO.File]::WriteAllText($probeStop, 'stop')
  if (-not $probeProc.WaitForExit(5000)) { Stop-Process -Id $probeProc.Id -Force -ErrorAction SilentlyContinue }
  Log "system probe stopped exit=$($probeProc.ExitCode)"
}

# --- stop xperf and build reports (-DeepTrace only) ---------------------------------
if ($xperfStarted) {
  # Use xperf -d to stop AND merge FileName/Image rundown events so hardfaults.txt
  # resolves actual file paths instead of "Unknown (0xffff...)".
  $mergedEtl = Join-Path $sessionDir 'kernel-merged.etl'
  & $xperf -d $mergedEtl 2>$null | Out-Null
  $mergeExit = $LASTEXITCODE
  Log "xperf -d merge exit=$mergeExit"
  if ($mergeExit -ne 0 -or -not (Test-Path $mergedEtl)) {
    & $xperf -stop 2>$null | Out-Null
  }
  $reportEtl = if (Test-Path $mergedEtl) { $mergedEtl } else { $etlFile }
  if (Test-Path $reportEtl) { Log "report etl MB: $([math]::Round((Get-Item $reportEtl).Length / 1MB, 1)) ($(Split-Path $reportEtl -Leaf))" }
  & $xperf -i $reportEtl -o (Join-Path $sessionDir 'dpcisr.txt') -a dpcisr 2>$null | Out-Null
  Log "dpcisr report exit=$LASTEXITCODE"
  & $xperf -i $reportEtl -o (Join-Path $sessionDir 'hardfaults.txt') -a hardfault 2>$null | Out-Null
  Log "hardfault report exit=$LASTEXITCODE"

  $dpcFile = Join-Path $sessionDir 'dpcisr.txt'
  $hfFile = Join-Path $sessionDir 'hardfaults.txt'
  $reportsOk = ((Test-Path $dpcFile) -and ((Get-Item $dpcFile).Length -gt 1024)) -and `
               ((Test-Path $hfFile) -and ((Get-Item $hfFile).Length -gt 1024))
  if ($KeepEtl) {
    # Keep only the merged ETL (delete raw unmerged ETL to avoid doubling SSD usage).
    if ((Test-Path $mergedEtl) -and (Test-Path $etlFile)) {
      Remove-Item $etlFile -Force -ErrorAction SilentlyContinue
    }
    Log 'merged ETL KEPT (-KeepEtl requested; delete after analysis to save SSD space)'
  } elseif ($reportsOk) {
    foreach ($ef in @($etlFile, $mergedEtl)) {
      if (Test-Path $ef) { Remove-Item $ef -Force -ErrorAction SilentlyContinue }
    }
    Log 'kernel ETL files deleted after report generation'
  } else {
    Log 'kernel ETL KEPT: report generation looks incomplete'
  }
}

# --- stop and collect OpenWrt probe ------------------------------------------
Stop-AndCollectOpenWrtProbe -Stamp $stamp -SessionDir $sessionDir -StartJob $routerJob

# --- done flag ------------------------------------------------------------------
[IO.File]::WriteAllText((Join-Path $flags "DONE-$stamp.txt"), $sessionDir)
Remove-Item $lockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $flags "POSTPROCESSING-$stamp.txt") -Force -ErrorAction SilentlyContinue
Log 'session done'

# --- Stage 2+3: async publish (analyze-session-v3.py + Drive upload/retry) -----
$publishScript = Join-Path $kit 'publish-session.ps1'
if (-not $NoPublish -and (Test-Path $publishScript)) {
  $pubArgs = @(
    '-NoProfile', '-ExecutionPolicy', 'Bypass',
    '-File', $publishScript,
    '-SessionDir', $sessionDir,
    '-KitDir', $kit
  )
  Start-Process 'powershell.exe' -ArgumentList $pubArgs -WindowStyle Hidden | Out-Null
  Log 'async publish-session.ps1 launched'
}
