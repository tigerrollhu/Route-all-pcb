# q2quiet.ps1 (judge repo tools/signoff_retry/q2): the rule 6 quiet check the Q2 driver runs on the PC before every run
# (design\RUN_RECORDS.md rule 6 with the director's 11-16 additions; MERGED.md Q2 2.0.4). Read only.
# A copy of results\EXCL_ASYM_CHECK\quiet_check.ps1 (the model the build brief names), with two changes: the processes
# of our own run are given by -Exclude (the driver and its parent; their descendants too) and left out of the foreign
# set, and the log is the file -Log names.
# Two raw perf samples ~5 s apart; cores = delta(PercentProcessorTime, 100 ns) / delta(Timestamp_Sys100NS). The two
# samples are paired by process, IDProcess with its start time (ElapsedTime's raw value), never by the counter's
# instance name, which shifts (python, python#1, ...) when a process of the same name starts or ends (P2 check P6);
# a process that started between the samples is counted by its own processor time since its start.
# Gates (every one must hold): free memory >= 4 GB; commit headroom >= 6 GB; no single foreign process above 1 core;
# all foreign processes together below 2 cores; System (pid 4) below 2 cores. Exempt: pid 0 and pid 4 only.
# Appends one block to the log (System's cores included). Exit 0 = all gates pass, 1 = a gate fails.
#   powershell -NoProfile -ExecutionPolicy Bypass -File q2quiet.ps1 -Exclude 1234,5678 -Log <out>\FOREIGN.log [-Label x]
# -Sample (P2 check P5; rule 6: the read-out states System's cores during the run): prints one JSON line of raw
# counters, {t_100ns, system_100ns, idle_100ns, ncpu} (System's and Idle's processor time and the timestamp, 100 ns;
# the logical processors), exit 0; the driver takes one at each run's start and end.
#   powershell -NoProfile -ExecutionPolicy Bypass -File q2quiet.ps1 -Sample
# Fixture hook (P2 check P6): -Replay <json> takes the memory figures, the process list and the two perf samples from
# a file ({free_gb, head_gb, procs: [{ProcessId, ParentProcessId[, CreationDate]}], first: [rows], second: [rows]}, rows as
# Win32_PerfRawData_PerfProc_Process) and does not wait; the driver never passes it (P2 check P21 binds its argv).
param([string]$Exclude = "", [string]$Log = "", [string]$Label = "q2 run", [string]$Replay = "", [switch]$Sample)
$ErrorActionPreference = "Stop"
if ($Sample) {
    $sp = @(Get-CimInstance Win32_PerfRawData_PerfProc_Process -Filter "IDProcess = 4 OR Name = 'Idle'")
    $sy = $sp | Where-Object { [int64]$_.IDProcess -eq 4 } | Select-Object -First 1
    $il = $sp | Where-Object { $_.Name -eq "Idle" } | Select-Object -First 1
    if (-not $sy -or -not $il) { "no System or Idle counter"; exit 1 }
    '{"t_100ns": ' + $sy.Timestamp_Sys100NS + ', "system_100ns": ' + $sy.PercentProcessorTime + ', "idle_100ns": ' + $il.PercentProcessorTime + ', "ncpu": ' + [Environment]::ProcessorCount + '}'
    exit 0
}
if (-not $Log) { "-Log is required"; exit 1 }
if ($Replay) {
    $R = Get-Content -Raw -LiteralPath $Replay -Encoding UTF8 | ConvertFrom-Json
    $freeGB = [double]$R.free_gb
    $headGB = [double]$R.head_gb
} else {
    $os = Get-CimInstance Win32_OperatingSystem
    $freeGB = [math]::Round($os.FreePhysicalMemory / 1MB, 2)
    $headGB = [math]::Round($os.FreeVirtualMemory / 1MB, 2)
}
# our own run: the given pids, this check, and every descendant of them
$own = @{}
$own[[int]$PID] = $true
foreach ($x in ($Exclude -split ",")) { if ($x.Trim() -match '^\d+$') { $own[[int]$x.Trim()] = $true } }
$procs = if ($Replay) { $R.procs } else { Get-CimInstance Win32_Process -Property ProcessId, ParentProcessId, CreationDate }
# Part 7 item 5 (P6 check N6; the 11-17 report's line 8): a process is ours by its parent pid only when it was created no
# earlier than that parent. A pid the system gave to a process of ours after the pid's first owner ended must not pull
# in that owner's children. A creation time that cannot be read breaks the link (Part 10 A3; Replay: an ISO 8601 string)
function Get-Q2Created($p) {
    $c = $p.CreationDate
    if ($null -eq $c -or "$c" -eq "") { return $null }
    if ($c -is [datetime]) { return $c.ToUniversalTime() }
    try {
        return [datetime]::Parse("$c", [Globalization.CultureInfo]::InvariantCulture,
                                 [Globalization.DateTimeStyles]::AdjustToUniversal)
    } catch { return $null }
}
$created = @{}
foreach ($p in $procs) { $created[[int]$p.ProcessId] = Get-Q2Created $p }
$grew = $true
while ($grew) {
    $grew = $false
    foreach ($p in $procs) {
        $id = [int]$p.ProcessId
        $par = [int]$p.ParentProcessId
        if (-not $own.ContainsKey($id) -and $own.ContainsKey($par) -and $id -ne 0 -and $id -ne 4) {
            $cc = $created[$id]
            $pc = $created[$par]
            # Part 10 A3 (RULES_GAPS 11-17 20:46): a creation time that cannot be read breaks the link (the process is
            # foreign), as does a child created before its parent
            if ($null -eq $cc -or $null -eq $pc -or $cc -lt $pc) { continue }
            $own[$id] = $true
            $grew = $true
        }
    }
}
function Get-Q2PairKey($p) {
    # pid 0 holds Idle and _Total: those two by name; every other process by its pid and its start time
    if ([int64]$p.IDProcess -eq 0) { return "0|" + $p.Name }
    return "" + $p.IDProcess + "|" + $p.ElapsedTime
}
$first = @{}
$sample1 = if ($Replay) { $R.first } else { Get-CimInstance Win32_PerfRawData_PerfProc_Process }
foreach ($p in $sample1) { $first[(Get-Q2PairKey $p)] = $p }
$t1obj = [double](($sample1 | Where-Object { [int64]$_.IDProcess -eq 4 } | Select-Object -First 1).Timestamp_Object)
if (-not $Replay) { Start-Sleep -Seconds 5 }
$sample2 = if ($Replay) { $R.second } else { Get-CimInstance Win32_PerfRawData_PerfProc_Process }
$rows = @()
foreach ($p in $sample2) {
    $k = Get-Q2PairKey $p
    if ($first.ContainsKey($k)) {
        $q = $first[$k]
        $dt = [double]($p.Timestamp_Sys100NS - $q.Timestamp_Sys100NS)
        if ($dt -le 0) { continue }
        $cores = [double]($p.PercentProcessorTime - $q.PercentProcessorTime) / $dt
    } elseif ([int64]$p.IDProcess -ne 0 -and [double]$p.ElapsedTime -gt $t1obj) {
        # started between the two samples: its processor time since its own start
        $el = ([double]$p.Timestamp_Object - [double]$p.ElapsedTime) / [double]$p.Frequency_Object
        if ($el -le 0) { continue }
        $cores = ([double]$p.PercentProcessorTime / 1e7) / $el
    } else { continue }
    $rows += [pscustomobject]@{ Name = $p.Name; Pid = [int]$p.IDProcess; Cores = [math]::Round($cores, 3) }
}
$sys = ($rows | Where-Object { $_.Pid -eq 4 } | Select-Object -First 1)
$sysCores = if ($sys) { $sys.Cores } else { -1 }
$foreign = $rows | Where-Object { $_.Name -ne "_Total" -and $_.Name -ne "Idle" -and $_.Pid -ne 0 -and $_.Pid -ne 4 -and -not $own.ContainsKey($_.Pid) }
$ownRows = $rows | Where-Object { $own.ContainsKey($_.Pid) }
$sum = [math]::Round((($foreign | Measure-Object -Property Cores -Sum).Sum), 3)
$top = $foreign | Sort-Object Cores -Descending | Select-Object -First 8
$maxOne = if ($top) { $top[0].Cores } else { 0 }
$ok = ($freeGB -ge 4) -and ($headGB -ge 6) -and ($maxOne -le 1.0) -and ($sum -lt 2.0) -and ($sysCores -lt 2.0) -and ($sysCores -ge 0)
$t = Get-Date -Format "yyyy-MM-dd HH:mm:ss zzz"
$lines = @()
$lines += "[$t] $Label  free_GB=$freeGB commit_headroom_GB=$headGB  System(pid 4)_cores=$sysCores  foreign_sum_cores=$sum (excl. pid 0, pid 4 and our own $($own.Count) pids)  max_single=$maxOne  -> " + $(if ($ok) { "PASS" } else { "FAIL" })
foreach ($r in $top) { $lines += ("    {0,-40} pid {1,-7} {2} cores" -f $r.Name, $r.Pid, $r.Cores) }
$lines += ("    own: " + (($ownRows | Sort-Object Pid | ForEach-Object { "{0}:{1}={2}" -f $_.Name, $_.Pid, $_.Cores }) -join ", "))
$logDir = Split-Path -Parent $Log
if ($logDir -and -not (Test-Path -LiteralPath $logDir)) { New-Item -ItemType Directory -Force -Path $logDir | Out-Null }
Add-Content -LiteralPath $Log -Value $lines -Encoding utf8
$lines
if ($ok) { exit 0 } else { exit 1 }
