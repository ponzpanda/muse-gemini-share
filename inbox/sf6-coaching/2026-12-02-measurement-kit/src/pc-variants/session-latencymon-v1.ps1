# SF6 session kit - main session script.
# Started by the SF6SessionStart scheduled task (interactive, highest).
# Flow: start recorders -> launch SF6 -> wait for game exit (or STOP flag)
#       -> stop recorders -> write DONE flag for Muse.
# -Test: dry run against dwm.exe for 30 seconds, no game launch.
param([switch]$Test)

$ErrorActionPreference = 'Continue'
$kit   = 'C:\Users\jshos\Muse\sf6-session-kit'
$flags = Join-Path $kit 'flags'
$sessionsRoot = 'C:\Users\jshos\Muse\sessions'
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

# --- single-run lock -------------------------------------------------------
$lockFile = Join-Path $flags 'SESSION-RUNNING.txt'
if (Test-Path $lockFile) {
  $old = (Get-Content $lockFile -Raw).Trim()
  Log "abort: another session seems to be running ($old)"
  return
}
[IO.File]::WriteAllText($lockFile, "session=$sessionDir pid=$PID started=$stamp")

# --- flags for Muse --------------------------------------------------------
[IO.File]::WriteAllText((Join-Path $flags "STARTED-$stamp.txt"), $sessionDir)
Log "session start (test=$Test) dir=$sessionDir"

# --- UI automation helpers (for LatencyMon) --------------------------------
Add-Type -AssemblyName UIAutomationClient
Add-Type -AssemblyName UIAutomationTypes
Add-Type -AssemblyName System.Drawing
Add-Type @"
using System;
using System.Runtime.InteropServices;
public class Win32 {
  [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
  [DllImport("user32.dll")] public static extern bool SetCursorPos(int x, int y);
  [DllImport("user32.dll")] public static extern void mouse_event(uint flags, uint dx, uint dy, uint data, IntPtr extra);
  [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr h);
}
"@
function ClickAt($x, $y) {
  [Win32]::SetCursorPos($x, $y) | Out-Null
  Start-Sleep -Milliseconds 200
  [Win32]::mouse_event(0x0002, 0, 0, 0, [IntPtr]::Zero)
  Start-Sleep -Milliseconds 90
  [Win32]::mouse_event(0x0004, 0, 0, 0, [IntPtr]::Zero)
  Start-Sleep -Milliseconds 300
}
function LatMonRoot($proc) {
  $proc.Refresh()
  if ($proc.MainWindowHandle -eq 0) { return $null }
  return [System.Windows.Automation.AutomationElement]::FromHandle($proc.MainWindowHandle)
}
function LatMonStatus($root) {
  $cond = New-Object System.Windows.Automation.PropertyCondition([System.Windows.Automation.AutomationElement]::ClassNameProperty, 'TStatusBar')
  $sb = $root.FindFirst([System.Windows.Automation.TreeScope]::Descendants, $cond)
  if ($sb) { return $sb.Current.Name } else { return '' }
}

# --- start LatencyMon -------------------------------------------------------
$latProc = Get-Process LatMon -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $latProc) {
  $latProc = Start-Process 'C:\Program Files\LatencyMon\LatMon.exe' -PassThru
  Log "latencymon launched pid=$($latProc.Id)"
} else {
  Log "latencymon already running pid=$($latProc.Id)"
}
Start-Sleep -Seconds 4
$latRoot = LatMonRoot $latProc
if ($latRoot) {
  [Win32]::SetWindowPos($latProc.MainWindowHandle, [IntPtr]::Zero, 60, 60, 1050, 720, 0x0040) | Out-Null
  [Win32]::SetForegroundWindow($latProc.MainWindowHandle) | Out-Null
  Start-Sleep -Milliseconds 700
  $wr = $latRoot.Current.BoundingRectangle
  ClickAt ([int]($wr.Left + 28)) ([int]($wr.Top + 63))
  Start-Sleep -Seconds 2
  $st = LatMonStatus $latRoot
  Log "latencymon status after start click: $st"
} else {
  Log 'latencymon window not found'
}

