param([string]$Exe, [string]$Root, [string]$WaitFor = "")
# C0 for the M5 skew closure (design\TUNE_ROOM_DECISION.md section 1): 7 HT-P boards, two arms, switch off and on back to
# back per board (same PC load), through py\m5_close_run.ps1 (one process at a time). Default arm (the board's
# human.routes; label "assisted: critical nets pre-routed") into <Root>\c0_dflt, `-` arm (empty routes file) into
# <Root>\c0_dash, tags off / on. Then the trace runs (PCBR_PAIR_DEBUG, default arm, switch on) into <Root>\trace.
# $WaitFor: a walls.txt that must end with "done" before the first run (another runner of mine still going).
$run = Join-Path $PSScriptRoot "m5_close_run.ps1"
$empty = "C:\Users\notin\pcb-route-data\runs\pair\t0\empty.routes"
if ($WaitFor) { while (-not ((Test-Path $WaitFor) -and ((Get-Content $WaitFor | Select-Object -Last 1) -eq "done"))) { Start-Sleep -Seconds 30 } }
foreach ($h in "H41", "H42", "H43", "H38", "H39", "H37", "H40") {
    & $run -Out "$Root\c0_dflt" -Jobs @("$h|$Exe|off|", "$h|$Exe|on|PCBR_PAIR_CLOSE=post") -TL 0
    & $run -Out "$Root\c0_dash" -Jobs @("$h|$Exe|off|", "$h|$Exe|on|PCBR_PAIR_CLOSE=post") -TL 0 -Routes $empty
}
& $run -Out "$Root\trace" -Jobs @("H41|$Exe|clk|PCBR_PAIR_CLOSE=post,PCBR_PAIR_DEBUG=PCIe/CLK", "H37|$Exe|mgt|PCBR_PAIR_CLOSE=post,PCBR_PAIR_DEBUG=MGT_") -TL 0
