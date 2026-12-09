# run_readout.ps1 (coordinator, 11-16): item 11 step 4's H07 addendum read-out (tools\m6_h07\READOUT_PLAN.md). Run only
# after the director hands the PC back. Light, read-only Python, one process at a time:
#   1. h07_readout.py (this dir): identity of the frozen code on the stored H20-H22 read, the reruns against their
#      originals, reads A and B over the 4 boards, the verdict per clean count;
#   2. M6's m6_room_band.py from the frozen tree, unchanged, default boards H20,H21,H22,H07, --json <s4>\room_band.json
#      (a new file: the name M6's m6_fail_reasons.py reads first; stops if it exists);
#   3. M6's m6_h07_limits.py (frozen tree), every H07 run dir;
#   4. M6's m6_fail_reasons.py (frozen tree), --root runs\m6.
# Before step 1: the PC must be quiet (no heavy process) and free >= 4 GB, headroom >= 6 GB; sha256 of every script
# used and of the judge repo's copies is recorded. Nothing is deleted; the out dir must be new.
#   powershell -NoProfile -File run_readout.ps1 [-Name ro1]
param([string]$Name = 'ro1')
$ErrorActionPreference = 'Stop'
$Root = 'C:\Users\notin\pcb-route-data\runs\h07_s4_1116'
$Dir = Join-Path $Root $Name
$Py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$S4 = 'C:\Users\notin\pcb-route-data\runs\m6\s4'
$Frozen = Join-Path $S4 'code\tools\m6_item11'
$Judge = 'D:\fuether\pcb-route\tools\m6_item11'
$Mine = 'D:\fuether\pcb-route\tools\m6_h07\h07_readout.py'
$HeavyNames = @('python.exe', 'pythonw.exe', 'pcbr.exe', 'cargo.exe', 'rustc.exe', 'kicad.exe', 'kicad-cli.exe', 'pcbnew.exe',
    'java.exe', 'javaw.exe', 'freerouting.exe')
$EnvPrefixes = @('PCBR_', 'S5U_', 'KICAD', 'JAVA', 'PYTHON', 'OMP_', 'OPENBLAS_', 'RAYON_', 'MKL_', 'CARGO_', 'RUSTUP_')

