param([int]$IdleExitSec = 14400)
# M6 job queue: one M6 job at a time (coordinator rule: one light process from M6 at a time). Jobs are files
# runs\m6\queue\<NNNN>_<name>.job holding one PowerShell command; they run in name order, each after every other
# M6 process (command line with runs\m6\) has ended; a finished job is renamed .done (exit code in queue.log).
# Heavy jobs do their own quiet-PC wait inside the command (m6_waitfree.ps1).
$q = 'C:\Users\notin\pcb-route-data\runs\m6\queue'
New-Item -ItemType Directory -Force $q | Out-Null
$log = Join-Path $q 'queue.log'
function Write-QLog([string]$m) { Add-Content -Path $log -Value ((Get-Date -Format 'HH:mm:ss') + ' ' + $m) -Encoding utf8 }
Write-QLog "runner start pid=$PID"
$idle = Get-Date
while ($true) {
    $j = Get-ChildItem $q -Filter '*.job' | Sort-Object Name | Select-Object -First 1
    if (-not $j) {
        if (((Get-Date) - $idle).TotalSeconds -gt $IdleExitSec) { Write-QLog 'idle; runner exits'; exit 0 }
        Start-Sleep -Seconds 15
        continue
    }
    while (Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^(pcbr|python|kicad)') -and ($_.CommandLine -match 'runs\\m6\\(s0|s1|s2|s1dev|s2dev|gf|queue)\\') }) { Start-Sleep -Seconds 15 }
    $cmd = (Get-Content $j.FullName -Raw).Trim()
    Write-QLog "job $($j.Name) start: $cmd"
    $p = Start-Process -FilePath powershell -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $cmd) -WindowStyle Hidden -PassThru
    $null = $p.Handle
    $p.WaitForExit()
    Write-QLog "job $($j.Name) rc=$($p.ExitCode)"
    Rename-Item $j.FullName ($j.Name -replace '\.job$', '.done') -Force
    $idle = Get-Date
}

