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
      $nums = [regex]::Matches($ln, '\d+\s+\d+\.\d+') | ForEach-Object { [int](($_.Value -split '\s+')[0]) }
      if ($nums.Count -ge 6) {
        $sum = ($nums | Measure-Object -Sum).Sum
        if (-not $moduleUse.ContainsKey($section + '|' + $mod)) { $moduleUse[$section + '|' + $mod] = 0 }
        $moduleUse[$section + '|' + $mod] += $sum
      }
      continue
    }
  }
  if ($ln -match '^Total =\s*(\d+)\s*$') {
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = 0; maxBucket = 0 } }
    $stats[$key].total = [int]$Matches[1]
    continue
  }
  if ($ln -match '^Total =\s*(\d+) for module (.+)$') {
    $context = $Matches[2].Trim()
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = 0; maxBucket = 0 } }
    $stats[$key].total = [int]$Matches[1]
    continue
  }
  if ($ln -match 'Elapsed Time, >\s*(\d+) usecs AND <=\s*(\d+) usecs,\s*(\d+),') {
    $cnt = [int]$Matches[3]; $ceil = [int]$Matches[2]
    $key = $section + '|' + $context
    if (-not $stats.ContainsKey($key)) { $stats[$key] = @{ total = 0; maxBucket = 0 } }
    if ($cnt -gt 0 -and $ceil -gt $stats[$key].maxBucket) { $stats[$key].maxBucket = $ceil }
    continue
  }
}

$outLines += '== duration stats (total count, highest non-empty bucket in usec) =='
foreach ($k in ($stats.Keys | Sort-Object)) {
  $s = $stats[$k]
  $outLines += ('{0} total={1} maxBucket<={2}' -f $k, $s.total, $s.maxBucket)
}
$outLines += ''
$outLines += '== module CPU time in DPC/ISR (usec, summed over CPUs) =='
foreach ($k in ($moduleUse.Keys | Sort-Object { -$moduleUse[$_] })) {
  $outLines += ('{0} {1}' -f $k, $moduleUse[$k])
}
[IO.File]::WriteAllLines($Out, $outLines, (New-Object System.Text.UTF8Encoding($false)))
Write-Host ('summary written: ' + $Out)
