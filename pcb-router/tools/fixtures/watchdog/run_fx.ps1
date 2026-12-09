# FX-WATCHDOG (L21, coordinator 11-17 at the director's word): the heavy-job memory watchdog stops only processes that
# are still ours. Before each stop it checks the process's creation time and command line against the record (the
# root's taken when the watchdog started, each child's when the tree was collected); a process that does not match is
# not stopped and a line names it. A child belongs to the tree only if it was created at or after its parent (a stale
# ParentProcessId can name a pid our tree reused). Expected values in expected.json, written before the code.
#
# Stand-ins only: Get-CimInstance, Stop-Process and Start-Sleep are functions in this session (they shadow the
# cmdlets); the stand-in pids are not multiples of 4, so no real Windows process has them. No real process is read,
# waited on or stopped; the fixture refuses to run if the stand-ins do not shadow the cmdlets.
#
#   powershell -NoProfile -ExecutionPolicy Bypass -File tools\fixtures\watchdog\run_fx.ps1 -Work DIR [-Target <watchdog .ps1>]
#   (default target: tools\heavy_watchdog_v2.ps1 in this tree)                           exit 0 PASS, 1 FAIL
param([string]$Work, [string]$Target)
$ErrorActionPreference = "Stop"
if (-not $Work) { throw "give -Work DIR" }
if (Test-Path -LiteralPath $Work) { throw "exists $Work (give a new -Work)" }
New-Item -ItemType Directory -Force $Work | Out-Null
$fxHere = $PSScriptRoot
if (-not $Target) { $Target = Join-Path (Split-Path (Split-Path $fxHere)) "heavy_watchdog_v2.ps1" }
$exp = Get-Content -LiteralPath (Join-Path $fxHere "expected.json") -Raw -Encoding UTF8 | ConvertFrom-Json

$global:WdList = @()      # what a full Win32_Process listing returns
$global:WdSeq = @{}       # pid -> list of answers to "ProcessId = pid" (one used per query; the last one stays)
$global:WdStopped = New-Object System.Collections.Generic.List[int]
$global:WdMem = @{ FreePhysicalMemory = 1048576; FreeVirtualMemory = 1048576 }   # 1 GB each (KB): below both limits
function global:Start-Sleep { param([int]$Seconds, [int]$Milliseconds) }
function global:Stop-Process {
    [CmdletBinding()] param([int]$Id, [switch]$Force)
    $global:WdStopped.Add($Id)
}
function global:Get-CimInstance {
    [CmdletBinding()] param([Parameter(Position = 0)][string]$ClassName, [string]$Filter)
    if ($ClassName -eq "Win32_OperatingSystem") { return [pscustomobject]$global:WdMem }
    if ($ClassName -eq "Win32_Process") {
        if (-not $Filter) { return $global:WdList }
        if ($Filter -match "ProcessId\s*=\s*(\d+)") {
            $p = [int]$Matches[1]
            if (-not $global:WdSeq.ContainsKey($p)) { return $null }
            $q = @($global:WdSeq[$p])
            if ($q.Count -gt 1) { $global:WdSeq[$p] = @($q[1..($q.Count - 1)]) }
            return $q[0]
        }
    }
    throw "FX-WATCHDOG: Get-CimInstance $ClassName $Filter has no stand-in"
}
foreach ($c in @("Get-CimInstance", "Stop-Process", "Start-Sleep")) {
    if ((Get-Command $c).CommandType -ne "Function") { throw "FX-WATCHDOG: $c is not stood in; not run" }
}

$T0 = [datetime]::new(2026, 11, 17, 10, 0, 0)
function New-WdProc([int]$id, [int]$parent, [string]$name, [int]$sec, [string]$cmd) {
    [pscustomobject]@{ ProcessId = $id; ParentProcessId = $parent; Name = $name; CreationDate = $T0.AddSeconds($sec); CommandLine = $cmd }
}
function Set-WdWorld($procs) {
    # every stand-in process: in the listing, and answering its own pid query with itself
    $global:WdList = @($procs)
    $global:WdSeq = @{}
    foreach ($p in $procs) { $global:WdSeq[[int]$p.ProcessId] = @($p) }
    $global:WdStopped.Clear()
}
$root = New-WdProc 501 9 "python.exe" 0 "python job.py --board h01"
$kid = New-WdProc 601 501 "pcbr.exe" 10 "pcbr.exe route h01"
$grand = New-WdProc 701 601 "kicad-cli.exe" 20 "kicad-cli.exe pcb drc h01"
$stale = New-WdProc 801 601 "foreign.exe" 5 "foreign.exe --serve"   # names 601 as parent, created before 601

