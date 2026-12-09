# heavy_watchdog_v2.ps1 - memory watchdog for ONE heavy process tree of ours (night gate, director 11-17 00:17; v2 for
# L21, coordinator 11-17 at the director's word). v1 (C:\Users\notin\pcb-route-data\tools\heavy_watchdog.ps1) is left
# as it is; this file replaces it for new launches. Fixture: tools\fixtures\watchdog (judge repo).
# Usage (start it right after the heavy job, in the background):
#   powershell -NoProfile -File <this file> -RootPid <pid of our job> -Log <file>
# Every 10 s it reads available memory and commit headroom. If commit headroom < 2 GB or available < 1.5 GB, it stops
# the root process and every descendant (exact PIDs, children first) and logs "stopped by memory watchdog". That is not
# a tool failure; the job is run again later.
# What it stops (v2): only processes that are still ours.
#   - The root's creation time and command line are recorded when the watchdog starts; each loop checks both.
#   - The tree is collected from one process listing: a child belongs to it only if its parent is in the tree and it
#     was created at or after that parent (a stale ParentProcessId can name a pid our tree reused) and after the root.
#     Each member's creation time and command line are recorded then.
#   - Just before each stop, the pid is read again; it is stopped only if its creation time and command line equal the
#     record (the root's from the start). Otherwise it is not stopped and a line names it.
# It ends by itself when the root process ends. Exit codes: 0 root ended normally, 3 tree stopped, 2 bad root.
param(
    [Parameter(Mandatory = $true)][int]$RootPid,
    [Parameter(Mandatory = $true)][string]$Log,
    [double]$MinCommitGB = 2.0,
    [double]$MinAvailGB = 1.5,
    [int]$EverySec = 10
)

function Write-WdLine([string]$text) {
    $line = "{0} {1}" -f (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'), $text
    Add-Content -LiteralPath $Log -Value $line -Encoding UTF8
}

function Get-WdProc([int]$id) {
    Get-CimInstance Win32_Process -Filter ("ProcessId = {0}" -f $id)
}

function Test-WdSame($now, $rec) {
    # the process now behind the pid is the one recorded: same creation time and command line
    return ($null -ne $now) -and ($now.CreationDate -eq $rec.CreationDate) -and ([string]$now.CommandLine -eq [string]$rec.CommandLine)
}

function Get-OurTree($rootRec) {
    # -> the tree's records, in the order found (root first); a child only if created at or after its parent
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, CreationDate, CommandLine, Name)
    $tree = New-Object System.Collections.Generic.List[object]
    $byId = @{}
    $tree.Add($rootRec)
    $byId[[int]$rootRec.ProcessId] = $rootRec
    $grew = $true
    while ($grew) {
        $grew = $false
        foreach ($p in $all) {
            $id = [int]$p.ProcessId
            $pp = [int]$p.ParentProcessId
            if ($byId.ContainsKey($id) -or -not $byId.ContainsKey($pp) -or $id -eq $pp) { continue }
            if ($null -eq $p.CreationDate -or $p.CreationDate -lt $byId[$pp].CreationDate -or $p.CreationDate -lt $rootRec.CreationDate) { continue }
            $tree.Add($p)
            $byId[$id] = $p
            $grew = $true
        }
    }
    return $tree
}

$root = Get-WdProc $RootPid
if (-not $root) { Write-WdLine ("watchdog: root pid {0} not found, nothing watched" -f $RootPid); exit 2 }
$rootRec = $root | Select-Object ProcessId, ParentProcessId, CreationDate, CommandLine, Name
Write-WdLine ("watchdog v2 start: root pid {0} ({1}, created {2:HH:mm:ss}, command line recorded); stop if commit headroom < {3} GB or available < {4} GB" -f $RootPid, $rootRec.Name, $rootRec.CreationDate, $MinCommitGB, $MinAvailGB)

while ($true) {
    $r = Get-WdProc $RootPid
    if (-not (Test-WdSame $r $rootRec)) { Write-WdLine "watchdog end: root ended"; exit 0 }
    $os = Get-CimInstance Win32_OperatingSystem
    $availGB = $os.FreePhysicalMemory / 1MB
    $commitGB = $os.FreeVirtualMemory / 1MB
    if ($commitGB -lt $MinCommitGB -or $availGB -lt $MinAvailGB) {
        $ordered = @(Get-OurTree $rootRec)
        [array]::Reverse($ordered)
        $stopped = @()
        $kept = @()
        foreach ($rec in $ordered) {
            $id = [int]$rec.ProcessId
            $now = Get-WdProc $id
            if (-not (Test-WdSame $now $rec)) {
                $kept += $id
                Write-WdLine ("not stopped: pid {0} is no longer the process recorded ({1}, created {2:yyyy-MM-dd HH:mm:ss.fff}); now: {3}" -f $id, $rec.Name, $rec.CreationDate,
                    $(if ($now) { "{0}, created {1:yyyy-MM-dd HH:mm:ss.fff}, command line {2}" -f $now.Name, $now.CreationDate, $(if ([string]$now.CommandLine -eq [string]$rec.CommandLine) { "the same" } else { "another" }) } else { "not running" }))
                continue
            }
            try { Stop-Process -Id $id -Force -ErrorAction Stop; $stopped += $id } catch { $kept += $id; Write-WdLine ("stop of pid {0} failed: {1}" -f $id, $_.Exception.Message) }
        }
        Write-WdLine ("stopped by memory watchdog: available {0:N2} GB, commit headroom {1:N2} GB; stopped pids {2}; not stopped {3}" -f $availGB, $commitGB, ($stopped -join ','), $(if ($kept) { $kept -join ',' } else { "none" }))
        exit 3
    }
    Start-Sleep -Seconds $EverySec
}
