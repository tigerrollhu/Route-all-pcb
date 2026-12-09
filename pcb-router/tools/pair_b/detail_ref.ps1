param([string]$Exe, [string]$RefDir, [string]$Out, [string[]]$Jobs, [string]$Env = "", [string]$Tag = "c", [string]$Extra = "--threads 1")
# S3 identity of one exe against a reference set made by detail_seq.ps1 (<RefDir>\<tag>_b.routes), one process at a
# time at below-normal priority (PC cap 11-15), PCBR_BACKSTOP=10 as there. Jobs as detail_seq.ps1:
# <tag>|<board.pcbr>|<time-limit>. $Env: K=V[,K=V] set for this exe's runs only (the unit counter: PCBR_CHKUNITS=1).
# Routes compared without the timing STAT lines (seconds / wall / attempt_k).
New-Item -ItemType Directory -Force $Out | Out-Null
$env:PCBR_BACKSTOP = "10"
foreach ($v in "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS") { Set-Item "Env:$v" "1" }
$kv = @(); if ($Env) { $kv = $Env.Split(",") }
$done = @()
foreach ($j in $Jobs) {
    $t, $bp, $tl = $j.Split("|", 3)
    foreach ($p in $kv) { $k, $v = $p.Split("=", 2); Set-Item "Env:$k" $v }
    $args = @("detail", "`"$bp`"", "$Out\$($t)_$Tag.routes", "--time-limit", $tl)
    if ($Extra) { $args += $Extra.Split(" ") }
    $pr = Start-Process -FilePath $Exe -ArgumentList $args -NoNewWindow -PassThru -RedirectStandardError "$Out\$($t)_$Tag.err" -RedirectStandardOutput "$Out\$($t)_$Tag.out"
    try { $pr.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
    $pr.WaitForExit()
    foreach ($p in $kv) { Remove-Item ("Env:" + $p.Split("=", 2)[0]) -ErrorAction SilentlyContinue }
    $done += $t
}
Remove-Item Env:PCBR_BACKSTOP
$same = 0
foreach ($t in $done) {
    $f = { param($p) Get-Content $p | Where-Object { $_ -notmatch '^STAT (seconds|wall)' -and $_ -notmatch '^STAT \S*(seconds|wall)' -and $_ -notmatch '^STAT attempt_\d+ ' } }
    $ra = & $f "$RefDir\$($t)_b.routes"
    $rb = & $f "$Out\$($t)_$Tag.routes"
    $d = @(Compare-Object $ra $rb -SyncWindow 0)
    $wa = (Get-Content "$RefDir\$($t)_b.out" | Select-String 'seconds=(\S+)').Matches.Groups[1].Value
    $wb = (Get-Content "$Out\$($t)_$Tag.out" | Select-String 'seconds=(\S+)').Matches.Groups[1].Value
    if ($d.Count -eq 0) { $same++ }
    "{0}: lines {1} / {2}, differing {3}; seconds {4} / {5}" -f $t, $ra.Count, $rb.Count, $d.Count, $wa, $wb
    $d | Select-Object -First 4 | ForEach-Object { "   " + $_.SideIndicator + " " + $_.InputObject.Substring(0, [Math]::Min(160, $_.InputObject.Length)) }
}
"identical on $same / $($done.Count)"
