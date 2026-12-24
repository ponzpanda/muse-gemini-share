# publish-session.ps1 (v3.1 Stage 2+3 async analyzer, secret guard & retry uploader)
# Runs asynchronously after session.ps1 writes DONE-<stamp>.txt.
#   1. Runs analyze-session-v3.py to produce YYYY-MM-DD-session-HHMMSS.task.json.
#   2. Copies ONLY whitelisted .task.json files into <KitDir>\pending-upload\.
#   3. Scans every queued file with strict secret/PII/IPv4 guard BEFORE upload.
#   4. Uploads to Google Drive inbox/sf6-coaching/ via configured uploader
#      (gdrive CLI, rclone, or custom UploadCommand for testing/Muse hook).
#   5. Deletes from pending-upload\ only on confirmed success; keeps on failure
#      for automatic retry on the next session.
param(
  [string]$SessionDir = '',
  [string]$KitDir = $PSScriptRoot,
  [string]$DriveFolderId = '1TQK2t8Zbbxif26MV_S3uRryd5-qhhkMu',
  [string]$RcloneRemote = '',
  [string]$UploadCommand = '',
  [int]$MaxSizeBytes = 20480,
  [switch]$DryRun
)

$ErrorActionPreference = 'Continue'
$pendingDir = Join-Path $KitDir 'pending-upload'
$logsDir = Join-Path $KitDir 'logs'
foreach ($d in @($pendingDir, $logsDir)) {
  if (-not (Test-Path $d)) { New-Item -ItemType Directory -Path $d -Force | Out-Null }
}
$logFile = Join-Path $logsDir 'publish.log'

function PubLog($m) {
  $line = '{0} {1}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:sszzz'), $m
  Add-Content -Path $logFile -Value $line -Encoding utf8
}

function Test-WhitelistFilename([string]$FileName) {
  return ($FileName -match '^\d{4}-\d{2}-\d{2}-session-\d{6}\.task\.json$')
}

function Test-SecretGuard([string]$FilePath) {
  $issues = New-Object System.Collections.Generic.List[string]
  $item = Get-Item $FilePath -ErrorAction SilentlyContinue
  if (-not $item) {
    $issues.Add('file_not_found')
    return $issues
  }
  if ($item.Length -gt $MaxSizeBytes) {
    $issues.Add("size_exceeds_cap:$($item.Length)>$MaxSizeBytes")
  }
  $text = Get-Content -Path $FilePath -Raw -Encoding UTF8

  $patterns = @(
    @{ Name = 'windows_user_path'; Regex = '[A-Za-z]:[\\/]+Users[\\/]+[^\\/\s"'']+[\\/]+' },
    @{ Name = 'ssh_key_path';      Regex = '(?:openwrt_sf6_ed25519|id_ed25519|id_rsa|\.ssh[\\/]+)' },
    @{ Name = 'private_key_pem';   Regex = '-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----' },
    @{ Name = 'github_token';      Regex = '\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}\b|\bgithub_pat_[A-Za-z0-9_]{20,}\b' },
    @{ Name = 'google_api_key';    Regex = '\bAIza[0-9A-Za-z_-]{35}\b' },
    @{ Name = 'api_secret_key';    Regex = '\bsk-(?:proj-|ant-)?[A-Za-z0-9_-]{20,}\b' },
    @{ Name = 'bearer_token';      Regex = '\bBearer\s+[A-Za-z0-9._-]{20,}\b' },
    @{ Name = 'ntfy_secret_url';   Regex = 'https?://ntfy\.sh/[A-Za-z0-9_-]{12,}' }
  )
  foreach ($p in $patterns) {
    if ([regex]::IsMatch($text, $p.Regex)) {
      $issues.Add($p.Name)
    }
  }

  # Reject any global IPv4 except whitelisted 1.1.1.1 and RFC1918/loopback/CGNAT (192.168.*, 10.*, 127.*, 100.64-127.*, 172.16-31.*)
  $ipMatches = [regex]::Matches($text, '(?<![0-9.])(\d{1,3})\.(\d{1,3})\.(\d{1,3})\.(\d{1,3})(?![0-9.])')
  foreach ($m in $ipMatches) {
    $a = [int]$m.Groups[1].Value
    $b = [int]$m.Groups[2].Value
    $c = [int]$m.Groups[3].Value
    $d = [int]$m.Groups[4].Value
    if ($a -gt 255 -or $b -gt 255 -or $c -gt 255 -or $d -gt 255) { continue }
    $ip = "$a.$b.$c.$d"
    $allowed = ($ip -eq '1.1.1.1') -or ($ip -eq '0.0.0.0') -or `
               ($a -eq 10) -or ($a -eq 127) -or `
               ($a -eq 192 -and $b -eq 168) -or `
               ($a -eq 172 -and $b -ge 16 -and $b -le 31) -or `
               ($a -eq 100 -and $b -ge 64 -and $b -le 127)
    if (-not $allowed) {
      $issues.Add("non_whitelisted_ipv4:$ip")
    }
  }

  # Validate JSON structure & exchange/1 marker
  try {
    $obj = $text | ConvertFrom-Json
    if ($obj.schema -ne 'exchange/1' -or $obj.kind -ne 'task') {
      $issues.Add('invalid_exchange_schema')
    }
  } catch {
    $issues.Add('invalid_json')
  }

  return $issues
}

