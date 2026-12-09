# FX-QUIETPS (L19, coordinator 11-17, Q2's two rules): tools\item3\quiet_check.ps1 records every foreign process above
# 0.5 core, none left out (it kept the 8 busiest); our own pids are guarded against a reused pid by creation time
# (-Exclude "pid@created", checked at the sample; tools\item3\own_chain.ps1 builds the launcher chain with a parent never
# created after its child; bp_job.ps1 takes its -Exclude from own_chain.ps1). Expected values in expected.json, written
# before the code. Stand-ins for Get-CimInstance and Start-Sleep (functions shadow the cmdlets in this session): no
# process is read, waited on or changed.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\fixtures\quietps\run_fx.ps1 -Work DIR   exit 0 PASS, 1 FAIL
param([string]$Work)
$ErrorActionPreference = "Stop"
if (-not $Work) { throw "give -Work DIR" }
if (Test-Path -LiteralPath $Work) { throw "exists $Work (give a new -Work)" }
New-Item -ItemType Directory -Force $Work | Out-Null
$fxHere = $PSScriptRoot
$item3 = Join-Path (Split-Path (Split-Path $fxHere)) "item3"
$exp = Get-Content -LiteralPath (Join-Path $fxHere "expected.json") -Raw -Encoding UTF8 | ConvertFrom-Json

$global:FxPerf = @(@(), @())
$global:FxN = 0
$global:FxProc = @{}
function global:Start-Sleep { param([int]$Seconds, [int]$Milliseconds) }
function global:Get-CimInstance {
    [CmdletBinding()] param([Parameter(Position = 0)][string]$ClassName, [string]$Filter)
    if ($ClassName -eq "Win32_OperatingSystem") { return [pscustomobject]@{ FreePhysicalMemory = 16777216; FreeVirtualMemory = 33554432 } }
    if ($ClassName -eq "Win32_PerfRawData_PerfProc_Process") {
        $i = [math]::Min($global:FxN, 1)
        $global:FxN++
        return $global:FxPerf[$i]
    }
    if ($ClassName -eq "Win32_Process") {
        if ($Filter -match "ProcessId=(\d+)") { $p = [int]$Matches[1]; if ($global:FxProc.ContainsKey($p)) { return $global:FxProc[$p] } }
        return $null
    }
    throw "FX-QUIETPS: Get-CimInstance $ClassName has no stand-in"
}

$T0 = [datetime]::new(2026, 11, 17, 10, 0, 0, [DateTimeKind]::Utc)
function New-FxPerf($procs) {
    # procs: @(@(name, pid, cores), ...) -> the two perf snapshots 5 s apart; System (pid 4) at 1 core, Idle and _Total
    $all = @(@("Idle", 0, 0.0), @("_Total", 0, 0.0), @("System", 4, 1.0)) + $procs
    $a = @(); $b = @()
    foreach ($x in $all) {
        $a += [pscustomobject]@{ Name = $x[0]; IDProcess = $x[1]; PercentProcessorTime = [uint64]100000000; Timestamp_Sys100NS = [uint64]1000000000 }
        $b += [pscustomobject]@{ Name = $x[0]; IDProcess = $x[1]; PercentProcessorTime = [uint64](100000000 + [double]$x[2] * 50000000); Timestamp_Sys100NS = [uint64]1050000000 }
    }
    $global:FxPerf = @(, $a) + @(, $b)
    $global:FxN = 0
}
function New-FxProc([int]$p, [int]$parent, [string]$name, [int]$sec) {
    $global:FxProc[$p] = [pscustomobject]@{ ProcessId = $p; ParentProcessId = $parent; Name = $name; CreationDate = $T0.AddSeconds($sec) }
}
function Get-FxTime([int]$sec) { $T0.AddSeconds($sec).ToFileTimeUtc() }

