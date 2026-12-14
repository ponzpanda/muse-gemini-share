# Parse an xperf dpcisr report into a compact summary.
# Usage: parse-dpcisr.ps1 -Path <dpcisr.txt> -Out <summary.txt>
param(
  [Parameter(Mandatory=$true)][string]$Path,
  [Parameter(Mandatory=$true)][string]$Out
)
$lines = Get-Content $Path
$section = ''          # DPC or ISR
$context = 'OVERALL'   # OVERALL or module name
$outLines = @()
$moduleUse = @{}       # module -> total usec (from the usage table)
$stats = @{}           # "SECTION|context" -> @{total; maxBucket}
$inTable = $false
$skippedRows = 0   # review R2-005: count rows we could not parse instead of dropping them silently

foreach ($ln in $lines) {
  if ($ln -match '^DPC Info') { $section = 'DPC'; $context = 'OVERALL'; $inTable = $false; continue }
  if ($ln -match '^Interrupt Info') { $section = 'ISR'; $context = 'OVERALL'; $inTable = $false; continue }
  if ($ln -match 'CPU Usage Summing By Module') { $inTable = $true; continue }
  if ($ln -match '^Total =' -or $ln -match 'Elapsed Time') { $inTable = $false }
  if ($inTable) {
    if ($ln -match '^\s*$') { continue }
    if ($ln -match 'Module\s*$') { continue }
    if ($ln -match ',\s*([A-Za-z0-9_\.\-]+)\s*$') {
      $mod = $Matches[1]
      $nums = [regex]::Matches($ln, '\d+\s+\d+\.\d+') | ForEach-Object { [long](($_.Value -split '\s+')[0]) }
      if ($nums.Count -ge 6) {
        $sum = ($nums | Measure-Object -Sum).Sum
        if (-not $moduleUse.ContainsKey($section + '|' + $mod)) { $moduleUse[$section + '|' + $mod] = [long]0 }
        $moduleUse[$section + '|' + $mod] += $sum
      } else {
        $skippedRows++
      }
      continue
    }
  }
  if ($ln -match '^Total =\s*(\d+)\s*$') {
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = 0; maxBucket = 0 } }
    $stats[$key].total = [long]$Matches[1]
    continue
  }
  if ($ln -match '^Total =\s*(\d+) for module (.+)$') {
    $context = $Matches[2].Trim()
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = 0; maxBucket = 0 } }
    $stats[$key].total = [long]$Matches[1]
    continue
  }
  # Review R2-005: xperf bucket lines come in three shapes; the old regex
  # only matched the middle one and silently dropped the open-ended top
  # bucket (the worst latencies) and the bottom bucket.
  $bucketCeil = $null; $bucketCnt = [long]0; $bucketOpen = $false
  if ($ln -match 'Elapsed Time, >\s*(\d+) usecs AND <=\s*(\d+) usecs,\s*(\d+),') {
    $bucketCeil = [long]$Matches[2]; $bucketCnt = [long]$Matches[3]
  } elseif ($ln -match 'Elapsed Time, >\s*(\d+) usecs,\s*(\d+),') {
    $bucketCeil = [long]$Matches[1]; $bucketCnt = [long]$Matches[2]; $bucketOpen = $true
  } elseif ($ln -match 'Elapsed Time, <=\s*(\d+) usecs,\s*(\d+),') {
    $bucketCeil = [long]$Matches[1]; $bucketCnt = [long]$Matches[2]
  }
  if ($null -ne $bucketCeil) {
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = [long]0; maxBucket = [long]0; openMax = $false } }
    if ($bucketCnt -gt 0) {
      if ($bucketOpen) { $stats[$key].openMax = $true; $stats[$key].maxBucket = $bucketCeil }
      elseif ((-not $stats[$key].openMax) -and $bucketCeil -gt $stats[$key].maxBucket) { $stats[$key].maxBucket = $bucketCeil }
    }
    continue
  }
}

$outLines += '== duration stats (total count, highest non-empty bucket in usec) =='
foreach ($k in ($stats.Keys | Sort-Object)) {
  $s = $stats[$k]
  if ($s.openMax) { $outLines += ('{0} total={1} maxBucket>{2} (open-ended top bucket non-empty)' -f $k, $s.total, $s.maxBucket) }
  else { $outLines += ('{0} total={1} maxBucket<={2}' -f $k, $s.total, $s.maxBucket) }
}
if ($skippedRows -gt 0) { $outLines += ('WARNING: {0} module-table rows skipped (fewer than 6 CPU columns)' -f $skippedRows) }
$outLines += ''
$outLines += '== module CPU time in DPC/ISR (usec, summed over CPUs) =='
foreach ($k in ($moduleUse.Keys | Sort-Object { -$moduleUse[$_] })) {
  $outLines += ('{0} {1}' -f $k, $moduleUse[$k])
}
[IO.File]::WriteAllLines($Out, $outLines, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ('summary written: ' + $Out)
