param([Parameter(Mandatory = $true)][string]$Board, [Parameter(Mandatory = $true)][string]$Out, [string]$Neck = '',
      [string]$Pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_835c240_lencap.exe', [switch]$Heavy, [switch]$Watch)
# M6 item 11 revision 3 step 2, SOLO probe (design\ITEM11_NEXT_FABLE.md step 2; a probe, never a row). One S3 call, as
# C's step 5 made it on seed 0 (R\s5\<H>_s0_lencap\s3_1.log), with PCBR_NECK_FIXED=<Neck> (empty = unset):
#   pcbr_835c240_lencap.exe detail R\s0\<H>_s0\board_s3.pcbr <Out>\s3_1.routes --threads 2 --time-limit 240
#     --pre R\s0\<H>_s0\pre_s3.routes, PCBR_ONLY = R\s0\<H>_s0\only_1.txt, PCBR_LENCAP = R\s5\lencap\<H>.lencap.txt,
#     PCBR_SEED0=0, PCBR_DEBUG=1, PCBR_ROLES=interim (the S3 board is step 0's; roles do not reach S3 here).
# The read is the set-up's `lencap net <id> <name> pre_nm .. solo_nm <nm|-> cap_nm ..` lines (stderr, s3_1.log): which
# listed members have a solo plan. m6_solo_read.py reads them. -Heavy: quiet PC first. -Watch: overlap.txt.
$sp = $PSScriptRoot
$R = 'C:\Users\notin\pcb-route-data\runs\m6'
$s0 = Join-Path $R "s0\${Board}_s0"
$lc = Join-Path $R "s5\lencap\$Board.lencap.txt"
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_TRIM', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_LANES_DMULT',
               'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY', 'PCBR_LENCAP', 'PCBR_RESERVE_ORDER', 'PCBR_TUNE_CLAIM', 'PCBR_GROUPS_ONLY', 'PCBR_SHORTPORT',
               'PCBR_LONGPORT', 'PCBR_BIG', 'PCBR_ATTEMPTS', 'PCBR_NEGFRAC', 'PCBR_MAXITER', 'PCBR_NEGONLY', 'PCBR_BACKSTOP', 'PCBR_WORKSCALE', 'PCBR_HUMAN_REF') {
    Remove-Item "Env:$k" -ErrorAction SilentlyContinue
}
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = '0'
$env:PCBR_ONLY = Join-Path $s0 'only_1.txt'; $env:PCBR_LENCAP = $lc
if ($Neck) { $env:PCBR_NECK_FIXED = $Neck }
foreach ($f in (Join-Path $s0 'board_s3.pcbr'), (Join-Path $s0 'pre_s3.routes'), $env:PCBR_ONLY, $lc, $Pcbr) { if (-not (Test-Path $f)) { throw "missing $f" } }
# quiet rule for this block (coordinator 11-15 22:2x, jobs 18000-18305 only): free >= 4 GB, commit headroom >= 6 GB
$stopf = 'C:\Users\notin\pcb-route-data\runs\m6\queue\STOP_MEMORY.txt'
$w = 'not heavy'
if ($Heavy) {
    while ($true) {
        $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 4 -MinCommitGB 6 -StopFile $stopf
        if ($w -match 'CLEAR') { break }
    }
}
$os0 = Get-CimInstance Win32_OperatingSystem
$mem0 = @{ quiet = "$w"; free_gb = [math]::Round($os0.FreePhysicalMemory / 1MB, 2); commit_headroom_gb = [math]::Round($os0.FreeVirtualMemory / 1MB, 2) }
if (Test-Path (Join-Path $Out 's3_1.routes')) { throw "$Out holds a run; a fresh run goes to a new folder (rule 11-15)" }
New-Item -ItemType Directory -Force $Out | Out-Null
if ($Watch) { $null = Start-Process -FilePath powershell -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $sp 'm6_overlapwatch.ps1'), '-Log', (Join-Path $Out 'overlap.txt'), '-ParentPid', $PID, '-StopFile', $stopf) -WindowStyle Hidden -PassThru }
$t0 = Get-Date
$a = @('detail', (Join-Path $s0 'board_s3.pcbr'), (Join-Path $Out 's3_1.routes'), '--threads', '2', '--time-limit', '240', '--pre', (Join-Path $s0 'pre_s3.routes'))
$p = Start-Process -FilePath $Pcbr -ArgumentList $a -RedirectStandardOutput (Join-Path $Out 's3_1.out') -RedirectStandardError (Join-Path $Out 's3_1.log') -WindowStyle Hidden -PassThru
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch {}
$p.WaitForExit()
[ordered]@{ board = $Board; neck_fixed = $(if ($Neck) { $Neck } else { 'unset' }); pcbr = $Pcbr; pcbr_sha256 = (Get-FileHash $Pcbr).Hash; lencap = $lc;
            lencap_sha256 = (Get-FileHash $lc).Hash; s0 = $s0; only = $env:PCBR_ONLY; rc = $p.ExitCode; start = $t0.ToString('s'); end = (Get-Date).ToString('s'); start_memory = $mem0;
            label = 'module test: members only, own copper; pairs absent; interim layer roles; S0 762180c; SOLO probe, never a row' } |
    ConvertTo-Json | Set-Content -Path (Join-Path $Out 'probe.json') -Encoding utf8
exit $p.ExitCode
