param([string]$Out, [string[]]$Jobs, [int]$Par = 1, [string]$TL = "900", [string]$Routes = "", [string]$Boards = "C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards")
# Local arms, pcbr's verdict only. Each job is <board>|<exe>|<tag>|<K=V,K=V,...> (K=V list may be empty); runs $Par
# at a time (PC cap 11-15: one heavy process, BelowNormal priority, BLAS/OMP = 1), each with only its own PCBR_PAIR_* /
# PCBR_HUMAN_REF switches set. Output <Out>\<board>_<tag>.{routes,txt}. $Routes: the second argument instead of the
# board's human.routes (an empty routes file = no human copper); "{H}" in it is replaced by the board (H38, ...),
# "{D}" by its board dir's name (H38_haasoscope-...). $Boards: the dir holding the <board>_* dirs (a set's boards\).
$HT = $Boards
New-Item -ItemType Directory -Force $Out | Out-Null
foreach ($v in "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS") { Set-Item "Env:$v" "1" }
# every switch any job sets, every PCBR_PAIR_* already in the environment and PCBR_HUMAN_REF are cleared before and
# after each job is started (a switch not on this list once leaked into the next jobs: PCBR_PAIR_VTERM, 11-14)
$sw = @("PCBR_HUMAN_REF") + @(Get-ChildItem Env: | Where-Object Name -like "PCBR_PAIR_*" | ForEach-Object Name)
foreach ($j in $Jobs) { $kvs = $j.Split("|", 4)[3]; if ($kvs) { foreach ($p in $kvs.Split(",")) { $sw += $p.Split("=", 2)[0] } } }
$sw = @($sw | Select-Object -Unique)
$queue = [System.Collections.Generic.Queue[string]]::new()
foreach ($j in $Jobs) { $queue.Enqueue($j) }
$running = @()
$exitf = @{}
while ($queue.Count -gt 0 -or $running.Count -gt 0) {
    while ($queue.Count -gt 0 -and $running.Count -lt $Par) {
        $h, $exe, $tag, $kv = $queue.Dequeue().Split("|", 4)
        $bd = (Get-ChildItem $HT -Directory | Where-Object Name -like "$($h)_*" | Select-Object -First 1).FullName
        $rf = if ($Routes) { $Routes.Replace("{H}", $h).Replace("{D}", (Split-Path $bd -Leaf)) } else { "$bd\human.routes" }
        foreach ($v in $sw) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
        if ($kv) { foreach ($p in $kv.Split(",")) { $k, $v = $p.Split("=", 2); Set-Item "Env:$k" $v } }
        $args = @("pair", "$bd\board.pcbr", $rf, "$Out\$($h)_$tag.routes", "--report", "$Out\$($h)_$tag.txt", "--time-limit", $TL)
        $pr = Start-Process -FilePath $exe -ArgumentList $args -NoNewWindow -PassThru -RedirectStandardError "$Out\$($h)_$tag.err" -RedirectStandardOutput "$Out\$($h)_$tag.out"
        $null = $pr.Handle
        $exitf[$pr.Id] = "$Out\$($h)_$tag.exit"
        try { $pr.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
        $running += $pr
        foreach ($v in $sw) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
    }
    Start-Sleep -Seconds 3
    # the exit code of each finished job goes to <Out>\<board>_<tag>.exit (ball mode refuses human copper with 3)
    foreach ($q in @($running | Where-Object { $_.HasExited })) { [IO.File]::WriteAllText($exitf[$q.Id], [string]$q.ExitCode) }
    $running = @($running | Where-Object { -not $_.HasExited })
}
"done"
