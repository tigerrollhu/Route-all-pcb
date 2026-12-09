param([string]$Out, [string[]]$Jobs, [string]$TL = "0", [string]$Routes = "")
# M5 skew closure arms (local, pcbr's verdict only): `pcbr pair` on the 7 HT-P boards, one process at a time,
# BelowNormal priority, OMP / BLAS / RAYON threads = 1 (`pcbr pair` has no thread flag). Coordinator 11-15: runs go
# alongside other jobs, but a process starts only while free memory is >= 6 GB (else it waits). The PC's other
# pcbr / kicad-cli / KiCad-python processes at each start are logged, as the load note for the timing guards.
# Each job is <board>|<exe>|<tag>|<K=V,K=V,...> (K=V list may be empty). Output <Out>\<board>_<tag>.{routes,txt,out,err};
# wall times in <Out>\walls.txt. $Routes: the second argument instead of the board's human.routes (an empty routes
# file = no human copper, the `-` arm). $TL: --time-limit (0 = none).
$HT = "C:\Users\notin\pcb-route-data\runs\pcbr_ht\boards"
New-Item -ItemType Directory -Force $Out | Out-Null
foreach ($v in "OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS", "RAYON_NUM_THREADS") { Set-Item "Env:$v" "1" }
# every PCBR_PAIR_* switch (and PCBR_HUMAN_REF) is cleared before and after each job is started
$sw = @("PCBR_HUMAN_REF") + @(Get-ChildItem Env: | Where-Object Name -like "PCBR_PAIR_*" | ForEach-Object Name)
foreach ($j in $Jobs) { $kvs = $j.Split("|", 4)[3]; if ($kvs) { foreach ($p in $kvs.Split(",")) { $sw += $p.Split("=", 2)[0] } } }
$sw = @($sw | Select-Object -Unique)
function Get-FreeGb { return (Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB }
function Get-OtherHeavy {
    return @(Get-CimInstance Win32_Process | Where-Object {
            ($_.Name -like "pcbr*.exe") -or ($_.Name -eq "kicad-cli.exe") -or
            ($_.Name -eq "python.exe" -and $_.CommandLine -and ($_.CommandLine -match "KiCad|pcbnew"))
        }).Count
}
foreach ($j in $Jobs) {
    $h, $exe, $tag, $kv = $j.Split("|", 4)
    $waited = 0
    while ((Get-FreeGb) -lt 6.0) { Start-Sleep -Seconds 20; $waited += 20 }
    $bd = (Get-ChildItem $HT -Directory | Where-Object Name -like "$($h)_*" | Select-Object -First 1).FullName
    $rf = if ($Routes) { $Routes } else { "$bd\human.routes" }
    foreach ($v in $sw) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
    if ($kv) { foreach ($p in $kv.Split(",")) { $k, $v = $p.Split("=", 2); Set-Item "Env:$k" $v } }
    $argl = @("pair", "$bd\board.pcbr", $rf, "$Out\$($h)_$tag.routes", "--report", "$Out\$($h)_$tag.txt", "--time-limit", $TL)
    $load = Get-OtherHeavy
    $free = Get-FreeGb
    $t0 = Get-Date
    $pr = Start-Process -FilePath $exe -ArgumentList $argl -NoNewWindow -PassThru -RedirectStandardError "$Out\$($h)_$tag.err" -RedirectStandardOutput "$Out\$($h)_$tag.out"
    try { $pr.PriorityClass = [System.Diagnostics.ProcessPriorityClass]::BelowNormal } catch {}
    foreach ($v in $sw) { Remove-Item "Env:$v" -ErrorAction SilentlyContinue }
    # load samples every 60 s while it runs: other heavy processes (mine excluded)
    $samples = @()
    while (-not $pr.WaitForExit(60000)) { $samples += ((Get-OtherHeavy) - 1) }
    $wall = ((Get-Date) - $t0).TotalSeconds
    $avg = if ($samples.Count) { "{0:N1}" -f (($samples | Measure-Object -Average).Average) } else { "-" }
    "{0} {1} wall={2:F1} waited={3} exit={4} start={5:HH:mm:ss} free_gb={6:F1} other_heavy_at_start={7} other_heavy_avg={8} env={9}" -f $h, $tag, $wall, $waited, $pr.ExitCode, $t0, $free, $load, $avg, $kv | Out-File -Append -Encoding utf8 "$Out\walls.txt"
}
"done" | Out-File -Append -Encoding utf8 "$Out\walls.txt"
