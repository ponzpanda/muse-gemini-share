$ErrorActionPreference = 'Stop'
$dir = 'C:\Users\jshos\Muse\sessions\20261120-233410'
# over-50 frames near disk bursts (PresentMon time = local +9h)
$w1s = [datetime]'2026-11-21 08:55:30'; $w1e = [datetime]'2026-11-21 08:56:40'
$w2s = [datetime]'2026-11-21 09:21:30'; $w2e = [datetime]'2026-11-21 09:22:30'
$w3s = [datetime]'2026-11-21 08:41:00'; $w3e = [datetime]'2026-11-21 08:42:30'
foreach ($line in [IO.File]::ReadLines("$dir\frametime.csv")) {
  if ($line.StartsWith('Application,')) { continue }
  $f = $line -split ','
  if ($f.Count -lt 22 -or $f[10] -eq 'NA' -or $f[8] -eq 'NA') { continue }
  $ms = [double]$f[10]; if ($ms -le 50) { continue }
  $ts = [datetime]$f[8]
  $w = ''
  if ($ts -ge $w1s -and $ts -le $w1e) { $w = 'DISK-BURST-2356' }
  elseif ($ts -ge $w2s -and $ts -le $w2e) { $w = 'DISK-BURST-0021' }
  elseif ($ts -ge $w3s -and $ts -le $w3e) { $w = 'LOADWAIT-2341' }
  if ($w -ne '') { '  {0} {1:N1} ms cpu={2} gpu={3} local={4}' -f $w, $ms, $f[17], $f[21], $ts.AddHours(-9).ToString('HH:mm:ss') }
}
# system rows around the three moments
$sys = Import-Csv "$dir\system.csv"
'--- system rows 23:41:20-23:42:05, 23:55:50-23:56:25, 00:21:40-00:22:10 ---'
$sys | Where-Object { ($_.Time -ge '23:41:20' -and $_.Time -le '23:42:05') -or ($_.Time -ge '23:55:50' -and $_.Time -le '23:56:25') -or ($_.Time -ge '00:21:40' -and $_.Time -le '00:22:10') } | ForEach-Object { '  {0} AvailMB={1} DiskMaxPct={2} DiskMBs={3} CPUPct={4}' -f $_.Time, $_.AvailMB, $_.DiskMaxPct, $_.DiskMBs, $_.CPUPct }
# internet loss by minute
$net = Import-Csv "$dir\net.csv"
$lossByMin = @{}
foreach ($r in ($net | Where-Object { $_.Target -eq 'internet' -and $_.Status -ne 'OK' })) {
  $m = $r.Time.Substring(0,5)
  if (-not $lossByMin.ContainsKey($m)) { $lossByMin[$m] = 0 }
  $lossByMin[$m]++
}
'--- internet loss minutes (count>2) ---'
foreach ($m in ($lossByMin.Keys | Sort-Object)) { if ($lossByMin[$m] -gt 2) { '  {0}: {1} lost' -f $m, $lossByMin[$m] } }
'--- internet loss sample times (first 20) ---'
$net | Where-Object { $_.Target -eq 'internet' -and $_.Status -ne 'OK' } | Select-Object -First 20 | ForEach-Object { '  {0} {1}' -f $_.Time, $_.Status }
