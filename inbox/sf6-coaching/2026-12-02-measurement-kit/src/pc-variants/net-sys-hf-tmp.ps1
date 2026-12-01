$ErrorActionPreference = 'Stop'
$dir = 'C:\Users\jshos\Muse\sessions\20261120-233410'
# ---- system.csv ----
$sys = Import-Csv "$dir\system.csv"
$gpuP = ($sys | Measure-Object GpuPowerW -Average -Maximum)
$gpuT = ($sys | Measure-Object GpuTempC -Maximum)
$gpuC = ($sys | Measure-Object GpuClockMHz -Maximum)
$avail = ($sys | Measure-Object AvailMB -Minimum -Maximum -Average)
$disk = ($sys | Measure-Object DiskMaxPct -Maximum)
$diskTop = $sys | Sort-Object {[double]$_.DiskMaxPct} -Descending | Select-Object -First 5
$availSorted = ($sys | ForEach-Object { [double]$_.AvailMB } | Sort-Object)
$availP5 = $availSorted[[int]($availSorted.Count * 0.05)]
'SYSTEM rows={0} GpuPower avg={1:N1} max={2:N1} GpuTemp max={3:N1} GpuClock max={4:N0} AvailMB min={5:N0} p5={6:N0} avg={7:N0} max={8:N0} DiskMaxPct max={9:N1}' -f $sys.Count, $gpuP.Average, $gpuP.Maximum, $gpuT.Maximum, $gpuC.Maximum, $avail.Minimum, $availP5, $avail.Average, $avail.Maximum, $disk.Maximum
'TOP DiskMaxPct rows:'
$diskTop | ForEach-Object { '  {0} DiskMaxPct={1} DiskMBs={2} AvailMB={3} GpuPower={4}' -f $_.Time, $_.DiskMaxPct, $_.DiskMBs, $_.AvailMB, $_.GpuPowerW }
$lowAvail = $sys | Where-Object { [double]$_.AvailMB -lt 6000 } | Select-Object -First 5
'AvailMB<6000 rows: {0}' -f @($lowAvail).Count
$lowAvail | ForEach-Object { '  {0} AvailMB={1} DiskMaxPct={2}' -f $_.Time, $_.AvailMB, $_.DiskMaxPct }
# ---- net.csv ----
$net = Import-Csv "$dir\net.csv"
foreach ($t in @('lan','cgnat','internet')) {
  $rows = @($net | Where-Object { $_.Target -eq $t })
  $ok = @($rows | Where-Object { $_.Status -eq 'OK' })
  $loss = $rows.Count - $ok.Count
  $rtts = ($ok | ForEach-Object { [double]$_.RttMs } | Sort-Object)
  if ($rtts.Count -gt 0) {
    $med = $rtts[[int]($rtts.Count * 0.5)]
    $p95 = $rtts[[int]($rtts.Count * 0.95)]
    $mx = $rtts[$rtts.Count - 1]
    'NET {0} n={1} loss={2} ({3:N2}%) median={4:N1} p95={5:N1} max={6:N1}' -f $t, $rows.Count, $loss, (100.0 * $loss / $rows.Count), $med, $p95, $mx
  } else {
    'NET {0} n={1} loss={2} no OK samples' -f $t, $rows.Count, $loss
  }
}
# per-minute p95 for internet
$byMin = @{}
foreach ($r in ($net | Where-Object { $_.Target -eq 'internet' -and $_.Status -eq 'OK' })) {
  $m = $r.Time.Substring(0,5)
  if (-not $byMin.ContainsKey($m)) { $byMin[$m] = New-Object System.Collections.Generic.List[double] }
  $byMin[$m].Add([double]$_.RttMs)
}
'INTERNET per-minute p95 > 25ms:'
foreach ($m in ($byMin.Keys | Sort-Object)) {
  $arr = $byMin[$m].ToArray(); [Array]::Sort($arr)
  $p95 = $arr[[int]($arr.Count * 0.95)]
  if ($p95 -gt 25) { '  {0} p95={1:N1} max={2:N1} n={3}' -f $m, $p95, $arr[$arr.Count-1], $arr.Count }
}
# worst internet samples
'WORST internet samples:'
$net | Where-Object { $_.Target -eq 'internet' -and $_.Status -eq 'OK' } | Sort-Object {[double]$_.RttMs} -Descending | Select-Object -First 10 | ForEach-Object { '  {0} RttMs={1}' -f $_.Time, $_.RttMs }
'WORST lan samples:'
$net | Where-Object { $_.Target -eq 'lan' -and $_.Status -eq 'OK' } | Sort-Object {[double]$_.RttMs} -Descending | Select-Object -First 5 | ForEach-Object { '  {0} RttMs={1}' -f $_.Time, $_.RttMs }
'WORST cgnat samples:'
$net | Where-Object { $_.Target -eq 'cgnat' -and $_.Status -eq 'OK' } | Sort-Object {[double]$_.RttMs} -Descending | Select-Object -First 5 | ForEach-Object { '  {0} RttMs={1}' -f $_.Time, $_.RttMs }
# ---- hardfaults.txt ----
$total = 0; $byProc = @{}
foreach ($line in [IO.File]::ReadLines("$dir\hardfaults.txt")) {
  if ($line -match '^\s*(\d+)\s*,\s*(\d+)\s*,\s*(.+?)\s*\(') {
    $n = [int]$Matches[1]; $proc = $Matches[3].Trim()
    $total += $n
    if (-not $byProc.ContainsKey($proc)) { $byProc[$proc] = 0 }
    $byProc[$proc] += $n
  }
}
'HARDFAULTS total={0} perMin={1:N1} (play 56.1 min)' -f $total, ($total / 56.1)
foreach ($k in ($byProc.Keys | Sort-Object { $byProc[$_] } -Descending | Select-Object -First 8)) {
  '  {0}: {1} ({2:N1}%)' -f $k, $byProc[$k], (100.0 * $byProc[$k] / $total)
}