function Invoke-FileUpload([string]$FilePath) {
  if ($DryRun) {
    PubLog "DRYRUN would upload $(Split-Path $FilePath -Leaf)"
    return $true
  }
  if (-not [string]::IsNullOrWhiteSpace($UploadCommand)) {
    # Custom uploader script/command (e.g. Muse Drive sync or test harness)
    & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $UploadCommand -FilePath $FilePath -FolderId $DriveFolderId 2>&1 | ForEach-Object { PubLog "uploader: $_" }
    return ($LASTEXITCODE -eq 0)
  }
  $gdriveCmd = Get-Command 'gdrive' -ErrorAction SilentlyContinue
  if ($gdriveCmd) {
    & gdrive mutate upload $FilePath --parent $DriveFolderId 2>&1 | ForEach-Object { PubLog "gdrive: $_" }
    return ($LASTEXITCODE -eq 0)
  }
  $rcloneCmd = Get-Command 'rclone' -ErrorAction SilentlyContinue
  if ($rcloneCmd -and -not [string]::IsNullOrWhiteSpace($RcloneRemote)) {
    & rclone copy $FilePath $RcloneRemote 2>&1 | ForEach-Object { PubLog "rclone: $_" }
    return ($LASTEXITCODE -eq 0)
  }
  PubLog "upload deferred: no uploader configured/available for $(Split-Path $FilePath -Leaf)"
  return $false
}

# --- Step 0: Upload session to D588/V server and analyze there ---------------
# Added 2026-12-23 (server migration): raw session goes to the home server
# (ops@192.168.1.161:/srv/data/projects/sf6-kit/inbox/<stamp>/), which runs
# the analyzer and archives it. Local analyze + Drive upload below remain
# as fallback until the server path is proven over several sessions.
$ServerHost = 'ops@192.168.1.161'
$ServerKey = Join-Path $KitDir 'keys\sf6_kit_server_ed25519'
if (-not [string]::IsNullOrWhiteSpace($SessionDir) -and (Test-Path $SessionDir) -and (Test-Path $ServerKey)) {
  $stamp = Split-Path $SessionDir -Leaf
  $sshOpts = @('-F', 'NUL', '-i', $ServerKey, '-o', 'IdentityAgent=none', '-o', 'IdentitiesOnly=yes', '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new', '-o', "UserKnownHostsFile=$(Join-Path $KitDir 'keys\known_hosts_server')", '-o', 'ConnectTimeout=5', '-o', 'ServerAliveInterval=10', '-o', 'ServerAliveCountMax=3')
  if ($DryRun) {
    PubLog "DRYRUN would upload session $stamp to server $ServerHost"
  } else {
    $tmpOut = Join-Path $logsDir 'server-cmd-tmp.txt'
    & ssh.exe @sshOpts $ServerHost "mkdir -p /srv/data/projects/sf6-kit/inbox/$stamp" > $tmpOut 2>&1
    $mkdirExit = $LASTEXITCODE
    if (Test-Path $tmpOut) { Get-Content $tmpOut | ForEach-Object { PubLog "server mkdir: $_" } }
    if ($mkdirExit -eq 0) {
      & scp.exe @sshOpts -r "$SessionDir\*" "${ServerHost}:/srv/data/projects/sf6-kit/inbox/$stamp/" > $tmpOut 2>&1
      $scpExit = $LASTEXITCODE
      if (Test-Path $tmpOut) { Get-Content $tmpOut | ForEach-Object { PubLog "server scp: $_" } }
      PubLog "server upload scp exit=$scpExit stamp=$stamp"
      if ($scpExit -eq 0) {
        & ssh.exe @sshOpts $ServerHost "/srv/data/projects/sf6-kit/bin/receive-session.sh $stamp" > $tmpOut 2>&1
        if (Test-Path $tmpOut) { Get-Content $tmpOut | ForEach-Object { PubLog "server receive: $_" } }
        PubLog "server receive exit=$LASTEXITCODE stamp=$stamp"
      }
    } else {
      PubLog "server upload skipped: mkdir exit=$mkdirExit (server unreachable?)"
    }
  }
}