# --- start perf counter + GPU sampler -----------------------------------------
$samplerStop = Join-Path $sessionDir 'sampler-stop.txt'
$samplerCsv = Join-Path $sessionDir 'system.csv'
$samplerArgs = '-NoProfile -ExecutionPolicy Bypass -File "' + (Join-Path $kit 'sampler.ps1') + '" -OutFile "' + $samplerCsv + '" -StopFlag "' + $samplerStop + '"'
$samplerProc = Start-Process 'powershell.exe' -ArgumentList $samplerArgs -WindowStyle Hidden -PassThru
Log "sampler pid=$($samplerProc.Id)"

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
  # --- start PresentMon now that the target exists ---
  $pmCsv = Join-Path $sessionDir 'frametime.csv'
  $pmArgs = @('--process_name', "$targetName.exe", '--output_file', $pmCsv,
              '--no_console_stats', '--date_time',
              '--session_name', 'SF6Kit', '--stop_existing_session',
              '--terminate_on_proc_exit')
  $pmProc = Start-Process (Join-Path $kit 'PresentMon.exe') -ArgumentList $pmArgs -WindowStyle Hidden -PassThru
  Log "presentmon pid=$($pmProc.Id)"
  # --- wait for game exit / stop flag / timeout ---
  if ($Test) {
    Start-Sleep -Seconds 30
  } else {
    $maxEnd = (Get-Date).AddHours(4)
    while ((Get-Date) -lt $maxEnd) {
      if (-not (Get-Process $targetName -ErrorAction SilentlyContinue)) { Log 'game process exited'; break }
      if (Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue) { Log 'stop flag detected'; break }
      Start-Sleep -Seconds 2
    }
  }
  Log "play phase ended at $(Get-Date -Format 'HH:mm:ss')"
  # --- stop PresentMon ---
  & (Join-Path $kit 'PresentMon.exe') --session_name SF6Kit --terminate_existing_session 2>$null
  Start-Sleep -Seconds 2
  Stop-Process -Name PresentMon -Force -ErrorAction SilentlyContinue
  if (Test-Path $pmCsv) { Log "frametime.csv lines: $((Get-Content $pmCsv | Measure-Object -Line).Lines)" }
  else { Log 'frametime.csv NOT created' }
}

# --- stop sampler ---------------------------------------------------------------
[IO.File]::WriteAllText($samplerStop, 'stop')
Start-Sleep -Seconds 3
Stop-Process -Id $samplerProc.Id -Force -ErrorAction SilentlyContinue
Log 'sampler stopped'

# --- stop LatencyMon and harvest results ---------------------------------------
$latRoot = LatMonRoot $latProc
if ($latRoot) {
  [Win32]::SetForegroundWindow($latProc.MainWindowHandle) | Out-Null
  Start-Sleep -Milliseconds 500
  $wr = $latRoot.Current.BoundingRectangle
  $stopped = $false
  for ($try = 1; $try -le 3; $try++) {
    ClickAt ([int]($wr.Left + 55)) ([int]($wr.Top + 63))
    Start-Sleep -Seconds 2
    $stNow = LatMonStatus $latRoot
    Log "latencymon status after stop click ${try}: $stNow"
    if ($stNow -like 'Status: Ready*') { $stopped = $true; break }
    [Win32]::SetForegroundWindow($latProc.MainWindowHandle) | Out-Null
    Start-Sleep -Milliseconds 500
  }
  if (-not $stopped) { Log 'latencymon stop click did not confirm; harvesting live values anyway' }
  $lines = @()
  $all = $latRoot.FindAll([System.Windows.Automation.TreeScope]::Descendants, [System.Windows.Automation.Condition]::TrueCondition)
  foreach ($el in $all) {
    $n = $el.Current.Name
    if ($n) { $lines += ('[{0}] {1}' -f $el.Current.ClassName, $n) }
  }
  [IO.File]::WriteAllLines((Join-Path $sessionDir 'latencymon.txt'), $lines, (New-Object System.Text.UTF8Encoding($false)))
  # screenshots: Main tab, then Processes tab
  ClickAt ([int]($wr.Left + 28)) ([int]($wr.Top + 100))
  Start-Sleep -Milliseconds 800
  $bmp = New-Object System.Drawing.Bitmap([int]$wr.Width, [int]$wr.Height)
  $g = [System.Drawing.Graphics]::FromImage($bmp)
  $g.CopyFromScreen([int]$wr.Left, [int]$wr.Top, 0, 0, $bmp.Size)
  $bmp.Save((Join-Path $sessionDir 'latmon-main.png'))
  ClickAt ([int]($wr.Left + 172)) ([int]($wr.Top + 100))
  Start-Sleep -Milliseconds 800
  $g.CopyFromScreen([int]$wr.Left, [int]$wr.Top, 0, 0, $bmp.Size)
  $bmp.Save((Join-Path $sessionDir 'latmon-processes.png'))
  $g.Dispose(); $bmp.Dispose()
  Log 'latencymon report and screenshots saved'
  Stop-Process -Id $latProc.Id -Force -ErrorAction SilentlyContinue
}

# --- done flag ------------------------------------------------------------------
[IO.File]::WriteAllText((Join-Path $flags "DONE-$stamp.txt"), $sessionDir)
Remove-Item $lockFile -Force -ErrorAction SilentlyContinue
Get-ChildItem $flags -Filter 'STOP-*.txt' -ErrorAction SilentlyContinue | Remove-Item -Force -ErrorAction SilentlyContinue
Log 'session done'
