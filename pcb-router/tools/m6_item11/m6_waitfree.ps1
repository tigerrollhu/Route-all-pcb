param([int]$MaxSec = 560, [int]$Step = 20, [double]$MinFreeGB = 8.0, [double]$MinCommitGB = 0.0, [string]$StopFile = '')
# M6: wait for a quiet PC before a heavy job (coordinator rule 11-15): no other heavy job (KiCad fill / DRC = kicad-cli
# or KiCad python, a multi-threaded `pcbr detail`, cargo / rustc builds, anything over ~1 GB) and free memory >= MinFreeGB.
# One sample every Step seconds; no CPU or load threshold. 11-15: any python running pcb-place (pcb-family\place,
# place_snap, pipeline.py) counts as heavy whatever its interpreter (it was seen only under KiCad's python before).
# 11-15 17:50: any pcbr process counts as heavy, any subcommand (B's `pcbr pair` (pcbr_nf2c) was not seen: only
# detail / opt / route / global were). The job's own pcbr starts after this check, so none is M6's.
# 11-15 22:2x (coordinator, item 11 rev 3 block 18000-18305 only): MinCommitGB = the commit headroom wanted (commit limit
# minus committed = Win32_OperatingSystem FreeVirtualMemory); default 0 = not tested (the default rule is unchanged:
# free >= 8 GB). The block's jobs call it with -MinFreeGB 4 -MinCommitGB 6. The output line carries both values.
# -StopFile (the block's stop rule, director 11-15 ~22:25): while that file exists (m6_overlapwatch.ps1 writes it when
# free memory falls under 2 GB or commit headroom under 3 GB during a job) the check never clears: no new job starts.
$t0 = Get-Date
while ($true) {
    $procs = Get-CimInstance Win32_Process | Where-Object {
        ($_.Name -match '^kicad-cli') -or ($_.Name -match '^(cargo|rustc)\.exe$') -or
        (($_.Name -match '^python') -and ($_.CommandLine -match 'KiCad9\\bin\\python|pcbnew')) -or
        (($_.Name -match '^python') -and ($_.CommandLine -match 'pcb-family\\place|place_snap|\\pipeline\.py')) -or
        ($_.Name -match '^pcbr') -or
        ($_.WorkingSetSize -gt 1GB -and $_.Name -match '^(pcbr|python|rustc|kicad)')
    }
    $os = Get-CimInstance Win32_OperatingSystem
    $free = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
    $head = [math]::Round($os.FreeVirtualMemory / 1MB, 2)
    $names = ($procs | ForEach-Object { $_.Name } | Sort-Object -Unique) -join ','
    $el = [int]((Get-Date) - $t0).TotalSeconds
    $stopped = $StopFile -and (Test-Path $StopFile)
    if ($stopped) { $names = ($names, 'STOPFILE') -join ',' }
    if ((@($procs).Count -eq 0) -and ($free -ge $MinFreeGB) -and ($head -ge $MinCommitGB) -and -not $stopped) {
        "CLEAR after {0}s free={1}GB commit_headroom={2}GB rule=free>={3},headroom>={4} at {5}" -f $el, $free, $head, $MinFreeGB, $MinCommitGB, (Get-Date -Format 'HH:mm:ss')
        exit 0
    }
    if ($el -ge $MaxSec) {
        "BUSY after {0}s free={1}GB commit_headroom={2}GB heavy={3} at {4}" -f $el, $free, $head, $names, (Get-Date -Format 'HH:mm:ss')
        exit 1
    }
    Start-Sleep -Seconds $Step
}
