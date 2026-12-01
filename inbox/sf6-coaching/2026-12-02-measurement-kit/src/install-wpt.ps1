# SF6 session kit - Windows Performance Toolkit (WPT) installer.
# Run by the user (double-click install-wpt.cmd). Installs ONLY the
# Windows Performance Toolkit feature of the Windows ADK (xperf / wpr /
# wpaexporter), which replaces LatencyMon in the session kit.
$ErrorActionPreference = 'Stop'

# --- self-elevate -------------------------------------------------------------
$admin = ([Security.Principal.WindowsPrincipal][Security.Principal.WindowsIdentity]::GetCurrent()).IsInRole([Security.Principal.WindowsBuiltInRole]::Administrator)
if (-not $admin) {
  Start-Process powershell -Verb RunAs -ArgumentList ('-NoProfile -ExecutionPolicy Bypass -File "' + $PSCommandPath + '"')
  exit
}

$kit = 'C:\Users\jshos\Muse\sf6-session-kit'
$setup = Join-Path $kit 'adksetup.exe'
$wptDir = 'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit'

if (Test-Path (Join-Path $wptDir 'xperf.exe')) {
  Write-Host 'Windows Performance Toolkit is already installed.'
  pause
  exit 0
}

Write-Host '[1/3] downloading the ADK installer from Microsoft ...'
curl.exe -sL -o $setup 'https://go.microsoft.com/fwlink/?linkid=2289980'
if (-not (Test-Path $setup)) {
  Write-Host 'ERROR: download failed.'
  pause
  exit 1
}

$sig = Get-AuthenticodeSignature $setup
if ($sig.Status -ne 'Valid' -or $sig.SignerCertificate.Subject -notmatch 'Microsoft') {
  Write-Host ('ERROR: installer signature is not valid Microsoft (' + $sig.Status + '). Aborting.')
  pause
  exit 1
}
Write-Host '[1/3] download OK, signature verified'

Write-Host '[2/3] installing Windows Performance Toolkit only. This can take several minutes ...'
$args = '/quiet /norestart /installpath "C:\Program Files (x86)\Windows Kits\10" /features OptionId.WindowsPerformanceToolkit'
$proc = Start-Process $setup -ArgumentList $args -Wait -PassThru
Write-Host ('[2/3] installer exit code: ' + $proc.ExitCode)

$ok = $true
foreach ($exe in 'xperf.exe', 'wpr.exe', 'wpaexporter.exe') {
  if (-not (Test-Path (Join-Path $wptDir $exe))) { $ok = $false; Write-Host ('missing: ' + $exe) }
}
if (-not $ok) {
  Write-Host 'ERROR: WPT tools not found after install. Tell Muse what this window shows.'
  pause
  exit 1
}
Remove-Item $setup -Force -ErrorAction SilentlyContinue
Write-Host '[3/3] Windows Performance Toolkit installed successfully.'
Write-Host 'You can close this window and tell Muse it is done.'
pause
