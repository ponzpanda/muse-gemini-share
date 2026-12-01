$ErrorActionPreference = 'Stop'
$path = 'C:\Users\jshos\Muse\sessions\20261120-233410\frametime.csv'
$first10End = [datetime]'2026-11-21 08:44:13'
$times = New-Object System.Collections.Generic.List[double]
$count = 0; $sum = 0.0; $max = 0.0; $maxTime = ''; $over50 = 0; $over25 = 0
$over50first10 = 0; $over50rest = 0; $over50cpuBusy = 0; $over50loadWait = 0
$worst = New-Object System.Collections.Generic.List[object]
$firstTs = $null; $lastTs = $null
foreach ($line in [IO.File]::ReadLines($path)) {
  if ($count -eq 0 -and $line.StartsWith('Application,')) { continue }
  $f = $line -split ','
  if ($f.Count -lt 22) { continue }
  if ($f[10] -eq 'NA') { continue }
  $ms = [double]$f[10]
  if ($f[8] -eq 'NA') { $ts = $lastTs } else { $ts = [datetime]$f[8] }
  if ($null -eq $ts) { continue }
  if ($null -eq $firstTs) { $firstTs = $ts }
  $lastTs = $ts
  $count++; $sum += $ms
  $times.Add($ms)
  if ($ms -gt $max) { $max = $ms; $maxTime = $f[8] }
  if ($ms -gt 50) {
    $over50++
    if ($ts -lt $first10End) { $over50first10++ } else { $over50rest++ }
    $cpu = 0.0; $gpu = 0.0
    if ($f[17] -ne 'NA') { $cpu = [double]$f[17] }
    if ($f[21] -ne 'NA') { $gpu = [double]$f[21] }
    if ($cpu -gt 0.8 * $ms) { $over50cpuBusy++ }
    if ($cpu -lt 10 -and $gpu -lt 10) { $over50loadWait++ }
    $worst.Add([pscustomobject]@{ Ms = $ms; Ts = $f[8]; Cpu = $cpu; Gpu = $gpu })
  }
  if ($ms -gt 25) { $over25++ }
}
$avgMs = $sum / $count
$avgFps = 1000.0 / $avgMs
$sorted = $times.ToArray(); [Array]::Sort($sorted)
$n1 = [int][Math]::Ceiling($count * 0.01)
$worst1 = $sorted[($count - $n1)..($count - 1)]
$meanWorst1 = ($worst1 | Measure-Object -Average).Average
$low1 = 1000.0 / $meanWorst1
$durMin = ($lastTs - $firstTs).TotalMinutes
'FRAMETIME count={0} durMin={1:N1} avgFps={2:N2} low1={3:N2} maxMs={4:N1} maxTs={5} over50={6} over25={7} over50first10={8} over50rest={9} over50cpuBusy={10} over50loadWait={11}' -f $count, $durMin, $avgFps, $low1, $max, $maxTime, $over50, $over25, $over50first10, $over50rest, $over50cpuBusy, $over50loadWait
'TOP10 worst frames (PresentMon time, -9h = local):'
$worst | Sort-Object Ms -Descending | Select-Object -First 10 | ForEach-Object { '  {0:N1} ms  {1}  cpu={2:N1} gpu={3:N1}' -f $_.Ms, $_.Ts, $_.Cpu, $_.Gpu }
