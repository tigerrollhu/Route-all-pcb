# Item 3 BUSPLAN: read-only quiet check before every run (design\RUN_RECORDS.md rule 6 with its 11-16 addition; the
# coordinator's brief design\ITEM3_BUILD_BRIEF.md "PC rules"). Model: results\EXCL_ASYM_CHECK\quiet_check.ps1.
# Two raw per-process perf samples ~5 s apart; cores = delta(PercentProcessorTime, 100 ns) / delta(Timestamp_Sys100NS).
# Foreign = every process except pid 0, pid 4, this check and the pids of our own run (-Exclude: the launcher chain).
# Gates (all must pass): free memory >= 4 GB; commit headroom >= 6 GB; no single foreign process > 1 core; all foreign
# processes together < 2 cores; System (pid 4) < 2 cores. Appends one block to -Log (FOREIGN.log), System's cores in it.
# Exit 0 = PASS, 1 = FAIL. It kills nothing and changes nothing.
# L19 (coordinator 11-17, Q2's two rules; RUN_RECORDS rule 6 line 3): the block lists every foreign process above 0.5
# core, none left out, and at least the 8 busiest. -Exclude entries are "pid" (a live caller's own pid) or "pid@created"
# (creation time as FILETIME UTC, tools\item3\own_chain.ps1); a pid@created is ours only while that pid's running process
# has that creation time, else (a reused pid, or none runs) it is counted foreign and a line names it.
# -Class untimed (coordinator's ruling 11-16 14:25 PT): rule 6's CPU guards apply to timed steps only; an untimed step
# passes on the memory gates alone (free >= 4 GB, commit headroom >= 6 GB). The CPU numbers are still measured and logged.
param([string]$Log, [string]$Label = "check", [string]$Exclude = "", [string]$Class = "timed")
$ErrorActionPreference = "Stop"
$os = Get-CimInstance Win32_OperatingSystem
$freeGB = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
$headGB = [math]::Round($os.FreeVirtualMemory / 1MB, 2)
# L20 (coordinator 11-17; rule 6 line 2): a process is its IDProcess with its ElapsedTime raw value (its creation time,
# 100 ns), so a perf instance renamed inside the window (python#3 -> python#2) is the same process; one born inside the
# window, or behind a pid reused in it, counts all its CPU time from 0 over the window (as box\quiet.py does)
function Get-QcKey($p) { if ([int]$p.IDProcess -eq 0) { "0|$($p.Name)" } else { "$($p.IDProcess)|$($p.ElapsedTime)" } }
$a = @{}
$tsA = $null
foreach ($p in Get-CimInstance Win32_PerfRawData_PerfProc_Process) {
    $a[(Get-QcKey $p)] = $p
    if ($null -eq $tsA -or [double]$p.Timestamp_Sys100NS -gt $tsA) { $tsA = [double]$p.Timestamp_Sys100NS }
}
Start-Sleep -Seconds 5
$rows = @()
foreach ($p in Get-CimInstance Win32_PerfRawData_PerfProc_Process) {
    $k = Get-QcKey $p
    if ($a.ContainsKey($k)) { $t0 = [double]$a[$k].Timestamp_Sys100NS; $c0 = [double]$a[$k].PercentProcessorTime }
    else { $t0 = $tsA; $c0 = 0.0 }   # born inside the window: all its CPU time is the window's
    if ($null -eq $t0) { continue }
    $dt = [double]$p.Timestamp_Sys100NS - $t0
    if ($dt -le 0) { continue }
    $cores = [math]::Max(0.0, ([double]$p.PercentProcessorTime - $c0) / $dt)
    $rows += [pscustomobject]@{ Name = $p.Name; Pid = [int]$p.IDProcess; Cores = [math]::Round($cores, 3); Raw = $cores }
}
$own = @($PID)
$notOwn = @()
foreach ($tok in @($Exclude -split "[,\s]+" | Where-Object { $_ })) {
    $parts = $tok -split "@"
    $xp = [int]$parts[0]
    if ($parts.Count -lt 2) { $own += $xp; continue }
    $wp = Get-CimInstance Win32_Process -Filter "ProcessId=$xp" -ErrorAction SilentlyContinue
    $wc = if ($wp -and $wp.CreationDate) { [string](([datetime]$wp.CreationDate).ToFileTimeUtc()) } else { "none" }
    if ($wc -eq $parts[1]) { $own += $xp } else { $notOwn += "pid $xp named created $($parts[1]), the running process created $wc" }
}
$sys = ($rows | Where-Object { $_.Pid -eq 4 -and $_.Name -ne "_Total" } | Select-Object -First 1)
$sysCores = if ($sys) { $sys.Cores } else { -1 }
$foreign = $rows | Where-Object { $_.Name -ne "_Total" -and $_.Name -ne "Idle" -and $_.Pid -ne 0 -and $_.Pid -ne 4 -and ($own -notcontains $_.Pid) }
$sum = [math]::Round((($foreign | Measure-Object -Property Cores -Sum).Sum), 3)
$nHalf = @($foreign | Where-Object { $_.Raw -gt 0.5 }).Count
$top = @($foreign | Sort-Object Raw -Descending | Select-Object -First ([math]::Max(8, $nHalf)))
$maxOne = if ($top.Count -gt 0) { $top[0].Cores } else { 0 }
$memOk = ($freeGB -ge 4) -and ($headGB -ge 6)
$cpuOk = ($maxOne -le 1.0) -and ($sum -lt 2.0) -and ($sysCores -lt 2.0) -and ($sysCores -ge 0)
if ($Class -eq "untimed") { $ok = $memOk; $Label = "$Label [untimed: memory gates only; CPU " + $(if ($cpuOk) { "quiet" } else { "not quiet, not applied" }) + "]" }
else { $ok = $memOk -and $cpuOk; $Label = "$Label [timed]" }
$t = Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz"
$exNames = ($own | ForEach-Object { $x = $_; $r = $rows | Where-Object { $_.Pid -eq $x } | Select-Object -First 1; if ($r) { "$($r.Name):$x" } else { "$x" } }) -join ","
$lines = @()
$lines += "[$t] $Label  free_GB=$freeGB commit_headroom_GB=$headGB  System(pid 4)_cores=$sysCores  foreign_sum_cores=$sum max_single=$maxOne over_half=$nHalf (excl. pid 0, pid 4, own: $exNames)  -> " + $(if ($ok) { "PASS" } else { "FAIL" })
foreach ($x in $notOwn) { $lines += "    -Exclude entry not ours (a reused pid, counted foreign): $x" }
foreach ($r in $top) { $lines += ("    {0,-40} pid {1,-7} {2} cores" -f $r.Name, $r.Pid, $r.Cores) }
if ($Log) { Add-Content -LiteralPath $Log -Value $lines -Encoding utf8 }
$lines
if ($ok) { exit 0 } else { exit 1 }
