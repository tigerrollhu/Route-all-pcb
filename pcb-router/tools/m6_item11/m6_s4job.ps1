param([Parameter(Mandatory = $true)][string]$Src, [Parameter(Mandatory = $true)][string]$Out, [string]$Seed = '0',
      [string]$Policy = 'drop', [string]$Order = 'deficit', [string]$Claim = '0', [string]$Rounds = '3',
      [string]$Code = 'C:\Users\notin\pcb-route-data\runs\m6\s4\code', [string]$Pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f_s4.exe',
      [switch]$Heavy, [switch]$NoJudge, [switch]$Watch)
# M6 item 11 step 4 job (design\ITEM11_DECISION.md step 4): on a step-1 trim-on round 0 (<Src> = runs\m6\s1\<H>_s<k>_trim),
#   groups_first.py --s4-from <Src> <Out> --rounds <Rounds> [--open-policy complete]
# with PCBR_GROUPS_TRIM=1 (the trim stays; the rounds' T-guard uses its C), PCBR_RESERVE_ORDER=<Order>,
# PCBR_TUNE_CLAIM=<Claim>; then the judge (tune_m6.py --own via m6_t_m6_1.py: pcbr check, KiCad) on round 0
# (own_row_r0.json) and, if a band round was kept, on the best round r<k>_tuned.routes (own_row_best.json).
# Settings as steps 0-2: 2 threads, PCBR_DEBUG=1, interim roles, PCBR_NECK_FIXED unset, PCBR_SEED0=<Seed>, S3 and S4
# limits from the round 0 (240 s, 300 s). Code = a frozen tree with router\py and tools. -Heavy (H07): quiet PC first.
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$sp = $PSScriptRoot
$label = 'module test: members only, own copper; pairs absent; interim layer roles; S0 762180c'
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_LANES_DMULT', 'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY', 'PCBR_LENCAP', 'PCBR_RESERVE_ORDER', 'PCBR_TUNE_CLAIM') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = $Seed; $env:PCBR_GROUPS_TRIM = '1'
$label += '; step 1 trim-on routes (PCBR_GROUPS_TRIM=1)'
if ($Policy -eq 'complete') { $label += '; --open-policy complete' }
if ($Order -eq 'group') { $env:PCBR_RESERVE_ORDER = 'group'; $label += '; PCBR_RESERVE_ORDER=group' }
if ($Claim -eq '1') { $env:PCBR_TUNE_CLAIM = '1'; $label += '; PCBR_TUNE_CLAIM=1 (--short)' }
$label += "; band rounds $Rounds"
if ($Heavy) {
    while ($true) {
        $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 8
        if ($w -match 'CLEAR') { break }
    }
} else {
    while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
}
if (Test-Path (Join-Path $Out 'groups_first.json')) { throw "$Out holds a run; a fresh run goes to a new folder (rule 11-15)" }
New-Item -ItemType Directory -Force $Out | Out-Null
# -Watch (11-15, log only): <Out>\overlap.txt samples other heavy processes every 30 s while this job runs
if ($Watch) { $null = Start-Process -FilePath powershell -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $sp 'm6_overlapwatch.ps1'), '-Log', (Join-Path $Out 'overlap.txt'), '-ParentPid', $PID) -WindowStyle Hidden -PassThru }
function Invoke-M6Py([string[]]$a, [string]$stem) {
    $p = Start-Process -FilePath $py -ArgumentList $a -RedirectStandardOutput "$stem.out" -RedirectStandardError "$stem.err" -WindowStyle Hidden -PassThru
    $null = $p.Handle
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    $p.WaitForExit()
    return $p.ExitCode
}
$ga = @("$Code\router\py\groups_first.py", '--s4-from', $Src, $Out, '--threads', '2', '--rounds', $Rounds, '--pcbr', $Pcbr)
if ($Policy -eq 'complete') { $ga += @('--open-policy', 'complete') }
$rc = Invoke-M6Py $ga "$Out\groups_first"
@{ seed = [int]$Seed; src = $Src; policy = $Policy; order = $Order; claim = $Claim; rounds = [int]$Rounds; pcbr = $Pcbr; code = $Code; label = $label; groups_first_rc = $rc } | ConvertTo-Json | Set-Content -Path (Join-Path $Out 'seed_arm.json') -Encoding utf8
if ($rc -ne 0 -or $NoJudge) { exit $rc }
$gfj = Get-Content "$Out\groups_first.json" -Raw | ConvertFrom-Json
$rc = Invoke-M6Py @("$Code\tools\m6_t_m6_1.py", $gfj.board_dir, $gfj.pre, $Out, '--pcbr', $Pcbr, '--stages', 'check,apply,judge') "$Out\t_m6_1"
if ($rc -ne 0) { exit $rc }
Copy-Item "$Out\own_row.json" "$Out\own_row_r0.json" -Force
$best = 0
if (Test-Path "$Out\rounds.json") { $best = [int](Get-Content "$Out\rounds.json" -Raw | ConvertFrom-Json).best_round }
if ($best -gt 0) {
    $rc = Invoke-M6Py @("$Code\router\py\tune_m6.py", '--own', $gfj.board_dir, $Out, '--routes', "r${best}_tuned.routes", '--stages', 'check,apply,judge') "$Out\judge_best"
    if ($rc -ne 0) { exit $rc }
}
Copy-Item "$Out\own_row.json" "$Out\own_row_best.json" -Force
exit 0