$results = @()
function Add-FxCase([string]$name, $got, $want) {
    $g = ConvertTo-Json -Compress -Depth 5 -InputObject $got
    $w = ConvertTo-Json -Compress -Depth 5 -InputObject $want
    $script:results += [pscustomobject]@{ Name = $name; Ok = ($g -eq $w); Got = $g; Want = $w }
}
function Invoke-FxQuiet([string]$exclude, [string]$tag) {
    $log = Join-Path $Work "FOREIGN_$tag.log"
    $out = @(& (Join-Path $item3 "quiet_check.ps1") -Log $log -Label "fx $tag" -Exclude $exclude)
    $rc = $LASTEXITCODE
    $listed = @($out | Where-Object { $_ -match '^\s{4}\S.*\spid\s+\d+\s+[\d.]+ cores$' } | ForEach-Object { [int](([regex]::Match($_, 'pid\s+(\d+)')).Groups[1].Value) })
    return @{ rc = $rc; listed = $listed; out = $out }
}
function Test-FxCase([string]$name, [scriptblock]$fn, $want) {
    try { $got = @(& $fn) } catch { $got = "raised: $($_.Exception.Message)" }   # @(): a one-entry list stays a list
    Add-FxCase $name $got $want
}

# Q2 rule 1: every foreign process above 0.5 core is recorded
Test-FxCase "L19 quiet_check: twelve foreign processes above 0.5 core: all twelve listed" {
    New-FxPerf (@(0..11 | ForEach-Object { , @("f$(1000 + $_)", (1000 + $_), 0.55) }) + @(0..2 | ForEach-Object { , @("s$(2000 + $_)", (2000 + $_), 0.1) }))
    $r = Invoke-FxQuiet "" "twelve"
    @($r.rc, $r.listed.Count, ((1000..1011 | Where-Object { $r.listed -notcontains $_ }).Count -eq 0))
} $exp."twelve foreign processes of 0.55 core and three of 0.1: FAIL (rc 1), twelve listed, every one above 0.5 core"
Test-FxCase "L19 quiet_check: three above 0.5 core: the 8 busiest listed" {
    New-FxPerf (@(0..2 | ForEach-Object { , @("f$(1000 + $_)", (1000 + $_), 0.6) }) + @(0..8 | ForEach-Object { , @("s$(1003 + $_)", (1003 + $_), 0.2) }))
    $r = Invoke-FxQuiet "" "three"
    @($r.rc, $r.listed.Count, ((1000..1002 | Where-Object { $r.listed -notcontains $_ }).Count -eq 0))
} $exp."three of 0.6 core and nine of 0.2: FAIL (rc 1), the 8 busiest listed, the three among them"

# Q2 rule 2: an -Exclude entry "pid@created" is ours only while that pid's running process has that creation time
Test-FxCase "L19 quiet_check: -Exclude pid@created of the running process: exempt" {
    New-FxPerf @(, @("python", 3000, 1.5))
    New-FxProc 3000 1 "python.exe" 20
    $r = Invoke-FxQuiet "3000@$(Get-FxTime 20)" "same"
    @($r.rc, ($r.listed -contains 3000))
} $exp."-Exclude 3000@created, the running 3000 created then, 1.5 cores: PASS (rc 0), 3000 not listed"
Test-FxCase "L19 quiet_check: -Exclude pid@created, the pid now another process: foreign" {
    New-FxPerf @(, @("python", 3000, 1.5))
    New-FxProc 3000 1 "python.exe" 90
    $r = Invoke-FxQuiet "3000@$(Get-FxTime 20)" "reused"
    @($r.rc, ($r.listed -contains 3000), (@($r.out | Where-Object { $_ -match 'reused pid' -and $_ -match '3000' }).Count -gt 0))
} $exp."-Exclude 3000@created, the running 3000 created later (a reused pid), 1.5 cores: FAIL (rc 1), 3000 listed, a line names it"
Test-FxCase "L19 quiet_check: -Exclude a plain pid (a live caller's own): exempt" {
    New-FxPerf @(, @("python", 3000, 1.5))
    $r = Invoke-FxQuiet "3000" "plain"
    @($r.rc, ($r.listed -contains 3000))
} $exp."-Exclude 3000 (a plain pid, as bp_jobs.py and kind8 pass their own), 1.5 cores: PASS (rc 0), not listed"

