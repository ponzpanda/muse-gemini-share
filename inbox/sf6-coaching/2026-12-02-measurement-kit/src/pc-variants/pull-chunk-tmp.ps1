$path=$args[0]; $off=[int64]$args[1]; $len=[int]$args[2]
$fs=[IO.File]::OpenRead($path); [void]$fs.Seek($off,'Begin'); $b=New-Object byte[] $len; $n=$fs.Read($b,0,$len); $fs.Close()
if ($n -lt $len) { $b=$b[0..($n-1)] }
[Convert]::ToBase64String($b)
