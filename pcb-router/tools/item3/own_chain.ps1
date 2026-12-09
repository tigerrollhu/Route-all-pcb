# Item 3: our own run's pids for tools\item3\quiet_check.ps1 -Exclude (L19, coordinator 11-17; Q2's rule 2). The start
# process and its launcher chain: parent powershell / pwsh / python / cmd processes only, at most 6 steps; the chain
# stops at the first other process, so the session's own app is not excluded (bp_job.ps1's rule before L19).
# A parent is never created after its child: ParentProcessId can name a process that ended and whose pid was reused
# (this PC has such processes), so a "parent" created after the child stops the chain. Each entry is "pid@created"
# (creation time as FILETIME UTC); quiet_check.ps1 checks it again at every sample. A start process with no creation
# time is given as its plain pid (the live caller) and the chain stops there. It reads only Win32_Process.
param([int]$Start = $PID)
$ErrorActionPreference = "Stop"
function Get-OcProc([int]$p) { Get-CimInstance Win32_Process -Filter "ProcessId=$p" -ErrorAction SilentlyContinue }
function Get-OcTime($w) { if ($w -and $w.CreationDate) { ([datetime]$w.CreationDate).ToFileTimeUtc() } else { $null } }
$w = Get-OcProc $Start
$t = Get-OcTime $w
if ($null -eq $t) { "$Start"; return }
"$Start@$t"
for ($i = 0; $i -lt 6; $i++) {
    $pp = $w.ParentProcessId
    if (-not $pp) { break }
    $pw = Get-OcProc $pp
    if (-not $pw -or $pw.Name -notin @("powershell.exe", "pwsh.exe", "python.exe", "cmd.exe")) { break }
    $pt = Get-OcTime $pw
    if ($null -eq $pt -or $pt -gt $t) { break }   # created after its child: a reused pid, not our launcher
    "$pp@$pt"
    $w = $pw
    $t = $pt
}