# own_chain.ps1: the launcher chain, a parent never created after its child
Test-FxCase "L19 own_chain: the launcher chain up to the first other process" {
    $global:FxProc = @{}
    New-FxProc 900 800 "powershell.exe" 30; New-FxProc 800 700 "python.exe" 20; New-FxProc 700 600 "cmd.exe" 10; New-FxProc 600 1 "explorer.exe" 0
    @(& (Join-Path $item3 "own_chain.ps1") -Start 900)
} @("900@$(Get-FxTime 30)", "800@$(Get-FxTime 20)", "700@$(Get-FxTime 10)")
Test-FxCase "L19 own_chain: a parent pid whose process was created after the child (a reused pid) stops the chain" {
    $global:FxProc = @{}
    New-FxProc 900 800 "powershell.exe" 30; New-FxProc 800 700 "python.exe" 40; New-FxProc 700 600 "cmd.exe" 10
    @(& (Join-Path $item3 "own_chain.ps1") -Start 900)
} @(, "900@$(Get-FxTime 30)")
Test-FxCase "L19 bp_job: -Exclude comes from own_chain.ps1" {
    $src = Get-Content -LiteralPath (Join-Path $item3 "bp_job.ps1") -Raw -Encoding UTF8
    @($src.Contains("own_chain.ps1"), $src.Contains("ParentProcessId"))
} $exp."bp_job.ps1 takes its -Exclude from own_chain.ps1 and walks no ParentProcessId itself"

# L20 (coordinator 11-17; RUN_RECORDS rule 6 line 2, "the mean over one window of 5 s, per process, from CPU-time
# deltas"): a process is (IDProcess, ElapsedTime raw = its creation time); one born inside the window (or behind a pid
# reused in it) counts all its CPU time from 0 over the window; a renamed perf instance (python#3 -> python#2) is the
# same process
function New-FxPerf2($aRows, $bRows) {
    # rows: @(name, pid, cpu 100 ns, created) per side; System (pid 4) at 1 core in both
    $mk = { param($x, $ts) [pscustomobject]@{ Name = $x[0]; IDProcess = $x[1]; PercentProcessorTime = [uint64]$x[2]; ElapsedTime = [uint64]$x[3]; Timestamp_Sys100NS = [uint64]$ts } }
    $sa = @(& $mk @("System", 4, 100000000, 1000) 1000000000)
    $sb = @(& $mk @("System", 4, 150000000, 1000) 1050000000)
    foreach ($x in $aRows) { $sa += & $mk $x 1000000000 }
    foreach ($x in $bRows) { $sb += & $mk $x 1050000000 }
    $global:FxPerf = @(, $sa) + @(, $sb)
    $global:FxN = 0
}
function Get-FxCores($out, [int]$p) {
    $l = @($out | Where-Object { $_ -match ("\spid\s+{0}\s+" -f $p) })
    if ($l.Count -eq 0) { return "not listed" }
    return ([regex]::Match($l[0], 'pid\s+\d+\s+([\d.\-]+) cores')).Groups[1].Value
}
Test-FxCase "L20 quiet_check: a process born inside the window counts all its CPU time" {
    New-FxPerf2 @() @(, @("newproc", 3300, 60000000, 1500))
    $r = Invoke-FxQuiet "" "born"
    @($r.rc, (Get-FxCores $r.out 3300))
} $exp."3300 only in the second sample, 6 cpu s from 0 over the 5 s window: 1.2 cores, FAIL (rc 1)"
Test-FxCase "L20 quiet_check: a pid reused inside the window (same name, another creation time) is a process born in it" {
    New-FxPerf2 @(, @("worker", 3400, 9000000000, 800)) @(, @("worker", 3400, 60000000, 1600))
    $r = Invoke-FxQuiet "" "reusedwin"
    @($r.rc, (Get-FxCores $r.out 3400))
} $exp."3400 created at 800 in the first sample (900 cpu s), at 1600 in the second (6 cpu s): 1.2 cores, FAIL (rc 1)"
Test-FxCase "L20 quiet_check: a renamed perf instance of the same process is measured by its delta" {
    New-FxPerf2 @(, @("python#3", 3500, 10000000000, 700)) @(, @("python#2", 3500, 10030000000, 700))
    $r = Invoke-FxQuiet "" "renamed"
    @($r.rc, (Get-FxCores $r.out 3500))
} $exp."3500 named python#3 then python#2, the same creation time, 3 cpu s more: 0.6 core, PASS (rc 0)"

$bad = @($results | Where-Object { -not $_.Ok })
foreach ($r in $results) { if ($r.Ok) { "PASS $($r.Name)" } else { "FAIL $($r.Name) (got $($r.Got), want $($r.Want))" } }
"FX-QUIETPS {0}: {1} cases, {2} failed (work {3})" -f $(if ($bad.Count -eq 0) { "PASS" } else { "FAIL" }), $results.Count, $bad.Count, $Work
if ($bad.Count -eq 0) { exit 0 } else { exit 1 }
