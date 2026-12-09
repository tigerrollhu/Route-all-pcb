param([string]$Boards = 'H20,H21,H22', [string]$Seeds = '0,1,2,3', [switch]$H07)
# M6 item 11 step 0 (ITEM11_DECISION.md, T-B0): noise band of the members-first stage, off arm.
# Router 4cebf9f exe, PCBR_NECK_FIXED unset, PCBR_SEED0 = 0..3, S3 240 s, 2 threads, PCBR_DEBUG=1, interim roles.
# Driver code frozen at router e8afcb3 py/ (groups_first.py = fcf0919) and judge 98990e1 tools/ in runs\m6\s0\code,
# so later edits of the working tree do not reach these runs. Light jobs one at a time; -H07: heavy, quiet PC each run,
# seeds 0..3 at 240 s, then seed 0 at 480 s ("diagnostic: above the pipeline limit").
$ErrorActionPreference = 'Continue'
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$code = 'C:\Users\notin\pcb-route-data\runs\m6\s0\code'
$base = 'C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6'
$out = 'C:\Users\notin\pcb-route-data\runs\m6\s0'
# helper scripts (m6_waitfree.ps1) sit beside this file; as run on 11-15 they sat in the session scratch dir, byte-identical (c7e4fc0)
$sp = $PSScriptRoot
$pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f.exe'
$label = 'module test: members only, own copper; pairs absent; interim layer roles; S0 762180c'
$log = Join-Path $out ($(if ($H07) { 'm6_s0_h07.log' } else { 'm6_s0.log' }))
function Write-M6Log([string]$m) { Add-Content -Path $log -Value ((Get-Date -Format 'HH:mm:ss') + ' ' + $m) -Encoding utf8 }
function Wait-M6Alone { while (Get-CimInstance Win32_Process | Where-Object { ($_.Name -match '^(pcbr|python|kicad)') -and ($_.CommandLine -match 'runs\\m6\\(s0|s1|s2|s1dev|s2dev|gf|queue)\\') -and ($_.ProcessId -ne $PID) }) { Start-Sleep -Seconds 20 } }
function Invoke-M6Py([string[]]$a, [string]$stem, [bool]$heavy) {
    Wait-M6Alone
    if ($heavy) {
        while ($true) {
            $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 8
            Write-M6Log "quiet wait: $w"
            if ($w -match 'CLEAR') { break }
        }
    } else {
        while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
    }
    $p = Start-Process -FilePath $py -ArgumentList $a -RedirectStandardOutput "$stem.out" -RedirectStandardError "$stem.err" -WindowStyle Hidden -PassThru
    $null = $p.Handle
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    $p.WaitForExit()
    return $p.ExitCode
}
function Get-M6Bd([string]$h) { (Get-ChildItem (Join-Path $base 'router_dirs') -Directory | Where-Object { $_.Name -like "$h*" } | Select-Object -First 1).FullName }
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_TRIM', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'
Write-M6Log "start boards=$Boards seeds=$Seeds h07=$H07"
$runs = @()
if ($H07) {
    foreach ($s in $Seeds.Split(',')) { $runs += , @('H07', $s, '240', "H07_s$s") }
    $runs += , @('H07', '0', '480', 'H07_s0_t480')
} else {
    foreach ($s in $Seeds.Split(',')) { foreach ($h in $Boards.Split(',')) { $runs += , @($h, $s, '240', "${h}_s$s") } }
}
foreach ($r in $runs) {
    $h, $s, $t, $name = $r
    $bd = Get-M6Bd $h
    $esc = Join-Path $base "rows\$h\escape.routes"
    $od = Join-Path $out $name
    $lab = $label
    if ($t -ne '240') { $lab = "$label; diagnostic: above the pipeline limit" }
    $env:PCBR_SEED0 = $s
    # resumable: a finished stage is not run again (groups_first.json = S3/S4 done; t_m6_1.json = judge done)
    Wait-M6Alone
    $stages = $null
    if (-not (Test-Path (Join-Path $od 'groups_first.json'))) { $stages = 'run,check,apply,judge' }
    elseif (-not (Test-Path (Join-Path $od 't_m6_1.json'))) { $stages = 'check,apply,judge' }
    if ($stages) {
        $rc = Invoke-M6Py @("$code\tools\m6_t_m6_1.py", $bd, $esc, $od, '--pcbr', $pcbr, '--label', "`"$lab`"", '--s3-time', $t, '--threads', '2', '--stages', $stages) $od ($H07.IsPresent)
        Write-M6Log "$name seed=$s s3=$t t_m6_1 ($stages) rc=$rc"
    }
    if (-not (Test-Path (Join-Path $od 's3_opens.json'))) {
        $rc = Invoke-M6Py @("$code\tools\m6_s3_opens.py", $od, $esc, $bd) "${od}_opens" $false
        Write-M6Log "$name s3_opens rc=$rc"
    }
    @{ seed = [int]$s; s3_time = [int]$t; pcbr = $pcbr; code = 'router e8afcb3 py (groups_first fcf0919), judge 98990e1 tools'; label = $lab; neck_fixed = 'unset' } | ConvertTo-Json | Set-Content -Path (Join-Path $od 'seed_arm.json') -Encoding utf8
}
Remove-Item Env:PCBR_SEED0 -ErrorAction SilentlyContinue
Write-M6Log 'done'

