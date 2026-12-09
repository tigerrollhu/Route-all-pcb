param([Parameter(Mandatory = $true)][string]$Log, [Parameter(Mandatory = $true)][int]$ParentPid, [int]$Step = 30, [string]$StopFile = '')
# -StopFile (item 11 rev 3 block 18000-18305, director 11-15 ~22:25): when a sample sees free memory under 2 GB or commit
# headroom under 3 GB, the watcher writes <StopFile> with the numbers (once); m6_waitfree.ps1 -StopFile then starts no
# new job. The running job is never touched.
# M6 (coordinator 11-15: a run "alone"): log only, changes nothing in the run. While job <ParentPid> runs, one sample
# every Step seconds of the heavy processes that are not the job's own (not ParentPid or a descendant of it).
# Heavy = the m6_waitfree.ps1 set: kicad-cli, cargo / rustc, KiCad python or pcbnew, a python running pcb-place
# (pcb-family\place, place_snap, \pipeline.py), any pcbr process (any subcommand, e.g. `pcbr pair`), anything over 1 GB.
# Last line: ALONE (no sample saw another heavy process) or OVERLAP (samples with one, first and last time). Before it
# (11-15 22:2x): MEMORY peak_own_ws (the job's own process tree, summed working set, MB), min_free, and the number of
# samples with free memory under 2.5 GB. Each sample line carries free memory and commit headroom.
function Add-WLog([string]$m) { Add-Content -Path $Log -Value $m -Encoding utf8 }
Add-WLog ("start {0} parent={1} step={2}s" -f (Get-Date -Format 'HH:mm:ss'), $ParentPid, $Step)
$n = 0; $k = 0; $first = ''; $last = ''; $peak = 0; $minfree = 1e9; $low = 0
while (Get-CimInstance Win32_Process -Filter "ProcessId=$ParentPid") {
    $all = Get-CimInstance Win32_Process
    $mine = @{ $ParentPid = $true }
    $grew = $true
    while ($grew) {
        $grew = $false
        foreach ($p in $all) { if ($mine.ContainsKey([int]$p.ParentProcessId) -and -not $mine.ContainsKey([int]$p.ProcessId)) { $mine[[int]$p.ProcessId] = $true; $grew = $true } }
    }
    $mine[$PID] = $true
    $other = $all | Where-Object {
        (-not $mine.ContainsKey([int]$_.ProcessId)) -and (
            ($_.Name -match '^kicad-cli') -or ($_.Name -match '^(cargo|rustc)\.exe$') -or
            (($_.Name -match '^python') -and ($_.CommandLine -match 'KiCad9\\bin\\python|pcbnew')) -or
            (($_.Name -match '^python') -and ($_.CommandLine -match 'pcb-family\\place|place_snap|\\pipeline\.py')) -or
            ($_.Name -match '^pcbr') -or
            ($_.WorkingSetSize -gt 1GB -and $_.Name -match '^(pcbr|python|rustc|kicad)'))
    }
    $os = Get-CimInstance Win32_OperatingSystem
    $free = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
    $head = [math]::Round($os.FreeVirtualMemory / 1MB, 2)
    # the job's own tree (11-15 22:2x): working set summed over the job's processes, its peak over the samples
    $ws = [math]::Round((($all | Where-Object { $mine.ContainsKey([int]$_.ProcessId) -and [int]$_.ProcessId -ne $PID } | Measure-Object -Property WorkingSetSize -Sum).Sum) / 1MB, 0)
    if ($ws -gt $peak) { $peak = $ws }
    if ($free -lt $minfree) { $minfree = $free }
    if ($free -lt 2.5) { $low++ }
    if ($StopFile -and ($free -lt 2.0 -or $head -lt 3.0) -and -not (Test-Path $StopFile)) {
        Set-Content -Path $StopFile -Encoding ascii -Value ("STOP {0} free={1}GB commit_headroom={2}GB job_parent={3} log={4}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $free, $head, $ParentPid, $Log)
        Add-WLog ("STOPFILE written: free={0}GB headroom={1}GB" -f $free, $head)
    }
    $t = Get-Date -Format 'HH:mm:ss'
    $n++
    if (@($other).Count -gt 0) {
        $k++; if (-not $first) { $first = $t }; $last = $t
        $desc = ($other | ForEach-Object { '{0}:{1}' -f $_.ProcessId, $_.Name } | Sort-Object -Unique) -join ','
        Add-WLog ("{0} free={1}GB headroom={2}GB own_ws={3}MB other={4}" -f $t, $free, $head, $ws, $desc)
    } else {
        Add-WLog ("{0} free={1}GB headroom={2}GB own_ws={3}MB other=none" -f $t, $free, $head, $ws)
    }
    Start-Sleep -Seconds $Step
}
Add-WLog ("MEMORY peak_own_ws={0}MB min_free={1}GB samples_free_below_2.5GB={2}" -f $peak, $minfree, $low)
if ($k -eq 0) { Add-WLog ("ALONE samples={0} end={1}" -f $n, (Get-Date -Format 'HH:mm:ss')) }
else { Add-WLog ("OVERLAP samples={0} of {1} first={2} last={3} end={4}" -f $k, $n, $first, $last, (Get-Date -Format 'HH:mm:ss')) }
