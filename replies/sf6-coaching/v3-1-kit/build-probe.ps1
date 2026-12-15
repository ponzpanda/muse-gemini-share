# Build SF6SystemProbe.exe using the built-in 64-bit .NET Framework csc.exe
# (same zero-install toolchain as SF6InputLogger.cs).
param(
  [string]$Source = (Join-Path $PSScriptRoot 'SF6SystemProbe.cs'),
  [string]$OutExe = (Join-Path $PSScriptRoot 'SF6SystemProbe.exe')
)
$ErrorActionPreference = 'Stop'
$csc = Join-Path $env:SystemRoot 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path $csc)) {
  throw "64-bit csc.exe not found at $csc"
}
& $csc /nologo /optimize+ /platform:x64 /target:exe "/out:$OutExe" $Source
if ($LASTEXITCODE -ne 0) {
  throw "csc.exe failed with exit code $LASTEXITCODE"
}
$item = Get-Item $OutExe
Write-Host ("Built {0} ({1} bytes)" -f $item.FullName, $item.Length)
