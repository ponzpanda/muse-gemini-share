# stop.ps1
# SF6 Session Kit Emergency Stop & Cleanup Script
# Placed at: C:\Users\jshos\Muse\sf6-session-kit\stop.ps1
# Updated 2026-12-02: OpenWrt probe fallback collection (Gemini proposal, Muse verified).
# Normal stop is still the STOP flag; the force path below only runs if the
# running session does not produce a DONE flag within 6 seconds.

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

# 1. Write STOP flag for graceful shutdown by running session.ps1
$stopFlag = Join-Path $FlagsDir "STOP-$activeStamp.txt"
Set-Content -Path $stopFlag -Value ("STOP requested at " + (Get-Date -Format "o")) -Encoding UTF8
Write-Host 'SF6 session stop requested.'

# 2. Wait up to 6 seconds for session.ps1 to detect STOP and generate DONE flag
$doneFlag = Join-Path $FlagsDir "DONE-$activeStamp.txt"
$waited = 0
while ($waited -lt 6) {
  if (Test-Path $doneFlag) {
    exit 0
  }
  Start-Sleep -Milliseconds 500
  $waited += 0.5
}

# 3. Fallback force cleanup if session.ps1 is hung or terminated abnormally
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

# Review F-001: the samplers (sampler.ps1 / net-sampler.ps1) and the input
# logger stop on flag files in the session dir, which only session.ps1 used
# to write. In this force path session.ps1 is gone, so write the flags here
# or the samplers keep recording until their 5-hour cap.
$SessionDir = Join-Path $SessionsRoot $activeStamp
if (Test-Path $SessionDir) {
  [IO.File]::WriteAllText((Join-Path $SessionDir 'sampler-stop.txt'), 'stop')
  [IO.File]::WriteAllText((Join-Path $SessionDir 'inputlog-stop.txt'), 'stop')
  Start-Sleep -Seconds 3
}

# Fallback stop and collect OpenWrt probe logs if ssh key exists
$SessionDir = Join-Path $SessionsRoot $activeStamp
if ((Test-Path $KeyPath) -and (Test-Path $SessionDir)) {
  $SshOpts = @("-i", $KeyPath, "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=accept-new", "-o", "ConnectTimeout=4")
  & ssh.exe @SshOpts $RouterHost "/root/sf6_net_probe.sh stop $activeStamp" 2>$null | Out-Null
  # scp needs -O (legacy protocol): OpenWrt/dropbear has no SFTP server.
  & scp.exe '-O' @SshOpts "${RouterHost}:/tmp/sf6_probe_${activeStamp}/*" "$SessionDir" 2>$null | Out-Null
  if ($LASTEXITCODE -eq 0) {
    & ssh.exe @SshOpts $RouterHost "rm -rf /tmp/sf6_probe_${activeStamp}" 2>$null | Out-Null
  }
}

# Clean up lock and STOP flags so subsequent sessions are not blocked or aborted immediately
Remove-Item -Path $LockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem -Path $FlagsDir -Filter "STOP-*.txt" -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue

# Write fallback DONE flag so Muse hook can collect the session
Set-Content -Path $doneFlag -Value ("FORCE_DONE at " + (Get-Date -Format "o")) -Encoding UTF8
Write-Host 'Force cleanup done (session did not finish within 6 seconds).'
