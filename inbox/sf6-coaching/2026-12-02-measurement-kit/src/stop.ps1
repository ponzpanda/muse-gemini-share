# SF6 session kit - emergency stop.
# Writes a STOP flag that the running session.ps1 polls for.
$kit = 'C:\Users\jshos\Muse\sf6-session-kit'
$flags = Join-Path $kit 'flags'
if (-not (Test-Path $flags)) { New-Item -ItemType Directory -Path $flags -Force | Out-Null }
$stamp = Get-Date -Format 'yyyyMMdd-HHmmss'
[IO.File]::WriteAllText((Join-Path $flags "STOP-$stamp.txt"), "stop requested at $stamp")
Write-Host 'SF6 session stop requested. The session will wrap up within a few seconds.'
Start-Sleep -Seconds 2
