# SF6 session kit - performance counter + GPU sampler.
# Samples every ~2 seconds and appends one CSV row per sample.
# GPU values come from one nvidia-smi query per sample (a continuous
# nvidia-smi log loses its buffer when the process is stopped).
# Stops when the stop-flag file appears or after 5 hours.
param(
  [Parameter(Mandatory=$true)][string]$OutFile,
  [Parameter(Mandatory=$true)][string]$StopFlag
)
$ErrorActionPreference = 'SilentlyContinue'
$smi = Join-Path $env:SystemRoot 'System32\nvidia-smi.exe'
$smiQuery = '--query-gpu=power.draw,clocks.gr,clocks.mem,temperature.gpu,utilization.gpu,utilization.memory,memory.used'
$counters = @(
  '\Memory\Available MBytes',
  '\Processor(_Total)\% Processor Time',
  '\PhysicalDisk(*)\% Disk Time',
  '\PhysicalDisk(_Total)\Disk Bytes/sec'
)
'Time,AvailMB,CPUPct,DiskMaxPct,DiskMBs,GpuPowerW,GpuClockMHz,GpuMemClockMHz,GpuTempC,GpuUtilPct,GpuMemUtilPct,GpuMemUsedMB' | Out-File -FilePath $OutFile -Encoding ascii
$deadline = (Get-Date).AddHours(5)
while ((Get-Date) -lt $deadline) {
  if (Test-Path $StopFlag) { break }
  $s = Get-Counter -Counter $counters -MaxSamples 1
  $avail = $null; $cpu = $null; $diskMax = 0.0; $diskBytes = $null
  foreach ($cs in $s.CounterSamples) {
    if ($cs.Path -like '*\memory\available mbytes') {
      $avail = [math]::Round($cs.CookedValue, 0)
    } elseif ($cs.Path -like '*\processor(_total)\% processor time') {
      $cpu = [math]::Round($cs.CookedValue, 1)
    } elseif ($cs.Path -like '*\disk bytes/sec') {
      $diskBytes = [math]::Round($cs.CookedValue / 1MB, 3)
    } elseif (($cs.Path -like '*\% disk time') -and ($cs.InstanceName -ne '_Total')) {
      if ($cs.CookedValue -gt $diskMax) { $diskMax = $cs.CookedValue }
    }
  }
  # Default to 7 empty GPU fields so the row always has 12 columns even
  # when nvidia-smi fails (review F-002: a bare '' collapsed the row to 6).
  $gpu = ',,,,,,'
  $raw = & $smi $smiQuery '--format=csv,noheader,nounits' 2>$null
  if ($raw) {
    $parts = ($raw -split ',') | ForEach-Object { $_.Trim() }
    if ($parts.Count -eq 7) { $gpu = $parts -join ',' }
  }
  $line = '{0},{1},{2},{3},{4},{5}' -f (Get-Date -Format 'HH:mm:ss'), $avail, $cpu, [math]::Round($diskMax, 1), $diskBytes, $gpu
  Add-Content -Path $OutFile -Value $line -Encoding ascii
  Start-Sleep -Seconds 2
}
