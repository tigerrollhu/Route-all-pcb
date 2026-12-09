param([string]$Exe, [string]$Out)
# Pair-escape leak arm (director rule 11-15), one process at a time through arm_run.ps1. Needs <Out>\<H>_pert.routes from
# esc_leak.py perturb. Arms, TL 0 (no wall limit, so the output does not depend on the PC's load):
#   hpert: human mode (PCBR_PAIR_ESC unset), perturbed routes - the calibration, read against human mode on human.routes
#   bhum:  ball mode, the board's human.routes as it is
#   bpert: ball mode, perturbed routes
# The third ball arm (empty routes file) is X1's own run (runs\pair\x1\<H>_ball). Boards without array-end pairs (H40,
# H43) have a perturbed file equal to human.routes byte for byte, so hpert and bpert skip them.
$a = "C:\Users\notin\pcb-route-data\runs\pair\dbg_pet0\arm_run.ps1"
$pert = @("H41", "H38", "H42", "H39", "H37")
$all = @("H41", "H38", "H42", "H43", "H39", "H37", "H40")
$j = @(); foreach ($h in $pert) { $j += "$h|$Exe|hpert|" }
& $a -Out $Out -Par 1 -TL 0 -Routes "$Out\{H}_pert.routes" -Jobs $j
$j = @(); foreach ($h in $all) { $j += "$h|$Exe|bhum|PCBR_PAIR_ESC=ball" }
& $a -Out $Out -Par 1 -TL 0 -Jobs $j
$j = @(); foreach ($h in $pert) { $j += "$h|$Exe|bpert|PCBR_PAIR_ESC=ball" }
& $a -Out $Out -Par 1 -TL 0 -Routes "$Out\{H}_pert.routes" -Jobs $j
"leak done"
