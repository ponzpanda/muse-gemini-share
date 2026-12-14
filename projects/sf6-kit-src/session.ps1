# SF6 session kit - main session script (v2, xperf edition).
# Started by the SF6SessionStart scheduled task (interactive, highest).
# Flow: start recorders -> launch SF6 -> wait for game exit (or STOP flag)
#       -> stop recorders -> write DONE flag for Muse.
# Recorders: xperf kernel trace (DPC / ISR / hard pagefaults), sampler.ps1
# (perf counters + nvidia-smi), PresentMon (frame times), SF6InputLogger
# (controller input log inputs.csv; optional OBS live recording when
# kit\obs-live-record.enabled exists).
# -Test: dry run against dwm.exe for 30 seconds, no game launch.
param([switch]$Test)

$ErrorActionPreference = 'Continue'
$kit   = 'C:\Users\jshos\Muse\sf6-session-kit'
$flags = Join-Path $kit 'flags'
$sessionsRoot = 'C:\Users\jshos\Muse\sessions'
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


# --- OpenWrt probe module (added 2026-12-02, Gemini proposal verified by Muse) ---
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

function Write-SessionMeta {
  param(
    [Parameter(Mandatory=$true)][string]$SessionDir,
    [Parameter(Mandatory=$true)][string]$Stamp,
    [Parameter(Mandatory=$true)][string]$Mode
  )
  $tz = [System.TimeZoneInfo]::Local
  $now = Get-Date
  $meta = [ordered]@{
    session_id       = $Stamp
    mode             = $Mode
    start_local_iso  = $now.ToString('o')
    start_utc_iso    = $now.ToUniversalTime().ToString('o')
    timezone_id      = $tz.Id
    utc_offset_hours = $tz.GetUtcOffset($now).TotalHours
    router_target    = $Script:RouterHost
    router_enabled   = (Test-Path $Script:RouterKeyPath)
    # Review R2-006: PresentMon --date_time writes TimeInDateTime/CPUStartDateTime
    # shifted +9h from JST wall clock (verified on session 20261202-211051:
    # first frame 2026-12-3 06:11 vs JST 21:11). Subtract 9h before joining
    # frametime.csv with net.csv / router logs on wall-clock time.
    frametime_time_note = 'TimeInDateTime is JST+9h; subtract 9 hours for JST wall clock'
  }
  $metaPath = Join-Path $SessionDir 'meta.json'
  $meta | ConvertTo-Json -Depth 4 | Set-Content -Path $metaPath -Encoding UTF8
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
  # Review R2-004: keep stderr so failures are diagnosable from session.log
  # (the 20261202-211051 scp exit=1 left no error text at all).
  $errFile = Join-Path $SessionDir 'router-ssh-stderr.txt'
  & ssh.exe @($Script:SshCommonOpts) $Script:RouterHost "/root/sf6_net_probe.sh stop $Stamp" 2>$errFile | Out-Null
  $stopExit = $LASTEXITCODE
  Log "router probe stop exit=$stopExit"
  if ($stopExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    Log ("router probe stop stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
  # scp needs -O (legacy protocol): OpenWrt/dropbear has no SFTP server,
  # and modern OpenSSH scp defaults to SFTP (plain scp fails with exit 255).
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
  # Review F-006: if the lock names a pid that is no longer alive, the
  # previous session died abnormally; treat the lock as stale instead of
  # blocking every future session until it is deleted by hand.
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
# Review R2-007: clear stale STOP flags from earlier sessions so they cannot
# abort this session; only STOP-$stamp.txt is honored below.
Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Log "session start v2 (test=$Test) dir=$sessionDir"

# --- session meta & OpenWrt probe start -------------------------------------
$sessionMode = if ($Test) { 'test' } else { 'live' }
Write-SessionMeta -SessionDir $sessionDir -Stamp $stamp -Mode $sessionMode
Clear-StaleKernelTraces -XperfExe $xperf
$routerJob = Start-OpenWrtProbeAsync -Stamp $stamp
if ($null -ne $routerJob) { Log "router probe job started id=$($routerJob.Id)" } else { Log 'router probe skipped (SSH key not found)' }


# --- start xperf kernel trace ------------------------------------------------
$etlFile = Join-Path $sessionDir 'kernel.etl'
& $xperf -stop 2>$null | Out-Null
& $xperf -on PROC_THREAD+LOADER+DPC+INTERRUPT+HARD_FAULTS -f $etlFile -BufferSize 1024 -MinBuffers 32 -MaxBuffers 128 2>$null | Out-Null
if ($LASTEXITCODE -eq 0) { Log 'xperf trace started' } else { Log "xperf start FAILED exit=$LASTEXITCODE" }

# --- start perf counter + GPU sampler -----------------------------------------
$samplerStop = Join-Path $sessionDir 'sampler-stop.txt'
$samplerCsv = Join-Path $sessionDir 'system.csv'
$samplerArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $kit 'sampler.ps1') + '" -OutFile "' + $samplerCsv + '" -StopFlag "' + $samplerStop + '"'
$samplerProc = Start-Process 'powershell.exe' -ArgumentList $samplerArgs -WindowStyle Hidden -PassThru
Log "sampler pid=$($samplerProc.Id)"

# --- start network latency sampler (shares the sampler stop flag) ---------------
$netCsv = Join-Path $sessionDir 'net.csv'
$netArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $kit 'net-sampler.ps1') + '" -OutFile "' + $netCsv + '" -StopFlag "' + $samplerStop + '"'
$netProc = Start-Process 'powershell.exe' -ArgumentList $netArgs -WindowStyle Hidden -PassThru
Log "net sampler pid=$($netProc.Id)"

# --- start controller input logger (OS-level XInput log; game is untouched) ------
$inputCsv = Join-Path $sessionDir 'inputs.csv'
$inputStop = Join-Path $sessionDir 'inputlog-stop.txt'
$inputProc = $null
$inputExe = Join-Path $kit 'SF6InputLogger.exe'
if (Test-Path $inputExe) {
  $inputArgs = '--out "' + $inputCsv + '" --stopflag "' + $inputStop + '" --maxseconds 21600'
  $inputProc = Start-Process $inputExe -ArgumentList $inputArgs -WindowStyle Hidden -PassThru
  Log "input logger pid=$($inputProc.Id)"
} else {
  Log 'input logger exe NOT found; skipped'
}

# --- optional OBS live recording (enabled by kit\obs-live-record.enabled) --------
# Started async so OBS boot time never delays the game launch or PresentMon.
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
  Log 'test mode: target dwm.exe, fixed 30 s'
} else {
  $targetName = 'StreetFighter6'
  Start-Process 'steam://rungameid/1364780'
  Log 'SF6 launch requested via steam'
}
$gameProc = $null
$waitDeadline = (Get-Date).AddSeconds(180)
while ((Get-Date) -lt $waitDeadline) {
  $gameProc = Get-Process $targetName -ErrorAction SilentlyContinue | Select-Object -First 1
  if ($gameProc) { break }
  Start-Sleep -Seconds 2
}
if (-not $gameProc) {
  Log "target process $targetName never appeared; wrapping up"
} else {
  Log "target process up: $($gameProc.ProcessName) pid=$($gameProc.Id) at $(Get-Date -Format 'HH:mm:ss')"
  # Review F-004: drain the router probe start job NOW (it normally finishes
  # within seconds) so its output is logged in chronological order instead of
  # being flushed at stop time. If it is still running, stop-time collection
  # receives it as before.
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
  $pmCsv = Join-Path $sessionDir 'frametime.csv'
  $pmArgs = @('--process_name', "$targetName.exe", '--output_file', $pmCsv,
              '--no_console_stats', '--date_time',
              '--session_name', 'SF6Kit', '--stop_existing_session',
              '--terminate_on_proc_exit')
  $pmExe = Join-Path $kit 'PresentMon.exe'
  $pmProc = $null
  if (Test-Path $pmExe) {
    $pmProc = Start-Process $pmExe -ArgumentList $pmArgs -WindowStyle Hidden -PassThru
    Log "presentmon pid=$($pmProc.Id)"
  } else {
    # Review F-003: fail loudly in the log instead of silently producing no
    # frametime.csv; the rest of the session (net/system/input) still counts.
    Log 'PresentMon.exe NOT found; frametime recording skipped'
  }
  # --- wait for game exit / stop flag / timeout ---
  if ($Test) {
    Start-Sleep -Seconds 30
  } else {
    $maxEnd = (Get-Date).AddHours(4)
    while ((Get-Date) -lt $maxEnd) {
      if (-not (Get-Process $targetName -ErrorAction SilentlyContinue)) { Log 'game process exited'; break }
      if (Test-Path (Join-Path $flags "STOP-$stamp.txt")) { Log 'stop flag detected'; break }
      Start-Sleep -Seconds 2
    }
  }
  Log "play phase ended at $(Get-Date -Format 'HH:mm:ss')"
  # Review R2-001: tell stop.ps1 that normal post-processing (which takes
  # 7-50s) has begun, so its force path does not race us.
  [IO.File]::WriteAllText((Join-Path $flags "POSTPROCESSING-$stamp.txt"), $sessionDir)
  # --- stop PresentMon ---
  if (Test-Path (Join-Path $kit 'PresentMon.exe')) { & (Join-Path $kit 'PresentMon.exe') --session_name SF6Kit --terminate_existing_session 2>$null }
  Start-Sleep -Seconds 2
  Stop-Process -Name PresentMon -Force -ErrorAction SilentlyContinue
  if (Test-Path $pmCsv) { Log "frametime.csv lines: $((Get-Content $pmCsv | Measure-Object -Line).Lines)" }
  else { Log 'frametime.csv NOT created' }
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

# --- stop sampler ---------------------------------------------------------------
[IO.File]::WriteAllText($samplerStop, 'stop')
Start-Sleep -Seconds 3
Stop-Process -Id $samplerProc.Id -Force -ErrorAction SilentlyContinue
Stop-Process -Id $netProc.Id -Force -ErrorAction SilentlyContinue
Log 'sampler stopped'

# --- stop xperf and build reports ----------------------------------------------
& $xperf -stop 2>$null | Out-Null
if (Test-Path $etlFile) { Log "kernel.etl MB: $([math]::Round((Get-Item $etlFile).Length / 1MB, 1))" }
& $xperf -i $etlFile -o (Join-Path $sessionDir 'dpcisr.txt') -a dpcisr 2>$null | Out-Null
Log "dpcisr report exit=$LASTEXITCODE"
& $xperf -i $etlFile -o (Join-Path $sessionDir 'hardfaults.txt') -a hardfault 2>$null | Out-Null
Log "hardfault report exit=$LASTEXITCODE"

# --- delete the raw trace once both text reports look complete ------------------
# kernel.etl is 100-400 MB per session and only the text reports are collected.
$dpcFile = Join-Path $sessionDir 'dpcisr.txt'
$hfFile = Join-Path $sessionDir 'hardfaults.txt'
# The 1024-byte threshold is a heuristic: an xperf text report that failed
# or is empty is only a few hundred bytes, while real reports are tens of KB+.
$reportsOk = ((Test-Path $dpcFile) -and ((Get-Item $dpcFile).Length -gt 1024)) -and `
             ((Test-Path $hfFile) -and ((Get-Item $hfFile).Length -gt 1024))
if ((Test-Path $etlFile) -and $reportsOk) {
  Remove-Item $etlFile -Force -ErrorAction SilentlyContinue
  if (Test-Path $etlFile) { Log 'kernel.etl delete FAILED' } else { Log 'kernel.etl deleted after report generation' }
} elseif (Test-Path $etlFile) {
  Log 'kernel.etl KEPT: report generation looks incomplete'
}

# --- stop and collect OpenWrt probe ------------------------------------------
Stop-AndCollectOpenWrtProbe -Stamp $stamp -SessionDir $sessionDir -StartJob $routerJob

# --- done flag ------------------------------------------------------------------
[IO.File]::WriteAllText((Join-Path $flags "DONE-$stamp.txt"), $sessionDir)
Remove-Item $lockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item (Join-Path $flags "POSTPROCESSING-$stamp.txt") -Force -ErrorAction SilentlyContinue
Log 'session done'