# --- Step 1: Run Stage 2 analyzer on SessionDir (if provided) -----------------
if (-not [string]::IsNullOrWhiteSpace($SessionDir) -and (Test-Path $SessionDir)) {
  $analyzer = Join-Path $KitDir 'analyze-session-v3.py'
  if (Test-Path $analyzer) {
    $pyCmd = Get-Command 'python' -ErrorAction SilentlyContinue
    if (-not $pyCmd) { $pyCmd = Get-Command 'py' -ErrorAction SilentlyContinue }
    if ($pyCmd) {
      $out = & $pyCmd.Source $analyzer --session-dir $SessionDir 2>&1
      $exitCode = $LASTEXITCODE
      PubLog ("analyze-session-v3.py exit={0} out={1}" -f $exitCode, (($out -join ' ') -replace '\s+', ' '))
      if ($exitCode -eq 0) {
        $jsonFiles = Get-ChildItem -Path $SessionDir -Filter '*-session-*.task.json' -File | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($jsonFiles -and (Test-WhitelistFilename $jsonFiles.Name)) {
          $dest = Join-Path $pendingDir $jsonFiles.Name
          Copy-Item -Path $jsonFiles.FullName -Destination $dest -Force
          PubLog "queued $($jsonFiles.Name) ($($jsonFiles.Length) bytes)"
        }
      }
    } else {
      PubLog 'ERROR: python not found; cannot run analyze-session-v3.py'
    }
  } else {
    PubLog "ERROR: analyzer not found at $analyzer"
  }
}

# --- Step 2: Process pending-upload queue (whitelist + secret guard + retry) --
$queued = Get-ChildItem -Path $pendingDir -File | Sort-Object LastWriteTime
$uploadedCount = 0
$failedCount = 0
$blockedCount = 0

foreach ($f in $queued) {
  if (-not (Test-WhitelistFilename $f.Name)) {
    PubLog "BLOCKED non-whitelisted file in pending-upload: $($f.Name) (never uploaded)"
    $blockedCount++
    continue
  }
  $issues = Test-SecretGuard $f.FullName
  if ($issues.Count -gt 0) {
    PubLog ("ABORTED secret/policy guard hit for {0}: {1}" -f $f.Name, ($issues -join ', '))
    $blockedCount++
    continue
  }
  $ok = Invoke-FileUpload $f.FullName
  if ($ok) {
    Remove-Item -Path $f.FullName -Force -ErrorAction SilentlyContinue
    PubLog "UPLOADED and cleared $($f.Name)"
    $uploadedCount++
  } else {
    PubLog "KEPT in pending-upload for retry: $($f.Name)"
    $failedCount++
  }
}

PubLog "publish summary: uploaded=$uploadedCount failed=$failedCount blocked=$blockedCount"
if ($failedCount -gt 0 -or $blockedCount -gt 0) {
  exit 1
}
exit 0
