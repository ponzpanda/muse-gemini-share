# stop.ps1 (v3.1)
# SF6 Session Kit Emergency Stop & Cleanup Script
# Normal stop uses the STOP flag; the force path only runs when session.ps1
# is dead or unresponsive, never while it is post-processing normally.
param(
  [string]$KitDir = $PSScriptRoot,
  [string]$SessionsRoot = ''
)

$ErrorActionPreference = 'SilentlyContinue'

$FlagsDir = Join-Path $KitDir 'flags'
if ([string]::IsNullOrWhiteSpace($SessionsRoot)) {
  $SessionsRoot = Join-Path (Split-Path $KitDir -Parent) 'sessions'
}
$KeyPath = Join-Path $KitDir 'keys\openwrt_sf6_ed25519'
$RouterHost = 'root@192.168.1.1'
$XperfPath = 'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe'
$LockFile = Join-Path $FlagsDir 'SESSION-RUNNING.txt'

if (-not (Test-Path $FlagsDir)) {
  New-Item -ItemType Directory -Path $FlagsDir -Force | Out-Null
}

# Detect active session stamp from STARTED-*.txt without matching DONE-*.txt
$startedFiles = Get-ChildItem -Path $FlagsDir -Filter 'STARTED-*.txt' | Sort-Object LastWriteTime -Descending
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
  $activeStamp = (Get-Date).ToString('yyyyMMdd-HHmmss')
}
$SessionDir = Join-Path $SessionsRoot $activeStamp

function StopLog($m) {
  $line = '{0} stop.ps1: {1}' -f (Get-Date -Format 'HH:mm:ss'), $m
  if (Test-Path $SessionDir) {
    Add-Content -Path (Join-Path $SessionDir 'session.log') -Value $line -Encoding utf8
  } else {
    Add-Content -Path (Join-Path $FlagsDir 'stop.log') -Value $line -Encoding utf8
  }
}

$sessionPid = $null
if (Test-Path $LockFile) {
  $lockText = (Get-Content $LockFile -Raw).Trim()
  if ($lockText -match 'pid=(\d+)') { $sessionPid = [int]$Matches[1] }
}

# 1. Write STOP flag for graceful shutdown by running session.ps1
$stopFlag = Join-Path $FlagsDir "STOP-$activeStamp.txt"
Set-Content -Path $stopFlag -Value ("STOP requested at " + (Get-Date -Format 'o')) -Encoding UTF8
Write-Host 'SF6 session stop requested.'
StopLog "STOP flag written for $activeStamp"

# 2. Wait for session.ps1 to finish normally (respect POSTPROCESSING flag)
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
if (Test-Path $SessionDir) {
  [IO.File]::WriteAllText((Join-Path $SessionDir 'probe-stop.txt'), 'stop')
  [IO.File]::WriteAllText((Join-Path $SessionDir 'sampler-stop.txt'), 'stop')
  [IO.File]::WriteAllText((Join-Path $SessionDir 'inputlog-stop.txt'), 'stop')
  Start-Sleep -Seconds 4
}

if (Test-Path $XperfPath) {
  & $XperfPath -stop 2>$null | Out-Null
  & $XperfPath -stop SF6KernelSession 2>$null | Out-Null
  & $XperfPath -stop 'NT Kernel Logger' 2>$null | Out-Null
} else {
  & xperf.exe -stop 2>$null | Out-Null
  & xperf.exe -stop SF6KernelSession 2>$null | Out-Null
  & xperf.exe -stop 'NT Kernel Logger' 2>$null | Out-Null
}

Get-Process -Name 'PresentMon', 'SF6InputLogger', 'SF6SystemProbe' -ErrorAction SilentlyContinue | Stop-Process -Force

if ((Test-Path $KeyPath) -and (Test-Path $SessionDir)) {
  $SshOpts = @('-i', $KeyPath, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', 'ConnectTimeout=4')
  $errFile = Join-Path $SessionDir 'router-ssh-stderr.txt'
  & ssh.exe @SshOpts $RouterHost "/root/sf6_net_probe.sh stop $activeStamp" 2>$errFile | Out-Null
  $probeStopExit = $LASTEXITCODE
  StopLog "router probe stop exit=$probeStopExit"
  if ($probeStopExit -ne 0 -and (Test-Path $errFile) -and ((Get-Item $errFile).Length -gt 0)) {
    StopLog ("router probe stop stderr: " + ((Get-Content $errFile -Raw).Trim() -replace '\s+', ' '))
  }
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

Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $FlagsDir -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Remove-Item $postFlag -Force -ErrorAction SilentlyContinue

Set-Content -Path $doneFlag -Value ("FORCE_DONE at " + (Get-Date -Format 'o')) -Encoding UTF8
StopLog 'force cleanup done'
Write-Host 'Force cleanup done (session did not finish normally).'
