# SF6 session kit - network latency sampler.
# Pings three targets in rotation for the whole session:
#   lan      192.168.1.1  - the router (home segment)
#   cgnat    10.92.160.1  - first hop past the router (ISP access / CGNAT gateway)
#   internet 1.1.1.1      - full path to the internet (bufferbloat shows up here)
# One CSV row per ping: Time,Target,RttMs,Status (RttMs = -1 on failure).
# Stops when the stop-flag file appears or after 5 hours.
param(
  [Parameter(Mandatory=$true)][string]$OutFile,
  [Parameter(Mandatory=$true)][string]$StopFlag
)
$ErrorActionPreference = 'SilentlyContinue'
$targets = @(
  @{ Label = 'lan';      Address = '192.168.1.1' },
  @{ Label = 'cgnat';    Address = '10.92.160.1' },
  @{ Label = 'internet'; Address = '1.1.1.1' }
)
'Time,Target,RttMs,Status' | Out-File -FilePath $OutFile -Encoding ascii
$ping = New-Object System.Net.NetworkInformation.Ping
$deadline = (Get-Date).AddHours(5)
while ((Get-Date) -lt $deadline) {
  if (Test-Path $StopFlag) { break }
  foreach ($t in $targets) {
    $rtt = -1; $status = 'Timeout'
    try {
      $reply = $ping.Send($t.Address, 700)
      if ($reply.Status -eq 'Success') { $rtt = $reply.RoundtripTime; $status = 'OK' }
      else { $status = $reply.Status.ToString() }
    } catch { $status = 'Error' }
    $line = '{0},{1},{2},{3}' -f (Get-Date -Format 'HH:mm:ss.fff'), $t.Label, $rtt, $status
    Add-Content -Path $OutFile -Value $line -Encoding ascii
  }
  Start-Sleep -Milliseconds 200
}
$ping.Dispose()