if (Test-Path -LiteralPath $Dir) { Write-Host "exists $Dir"; exit 1 }
if (Test-Path -LiteralPath (Join-Path $S4 'room_band.json')) { Write-Host "exists $S4\room_band.json"; exit 1 }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
New-Item -ItemType Directory -Path $Dir | Out-Null
$Log = Join-Path $Dir 'READOUT.log'
function Write-RoLog { param([string]$Msg) $l = (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') + ' ' + $Msg; Add-Content -LiteralPath $Log -Value $l -Encoding UTF8; Write-Host $l }
function Get-RoSha { param([string]$P) if (Test-Path -LiteralPath $P) { return (Get-FileHash -Algorithm SHA256 -LiteralPath $P).Hash.ToLower() } else { return 'absent' } }

# quiet and memory. Director 11-16 ~10:05: pcb-place's review may run a few seconds of JSON reading in one Python (no KiCad,
# no time limit) at the same time; this read has no time limit either, so both may overlap, each noting it. So a python
# process is logged as an overlap, not a stop; any other heavy process (pcbr, KiCad, cargo, rustc, java) stops the read.
function Get-RoOthers {
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine)
    $mine = @{}; $mine[[int]$PID] = $true; $grew = $true
    while ($grew) { $grew = $false; foreach ($q in $all) { if (-not $mine.ContainsKey([int]$q.ProcessId) -and $mine.ContainsKey([int]$q.ParentProcessId)) { $mine[[int]$q.ProcessId] = $true; $grew = $true } } }
    return , @($all | Where-Object { ($HeavyNames -contains $_.Name.ToLower()) -and -not $mine.ContainsKey([int]$_.ProcessId) })
}
function Write-RoOthers {
    param([string]$Tag)
    $o = Get-RoOthers
    $txt = if ($o.Count -eq 0) { 'none' } else { ($o | ForEach-Object { $cl = [string]$_.CommandLine; '{0} {1} [{2}]' -f $_.ProcessId, $_.Name, $cl.Substring(0, [Math]::Min(160, $cl.Length)) }) -join ' | ' }
    $os2 = Get-CimInstance Win32_OperatingSystem
    Write-RoLog ('{0}: other heavy processes: {1}; free {2:N2} GB headroom {3:N2} GB' -f $Tag, $txt, ($os2.FreePhysicalMemory / 1MB), ($os2.FreeVirtualMemory / 1MB))
    if ($o.Count -gt 0) { $script:Overlap = $true }
    return $o
}
$script:Overlap = $false
$o0 = Write-RoOthers -Tag 'before'
$nonPy = @($o0 | Where-Object { $_.Name -notmatch '^pythonw?\.exe$' })
if ($nonPy.Count -ne 0) { Write-RoLog 'not started: a heavy process other than python is running'; exit 4 }
$os = Get-CimInstance Win32_OperatingSystem
$freeGb = $os.FreePhysicalMemory / 1MB; $headGb = $os.FreeVirtualMemory / 1MB
if ($freeGb -lt 4 -or $headGb -lt 6) { Write-RoLog 'not started: memory gate'; exit 5 }

# run record: scripts and hashes (frozen tree against the judge repo copies)
$rec = @('== process h07 step-4 read-out ' + $Name, 'time ' + (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'),
    'label item 11 step 4, H07 addendum read-out (acceptance rules v1); module test: members only, own copper; pairs absent; interim layer roles',
    'exe ' + $Py + ' -I', 'exe_sha256 ' + (Get-RoSha $Py), 'h07_readout.py ' + $Mine + ' sha256 ' + (Get-RoSha $Mine),
    'overlap rule (director 11-16 ~10:05): pcb-place review JSON reading in one Python may overlap; no time limit on either side; each notes the overlap')
foreach ($s in 'm6_room_band.py', 'm6_h07_limits.py', 'm6_fail_reasons.py') {
    $a = Get-RoSha (Join-Path $Frozen $s); $b = Get-RoSha (Join-Path $Judge $s)
    $rec += ('{0}: frozen {1}; judge {2}; {3}' -f $s, $a, $b, $(if ($a -eq $b) { 'equal' } else { 'DIFFER (the frozen copy is the one run)' }))
}
foreach ($s in 'groups_first.py', 'pcbr_io.py') { $rec += ('frozen router\py\{0} sha256 {1}' -f $s, (Get-RoSha (Join-Path $S4 "code\router\py\$s"))) }
$rec += ('tools\m6_seed_band.py frozen sha256 ' + (Get-RoSha (Join-Path $S4 'code\tools\m6_seed_band.py')))
$rec += ('stored room_band_h20_h22.json sha256 ' + (Get-RoSha (Join-Path $S4 'room_band_h20_h22.json')))
$rec += 'env (design\RUN_RECORDS.md rule 3: by prefix only):'
$rec += Get-ChildItem Env: | Where-Object { $k = $_.Name.ToUpper(); ($k -eq 'PATH') -or $k.EndsWith('_NUM_THREADS') -or (@($EnvPrefixes | Where-Object { $k.StartsWith($_) }).Count -gt 0) } |
    Sort-Object Name | ForEach-Object { '  {0}={1}' -f $_.Name, $_.Value }
$steps = @(
    @('1_h07_readout', @('-I', $Mine, '--out', (Join-Path $Dir 'h07'))),
    @('2_room_band', @('-I', (Join-Path $Frozen 'm6_room_band.py'), '--json', (Join-Path $S4 'room_band.json'))),
    @('3_h07_limits', @('-I', (Join-Path $Frozen 'm6_h07_limits.py'))),
    @('4_fail_reasons', @('-I', (Join-Path $Frozen 'm6_fail_reasons.py'), '--root', 'C:\Users\notin\pcb-route-data\runs\m6'))
)
foreach ($st in $steps) { $rec += ('step {0} argv {1} {2}' -f $st[0], $Py, ($st[1] -join ' ')) }
Set-Content -LiteralPath (Join-Path $Dir 'RUNARGS.txt') -Value $rec -Encoding UTF8

# the four steps, one at a time; a failed step stops the rest
foreach ($st in $steps) {
    $tag = $st[0]
    $p = Start-Process -FilePath $Py -ArgumentList $st[1] -WorkingDirectory $Dir -NoNewWindow -PassThru `
        -RedirectStandardOutput (Join-Path $Dir "$tag.txt") -RedirectStandardError (Join-Path $Dir "$tag.err")
    $null = $p.Handle
    $null = Write-RoOthers -Tag "$tag during"
    $p.WaitForExit()
    Write-RoLog ('{0} rc {1}' -f $tag, $p.ExitCode)
    if ($p.ExitCode -ne 0) { Write-RoLog "stop after $tag"; exit 6 }
    $null = Write-RoOthers -Tag "$tag after"
    $osx = Get-CimInstance Win32_OperatingSystem
    if (($osx.FreePhysicalMemory / 1MB) -lt 2 -or ($osx.FreeVirtualMemory / 1MB) -lt 3) { Write-RoLog "memory STOP after $tag; no new step"; exit 5 }
}
$ovl = if ($script:Overlap) { 'OVERLAPPED (a heavy process outside this read was seen; READOUT.log has each one)' } else { 'ALONE (no heavy process outside this read was seen at the checks)' }
Add-Content -LiteralPath (Join-Path $Dir 'RUNARGS.txt') -Value ('overlap ' + $ovl) -Encoding UTF8
Write-RoLog ('DONE read-out steps 1-4; ' + $ovl)
exit 0
