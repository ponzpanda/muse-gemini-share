# stop.ps1
# SF6 Session Kit Emergency Stop & Cleanup Script
# Placed at: C:\Users\jshos\Muse\sf6-session-kit\stop.ps1
# Updated 2026-12-02: OpenWrt probe fallback collection (Gemini proposal, Muse verified).
# Updated 2026-12-14: review R2-001/R2-002/R2-004 fixes (see below).
# Normal stop is the STOP flag; the force path only runs when session.ps1
# is dead or unresponsive, never while it is post-processing normally.

$ErrorActionPreference = "SilentlyContinue"

$KitDir = "C:\Users\jshos\Muse\sf6-session-kit"
$FlagsDir = Join-Path $KitDir "flags"
$SessionsRoot = "C:\Users\jshos\Muse\sessions"
$KeyPath = Join-Path $KitDir "keys\openwrt_sf6_ed25519"
$RouterHost = "root@192.168.1.1"
$XperfPath = "C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe"
$LockFile = Join-Path $FlagsDir "SESSION-RUNNING.txt"

if (-not (Test-Path $FlagsDir)) {
  New-Item -ItemType Directory -Path $FlagsDir -Force | Out-Null
}

# Detect active session stamp from STARTED-*.txt without matching DONE-*.txt
$startedFiles = Get-ChildItem -Path $FlagsDir -Filter "STARTED-*.txt" | Sort-Object LastWriteTime -Descending
$activeStamp = $null
foreach ($f in $startedFiles) {
  $stamp = $f.BaseName -replace 'STARTED-', ''
  $doneFile = Join-Path $FlagsDir "DONE-$stamp.txt"
  if (-not (Test-Path $doneFile)) {
    $activeStamp = $stamp
    break
  }
}
if (-not $activeStamp) {
  $activeStamp = (Get-Date).ToString("yyyyMMdd-HHmmss")
}
$SessionDir = Join-Path $SessionsRoot $activeStamp

# Review R2-004: record what this script does, in the session log when the
# session dir exists (previously the force path left no trace at all).
function StopLog($m) {
  $line = '{0} stop.ps1: {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
  if (Test-Path $SessionDir) {
    Add-Content -Path (Join-Path $SessionDir 'session.log') -Value $line -Encoding utf8
  } else {
    Add-Content -Path (Join-Path $FlagsDir 'stop.log') -Value $line -Encoding utf8
  }
}

# Session pid from the lock file (used to tell "post-processing" from "dead")
$sessionPid = $null
if (Test-Path $LockFile) {
  $lockText = (Get-Content $LockFile -Raw).Trim()
  if ($lockText -match 'pid=(\d+)') { $sessionPid = [int]$Matches[1] }
}

# 1. Write STOP flag for graceful shutdown by running session.ps1
$stopFlag = Join-Path $FlagsDir "STOP-$activeStamp.txt"
Set-Content -Path $stopFlag -Value ("STOP requested at " + (Get-Date -Format "o")) -Encoding UTF8
Write-Host 'SF6 session stop requested.'
StopLog "STOP flag written for $activeStamp"

# 2. Wait for session.ps1 to finish. Review R2-001: normal post-processing
#    takes 7-50s (xperf reports + probe collection), so a fixed 6s wait raced
#    it and double-collected (the 20261202-211051 scp exit=1). Wait up to
#    180s while session.ps1 is alive and either post-processing or recently
#    responsive; force only when it is dead or ignores STOP for 20s.
$doneFlag = Join-Path $FlagsDir "DONE-$activeStamp.txt"
$postFlag = Join-Path $FlagsDir "POSTPROCESSING-$activeStamp.txt"
$waited = 0
while ($waited -lt 180) {
  if (Test-Path $doneFlag) {
    StopLog "session finished normally after ${waited}s"
    exit 0
  }
  $alive = $false
  if ($sessionPid) { $alive = [bool](Get-Process -Id $sessionPid -ErrorAction SilentlyContinue) }
  if (-not $alive -and $waited -ge 2) { break }
  if ($waited -ge 20 -and -not (Test-Path $postFlag)) { break }
  Start-Sleep -Milliseconds 500
  $waited += 0.5
}
if (Test-Path $doneFlag) {
  StopLog "session finished normally after ${waited}s"
  exit 0
}
StopLog "force path after ${waited}s (session pid alive=$alive, postprocessing=$(Test-Path $postFlag))"

# 3. Fallback force cleanup if session.ps1 is hung or terminated abnormally.
# Review R2-002: write the stop flags FIRST and give the recorders a grace
# period, so SF6InputLogger can write inputs.meta.txt (the absolute-time
# anchor for inputs.csv) before anything is force-killed. The samplers and
# the input logger all stop on flag files in the session dir (review F-001).
if (Test-Path $SessionDir) {
  [IO.File]::WriteAllText((Join-Path $SessionDir 'sampler-stop.txt'), 'stop')
  [IO.File]::WriteAllText((Join-Path $SessionDir 'inputlog-stop.txt'), 'stop')
  Start-Sleep -Seconds 4
}

if (Test-Path $XperfPath) {
  & $XperfPath -stop 2>$null | Out-Null
  & $XperfPath -stop SF6KernelSession 2>$null | Out-Null
  & $XperfPath -stop "NT Kernel Logger" 2>$null | Out-Null
} else {
  & xperf.exe -stop 2>$null | Out-Null
  & xperf.exe -stop SF6KernelSession 2>$null | Out-Null
  & xperf.exe -stop "NT Kernel Logger" 2>$null | Out-Null
}

Get-Process -Name "PresentMon", "SF6InputLogger" -ErrorAction SilentlyContinue | Stop-Process -Force

# Fallback stop and collect OpenWrt probe logs if ssh key exists.
# Review R2-004: log exit codes and stderr instead of discarding them.
if ((Test-Path $KeyPath) -and (Test-Path $SessionDir)) {
  $SshOpts = @("-i", $KeyPath, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=4")
  $errFile = Join-Path $SessionDir 'router-ssh-stderr.txt'
  & ssh.exe @SshOpts $RouterHost "/root/sf6_net_probe.sh stop $activeStamp" 2>$errFile | Out-Null
  $probeStopExit = $LASTEXITCODE
  StopLog "router probe stop exit=$probeStopExit"
  if ($probeStopExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    StopLog ("router probe stop stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
  # scp needs -O (legacy protocol): OpenWrt/dropbear has no SFTP server.
  & scp.exe '-O' @SshOpts "${RouterHost}:/tmp/sf6_probe_${activeStamp}/*" "$SessionDir" 2>$errFile | Out-Null
  $scpExit = $LASTEXITCODE
  StopLog "router probe scp exit=$scpExit"
  if ($scpExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    StopLog ("router probe scp stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
  if ($scpExit -eq 0) {
    & ssh.exe @SshOpts $RouterHost "rm -rf /tmp/sf6_probe_${activeStamp}" 2>$null | Out-Null
    Remove-Item $errFile -Force -ErrorAction SilentlyContinue
  } else {
    StopLog "router probe remote files KEPT at /tmp/sf6_probe_${activeStamp} (scp failed)"
  }
}

# Clean up lock and STOP flags so subsequent sessions are not blocked or aborted immediately
Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $FlagsDir -Filter "STOP-*.txt" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item $postFlag -Force -ErrorAction SilentlyContinue

# Write fallback DONE flag so Muse hook can collect the session
Set-Content -Path $doneFlag -Value ("FORCE_DONE at " + (Get-Date -Format "o")) -Encoding UTF8
StopLog "force cleanup done"
Write-Host 'Force cleanup done (session did not finish normally).'
