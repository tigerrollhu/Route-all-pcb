param([Parameter(Mandatory = $true)][string]$Board, [Parameter(Mandatory = $true)][string]$Out, [string]$Seed = '0',
      [string]$Group = '', [Parameter(Mandatory = $true)][string]$S3Time, [string]$Arm = 'S',
      [string]$Code = 'C:\Users\notin\pcb-route-data\runs\m6\alone\code',
      [string]$Pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f_alone.exe',
      [switch]$Heavy, [switch]$Watch)
# M6 item 11 revision 3 step 1, ALONE (design\ITEM11_NEXT_FABLE.md step 1, judge a87e0e7; spec
# results\M6\ITEM11_STEP1_SPEC.md). One run of the members-first stage, round 0 only, no KiCad:
#   groups_first.py <board_dir> <Out> --pre <escape.routes> --drop-pairs --s3-time <S3Time> --threads 2
#   then tune_m6.py --own <board_dir> <Out> --stages check (`pcbr check`, violations on member copper).
# Settings as step 0 (m6_s0.ps1): S0 762180c board dirs and escapes, 2 threads, PCBR_DEBUG=1, PCBR_SEED0=<Seed>,
# PCBR_NECK_FIXED unset, PCBR_ROLES=interim set explicitly; plus the two fixed settings PCBR_LONGPORT=1, PCBR_BIG=0.
# -Group <id>: PCBR_GROUPS_ONLY=<id> (arm S: S3Time = 240 x the group's members / all members; arm F: 240).
# -Group '' (-Arm replay): the whole stage at 240 s, PCBR_GROUPS_ONLY unset (the 4 replays of step 0's seed 0).
# -Heavy: quiet PC first (m6_waitfree.ps1). -Watch: <Out>\overlap.txt (m6_overlapwatch.ps1, log only).
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$sp = $PSScriptRoot
$base = 'C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6'
$label = 'module test: members only, own copper; pairs absent; interim layer roles; S0 762180c'
if ($Group) {
    $label += '; one group alone; ceiling diagnostic, not a result'
    if ($Arm -eq 'F') { $label += '; above the group''s share of the stage limit' }
} else { $label += '; replay of step 0 (PCBR_LONGPORT=1, PCBR_BIG=0)' }
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_TRIM', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_LANES_DMULT',
               'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY', 'PCBR_LENCAP', 'PCBR_RESERVE_ORDER', 'PCBR_TUNE_CLAIM', 'PCBR_GROUPS_ONLY', 'PCBR_SHORTPORT',
               'PCBR_LONGPORT', 'PCBR_BIG', 'PCBR_ATTEMPTS', 'PCBR_NEGFRAC', 'PCBR_MAXITER', 'PCBR_BACKSTOP', 'PCBR_WORKSCALE', 'PCBR_HUMAN_REF') {
    Remove-Item "Env:$k" -ErrorAction SilentlyContinue
}
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = $Seed
$env:PCBR_LONGPORT = '1'; $env:PCBR_BIG = '0'
if ($Group) { $env:PCBR_GROUPS_ONLY = $Group }
$bd = (Get-ChildItem (Join-Path $base 'router_dirs') -Directory | Where-Object { $_.Name -like "$Board*" } | Select-Object -First 1).FullName
$esc = Join-Path $base "rows\$Board\escape.routes"
if (-not $bd -or -not (Test-Path $esc)) { throw "board dir or escapes missing for $Board" }
# quiet rule for this block (coordinator 11-15 22:2x, jobs 18000-18305 only): free >= 4 GB, commit headroom >= 6 GB,
# no other heavy process (the default elsewhere stays free >= 8 GB)
$stopf = 'C:\Users\notin\pcb-route-data\runs\m6\queue\STOP_MEMORY.txt'
$w = 'not heavy'
if ($Heavy) {
    while ($true) {
        $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 4 -MinCommitGB 6 -StopFile $stopf
        if ($w -match 'CLEAR') { break }
    }
} else {
    while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
}
$os0 = Get-CimInstance Win32_OperatingSystem
$mem0 = @{ quiet = "$w"; free_gb = [math]::Round($os0.FreePhysicalMemory / 1MB, 2); commit_headroom_gb = [math]::Round($os0.FreeVirtualMemory / 1MB, 2) }
if (Test-Path (Join-Path $Out 'groups_first.json')) { throw "$Out holds a run; a fresh run goes to a new folder (rule 11-15)" }
New-Item -ItemType Directory -Force $Out | Out-Null
if ($Watch) { $null = Start-Process -FilePath powershell -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-File', (Join-Path $sp 'm6_overlapwatch.ps1'), '-Log', (Join-Path $Out 'overlap.txt'), '-ParentPid', $PID, '-StopFile', $stopf) -WindowStyle Hidden -PassThru }
$envs = @{}
foreach ($k in 'PCBR_DEBUG', 'PCBR_ROLES', 'PCBR_SEED0', 'PCBR_LONGPORT', 'PCBR_BIG', 'PCBR_GROUPS_ONLY', 'PCBR_NECK_FIXED') { $envs[$k] = [Environment]::GetEnvironmentVariable($k) }
@{ board = $Board; seed = [int]$Seed; group = $Group; arm = $Arm; s3_time = $S3Time; pcbr = $Pcbr; code = $Code; label = $label; env = $envs;
   board_dir = $bd; escapes = $esc; start = (Get-Date -Format 'yyyy-MM-dd HH:mm:ss'); start_memory = $mem0 } | ConvertTo-Json | Set-Content -Path (Join-Path $Out 'seed_arm.json') -Encoding utf8
function Invoke-M6Py([string[]]$a, [string]$stem) {
    $p = Start-Process -FilePath $py -ArgumentList $a -RedirectStandardOutput "$stem.out" -RedirectStandardError "$stem.err" -WindowStyle Hidden -PassThru
    $null = $p.Handle
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    $p.WaitForExit()
    return $p.ExitCode
}
$rc = Invoke-M6Py @("$Code\router\py\groups_first.py", $bd, $Out, '--pre', $esc, '--pcbr', $Pcbr, '--drop-pairs', '--s3-time', $S3Time,
                    '--threads', '2', '--label', "`"$label`"") "$Out\groups_first"
if ($rc -ne 0) { exit $rc }
$rc = Invoke-M6Py @("$Code\router\py\tune_m6.py", '--own', $bd, $Out, '--stages', 'check') "$Out\check"
exit $rc
