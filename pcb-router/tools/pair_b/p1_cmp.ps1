param([string]$Dir, [string[]]$Boards)
# P1 checks per board: (1) <H>_off (P1 exe, VTERM unset) against the flip set's default (m1\flip\<H>_dflt): routes
# without STAT seconds, PAIR lines without seconds= and vt=; (2) the P1 comparison off -> on by p2_cmp.py's tallies,
# plus vt= totals and the pairs whose status changes.
$flip = "C:\Users\notin\pcb-route-data\runs\pair\m1\flip"
$strip = { param($l) $l -replace ' seconds=\S+', '' -replace ' vt=\S+', '' -replace ' rip=\S+', '' }
foreach ($h in $Boards) {
    $ra = Get-Content "$flip\$($h)_dflt.routes" | Where-Object { $_ -notmatch '^STAT seconds' }
    $rb = Get-Content "$Dir\$($h)_off.routes" | Where-Object { $_ -notmatch '^STAT seconds' }
    $pa = Select-String -Path "$flip\$($h)_dflt.txt" -Pattern '^PAIR' | ForEach-Object { & $strip $_.Line }
    $pb = Select-String -Path "$Dir\$($h)_off.txt" -Pattern '^PAIR' | ForEach-Object { & $strip $_.Line }
    "{0} off vs flip default: routes differing {1}, PAIR differing {2}" -f $h, @(Compare-Object $ra $rb).Count, @(Compare-Object $pa $pb).Count
    $vt = @(0, 0, 0)
    Select-String -Path "$Dir\$($h)_on.txt" -Pattern ' vt=(\d+)/(\d+)/(\d+)' | ForEach-Object { for ($i = 0; $i -lt 3; $i++) { $vt[$i] += [int]$_.Matches[0].Groups[$i + 1].Value } }
    "   on: vt made/sites/tried = {0}/{1}/{2}" -f $vt[0], $vt[1], $vt[2]
}
