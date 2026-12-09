param([string]$Dir, [string[]]$Boards)
# Default flip checks: <Dir>\<H>_dflt against the box pair_bridge, <H>_m1eq (STUBS=0 BRIDGE=0) against the box pair_m1,
# <H>_off3 (all three 0) against <H>_g1ref (3367943's default). Routes without STAT seconds lines; PAIR lines without
# seconds= and the fields some sets lack (open=, stub=, p2=).
$box = "C:\Users\notin\pcb-route-data\runs\box"
$refs = @(
    @("dflt", "$box\m5_afc269d\pair_bridge\bridge\{0}\pair.routes", "$box\m5_afc269d\pair_bridge\bridge\{0}\pair_report.txt"),
    @("m1eq", "$box\m5_e6c06f7\pair_m1\m1\{0}\pair.routes", "$box\m5_e6c06f7\pair_m1\m1\{0}\pair_report.txt"),
    @("off3", "$Dir\{0}_g1ref.routes", "$Dir\{0}_g1ref.txt")
)
$strip = { param($l) $l -replace ' seconds=\S+', '' -replace ' open=\S+', '' -replace ' stub=\S+', '' -replace ' p2=\S+', '' }
foreach ($h in $Boards) {
    foreach ($r in $refs) {
        $tag = $r[0]
        if (-not (Test-Path "$Dir\$($h)_$tag.txt")) { "{0} {1}: missing" -f $h, $tag; continue }
        $ra = Get-Content ($r[1] -f $h) | Where-Object { $_ -notmatch '^STAT seconds' }
        $rb = Get-Content "$Dir\$($h)_$tag.routes" | Where-Object { $_ -notmatch '^STAT seconds' }
        $pa = Select-String -Path ($r[2] -f $h) -Pattern '^PAIR' | ForEach-Object { & $strip $_.Line }
        $pb = Select-String -Path "$Dir\$($h)_$tag.txt" -Pattern '^PAIR' | ForEach-Object { & $strip $_.Line }
        "{0} {1}: routes {2} / {3} lines, differing {4}; PAIR {5} / {6}, differing {7}" -f $h, $tag, $ra.Count, $rb.Count, @(Compare-Object $ra $rb).Count, $pa.Count, $pb.Count, @(Compare-Object $pa $pb).Count
        Compare-Object $pa $pb | Select-Object -First 2 | ForEach-Object { "   " + $_.SideIndicator + " " + $_.InputObject.Substring(0, [Math]::Min(150, $_.InputObject.Length)) }
    }
}
