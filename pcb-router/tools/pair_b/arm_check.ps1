param([string]$Dir, [string[]]$Tags, [string[]]$Boards, [string]$Exe, [string]$BoardSet)
# After an arm (arm_run.ps1): for each <H>_<tag>.routes in $Dir, `pcbr check` on its board (output <H>_<tag>.check,
# stderr .checkerr) and via_contract.py (output .vc); arm_table.py reads both. One process at a time, BelowNormal.
# $BoardSet: the dir holding the <board>_* dirs (the arm's -Boards). Saved as UTF-8 with BOM (the python path).
$py = 'D:\Codex-Managed\05_Environments_虚拟环境\prime-gaps-py312\Scripts\python.exe'
$vc = 'D:\fuether\pcb-route\tools\pair_b\via_contract.py'
foreach ($t in $Tags) {
    foreach ($h in $Boards) {
        $r = "$Dir\$($h)_$t.routes"
        if (-not (Test-Path $r)) { "$h $t missing"; continue }
        $bd = (Get-ChildItem $BoardSet -Directory | Where-Object Name -like "$($h)_*" | Select-Object -First 1).FullName
        $p = Start-Process -FilePath $Exe -ArgumentList @('check', "$bd\board.pcbr", $r) -NoNewWindow -PassThru -RedirectStandardOutput "$Dir\$($h)_$t.check" -RedirectStandardError "$Dir\$($h)_$t.checkerr"
        $null = $p.Handle
        try { $p.PriorityClass = 'BelowNormal' } catch {}
        $p.WaitForExit()
        $q = Start-Process -FilePath $py -ArgumentList @('-I', $vc, "$bd\board.pcbr", $r) -NoNewWindow -PassThru -RedirectStandardOutput "$Dir\$($h)_$t.vc" -RedirectStandardError "$Dir\$($h)_$t.vcerr"
        $null = $q.Handle
        try { $q.PriorityClass = 'BelowNormal' } catch {}
        $q.WaitForExit()
        "$h $t check $($p.ExitCode) vc $($q.ExitCode)"
    }
}
