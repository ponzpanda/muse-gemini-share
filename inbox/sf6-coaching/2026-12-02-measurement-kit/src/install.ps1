# SF6 session kit - one-time installer. Run by the user (double-click install.cmd).
# Creates folders, verifies/downloads PresentMon, registers the session tasks,
# and puts Start/Stop shortcuts on the Desktop.
$ErrorActionPreference = 'Stop'

# --- self-elevate -------------------------------------------------------------
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  Start-Process powershell -Verb RunAs -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '"')
  exit
}

$kit = 'C:\Users\jshos\Muse\sf6-session-kit'
$sessionsRoot = 'C:\Users\jshos\Muse\sessions'
foreach ($d in @($kit, (Join-Path $kit 'flags'), $sessionsRoot)) {
  if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}
Write-Host '[1/4] folders ready'

# --- PresentMon (pinned v2.6.0, hash-verified) ----------------------------------
$pmPath = Join-Path $kit 'PresentMon.exe'
$pmHash = 'B2A706BC6AD475749E3B7E3409263AA1E6906D45BDCF993F6DBC0F660188F1AF'
$pmOk = $false
if (Test-Path $pmPath) {
  $pmOk = ((Get-FileHash $pmPath -Algorithm SHA256).Hash -eq $pmHash)
}
if (-not $pmOk) {
  Write-Host '[2/4] downloading PresentMon v2.6.0 ...'
  curl.exe -sL -o $pmPath 'https://github.com/GameTechDev/PresentMon/releases/download/v2.6.0/PresentMon-2.6.0-x64.exe'
  if ((Get-FileHash $pmPath -Algorithm SHA256).Hash -ne $pmHash) {
    Write-Host 'ERROR: PresentMon hash mismatch. Aborting.'
    pause
    exit 1
  }
}
Write-Host '[2/4] PresentMon OK'

# --- scheduled tasks --------------------------------------------------------------
$principal = New-ScheduledTaskPrincipal -UserId $env:USERNAME -LogonType Interactive -RunLevel Highest
$settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries -ExecutionTimeLimit (New-TimeSpan -Hours 5)
$actionMain = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $kit 'session.ps1') + '"')
Register-ScheduledTask -TaskName 'SF6SessionStart' -Action $actionMain -Principal $principal -Settings $settings -Force | Out-Null
$actionTest = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument ('-NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "' + (Join-Path $kit 'session.ps1') + '" -Test')
Register-ScheduledTask -TaskName 'SF6SessionTest' -Action $actionTest -Principal $principal -Settings $settings -Force | Out-Null
Write-Host '[3/4] tasks registered (SF6SessionStart, SF6SessionTest)'

# --- desktop shortcuts --------------------------------------------------------------
$desktop = [Environment]::GetFolderPath('Desktop')
$wsh = New-Object -ComObject WScript.Shell
$nameStart = 'SF6' + [char]0x8A08 + [char]0x6E2C + [char]0x30B9 + [char]0x30BF + [char]0x30FC + [char]0x30C8
$nameStop  = 'SF6' + [char]0x8A08 + [char]0x6E2C + [char]0x30B9 + [char]0x30C8 + [char]0x30C3 + [char]0x30D7
$lnk = $wsh.CreateShortcut((Join-Path $desktop ($nameStart + '.lnk')))
$lnk.TargetPath = 'schtasks.exe'
$lnk.Arguments = '/run /tn SF6SessionStart'
$lnk.Description = 'Start an SF6 measurement session'
$lnk.Save()
$lnk2 = $wsh.CreateShortcut((Join-Path $desktop ($nameStop + '.lnk')))
$lnk2.TargetPath = 'powershell.exe'
$lnk2.Arguments = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $kit 'stop.ps1') + '"'
$lnk2.Description = 'Stop the running SF6 measurement session'
$lnk2.Save()
Write-Host '[4/4] desktop shortcuts created'

Write-Host ''
Write-Host 'SF6 session kit installed.'
Write-Host 'Start: double-click the SF6 session start shortcut on the Desktop.'
Write-Host 'Stop : just quit SF6 (or use the stop shortcut).'
pause
