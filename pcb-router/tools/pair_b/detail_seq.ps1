param([string]$ExeA, [string]$ExeB, [string]$Out, [string[]]$Jobs, [string]$Extra = "--threads 1")
# S3 identity of two exes, one process at a time at below-normal priority (PC cap 11-15). Each job is
# <tag>|<board.pcbr>|<time-limit>; both exes run on it in turn with PCBR_BACKSTOP=10 (the wall backstop never cuts a
# run), then the routes are compared without the timing STAT lines (seconds / wall).
New-Item -ItemType Directory -Force $Out | Out-Null
$env:PCBR_BACKSTOP = "10"
foreach ($v in "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS") { Set-Item "Env:$v" "1" }
$done = @()
foreach ($j in $Jobs) {
    $tag, $bp, $tl = $j.Split("|", 3)
    foreach ($x in @(@("a", $ExeA), @("b", $ExeB))) {
        $args = @("detail", "`"$bp`"", "$Out\$($tag)_$($x[0]).routes", "--time-limit", $tl)
        if ($Extra) { $args += $Extra.Split(" ") }
        $pr = Start-Process -FilePath $x[1] -ArgumentList $args -NoNewWindow -PassThru -RedirectStandardError "$Out\$($tag)_$($x[0]).err" -RedirectStandardOutput "$Out\$($tag)_$($x[0]).out"
        try { $pr.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
        $pr.WaitForExit()
    }
    $done += $tag
}
Remove-Item Env:PCBR_BACKSTOP
foreach ($tag in $done) {
    $f = { param($p) Get-Content $p | Where-Object { $_ -notmatch '^STAT (seconds|wall)' -and $_ -notmatch '^STAT \S*(seconds|wall)' -and $_ -notmatch '^STAT attempt_\d+ ' } }
    $ra = & $f "$Out\$($tag)_a.routes"
    $rb = & $f "$Out\$($tag)_b.routes"
    $d = @(Compare-Object $ra $rb)
    $wa = (Get-Content "$Out\$($tag)_a.out" | Select-String 'seconds=(\S+)').Matches.Groups[1].Value
    $wb = (Get-Content "$Out\$($tag)_b.out" | Select-String 'seconds=(\S+)').Matches.Groups[1].Value
    "{0}: lines {1} / {2}, differing {3}; seconds {4} / {5}" -f $tag, $ra.Count, $rb.Count, $d.Count, $wa, $wb
    $d | Select-Object -First 6 | ForEach-Object { "   " + $_.SideIndicator + " " + $_.InputObject.Substring(0, [Math]::Min(160, $_.InputObject.Length)) }
}