$results = @()
function Add-WdCase([string]$name, $got, $want) {
    $g = ConvertTo-Json -Compress -Depth 5 -InputObject $got
    $w = ConvertTo-Json -Compress -Depth 5 -InputObject $want
    $script:results += [pscustomobject]@{ Name = $name; Ok = ($g -eq $w); Got = $g; Want = $w }
}
function Invoke-Wd([string]$tag) {
    $log = Join-Path $Work "wd_$tag.log"
    & $Target -RootPid 501 -Log $log -EverySec 1 | Out-Null
    $rc = $LASTEXITCODE
    $lines = @(if (Test-Path -LiteralPath $log) { Get-Content -LiteralPath $log -Encoding UTF8 })
    return @{ rc = $rc; stopped = @($global:WdStopped); lines = $lines }
}
function Test-WdCase([string]$name, [scriptblock]$fn, $want) {
    try { $got = @(& $fn) } catch { $got = "raised: $($_.Exception.Message)" }
    Add-WdCase $name $got $want
}

Test-WdCase "L21 watchdog: a process naming our child as parent but created before it is not stopped" {
    Set-WdWorld @($root, $kid, $grand, $stale)
    $r = Invoke-Wd "stale"
    @($r.rc, $r.stopped)
} $exp."memory low; 801 names 601 as parent but was created before 601: rc 3, stopped 701, 601, 501 (children first), not 801"
Test-WdCase "L21 watchdog: a child whose pid was reused between the listing and the stop is not stopped" {
    Set-WdWorld @($root, $kid, $grand)
    $global:WdSeq[601] = @((New-WdProc 601 9 "other.exe" 50 "other.exe"))   # its pid query now answers another process
    $r = Invoke-Wd "reused"
    @($r.rc, $r.stopped, (@($r.lines | Where-Object { $_ -match "not stopped" -and $_ -match "601" }).Count -gt 0))
} $exp."memory low; at the stop 601's pid is another process (created later, other command line): rc 3, stopped 701 and 501, a line names 601"
Test-WdCase "L21 watchdog: a child whose command line differs at the stop is not stopped" {
    Set-WdWorld @($root, $kid, $grand)
    $global:WdSeq[701] = @((New-WdProc 701 601 "kicad-cli.exe" 20 "kicad-cli.exe sch erc other"))
    $r = Invoke-Wd "cmdline"
    @($r.rc, $r.stopped, (@($r.lines | Where-Object { $_ -match "not stopped" -and $_ -match "701" }).Count -gt 0))
} $exp."memory low; at the stop 701 has the recorded creation time but another command line: rc 3, stopped 601 and 501, a line names 701"
Test-WdCase "L21 watchdog: the root replaced between the check and the stop is not stopped" {
    Set-WdWorld @($root, $kid, $grand)
    $global:WdSeq[501] = @($root, $root, (New-WdProc 501 9 "other.exe" 60 "other.exe"))   # start, loop check, then the stop's check
    $r = Invoke-Wd "rootgone"
    @($r.rc, $r.stopped, (@($r.lines | Where-Object { $_ -match "not stopped" -and $_ -match "501" }).Count -gt 0))
} $exp."memory low; at the stop the root's pid is another process: rc 3, stopped 701 and 601, a line names 501"
Test-WdCase "L21 watchdog: memory fine, the root ends: nothing stopped (control)" {
    Set-WdWorld @($root, $kid, $grand)
    $global:WdMem = @{ FreePhysicalMemory = 16777216; FreeVirtualMemory = 33554432 }
    $global:WdSeq[501] = @($root, $root, $null)
    $r = Invoke-Wd "fine"
    $global:WdMem = @{ FreePhysicalMemory = 1048576; FreeVirtualMemory = 1048576 }
    @($r.rc, $r.stopped.Count)
} $exp."memory fine for one round, then the root ends: rc 0, nothing stopped"
Test-WdCase "L21 watchdog: root not found (control)" {
    Set-WdWorld @($kid)
    $r = Invoke-Wd "noroot"
    @($r.rc, $r.stopped.Count)
} $exp."the root pid is not running: rc 2, nothing stopped"

$bad = @($results | Where-Object { -not $_.Ok })
"target $Target"
foreach ($r in $results) { if ($r.Ok) { "PASS $($r.Name)" } else { "FAIL $($r.Name) (got $($r.Got), want $($r.Want))" } }
"FX-WATCHDOG {0}: {1} cases, {2} failed (work {3})" -f $(if ($bad.Count -eq 0) { "PASS" } else { "FAIL" }), $results.Count, $bad.Count, $Work
if ($bad.Count -eq 0) { exit 0 } else { exit 1 }
