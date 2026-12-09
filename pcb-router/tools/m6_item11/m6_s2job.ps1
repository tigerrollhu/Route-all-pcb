param([Parameter(Mandatory = $true)][string]$Board, [string]$Seed = '0', [Parameter(Mandatory = $true)][string]$Out,
      [string]$Code = 'D:\fuether\pcb-route', [string]$Pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f_lanes.exe',
      [string]$Lanes = '1', [string]$DMult = '1', [string]$S3Time = '240', [switch]$Heavy)
# M6 item 11 step 2 job: the members-first stage (T-M6-1: run,check,apply,judge, then m6_s3_opens) on one board and
# seed with PCBR_GROUPS_LANES=<Lanes> (PCBR_GROUPS_LANES_DMULT=<DMult>). Settings as step 0: S3 240 s, 2 threads,
# PCBR_DEBUG=1, interim roles, PCBR_NECK_FIXED unset, trim off. Code = a tree with router\py and tools.
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$base = 'C:\Users\notin\pcb-route-data\runs\e1_m6_762180c\e1_m6_762180c\m6'
# helper scripts (m6_waitfree.ps1) sit beside this file; as run on 11-15 they sat in the session scratch dir, byte-identical (c7e4fc0)
$sp = $PSScriptRoot
$label = 'module test: members only, own copper; pairs absent; interim layer roles; S0 762180c'
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_TRIM', 'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY', 'PCBR_GROUPS_LANES_DMULT') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = $Seed
if ($Lanes -eq '1') { $env:PCBR_GROUPS_LANES = '1'; $label += '; PCBR_GROUPS_LANES=1' } else { Remove-Item Env:PCBR_GROUPS_LANES -ErrorAction SilentlyContinue }
if ($DMult -ne '1') { $env:PCBR_GROUPS_LANES_DMULT = $DMult; $label += "; PCBR_GROUPS_LANES_DMULT=$DMult" }
if ($S3Time -ne '240') { $label += '; diagnostic: above the pipeline limit' }
if ($Heavy) {
    while ($true) {
        $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 8
        if ($w -match 'CLEAR') { break }
    }
} else {
    while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
}
$bd = (Get-ChildItem (Join-Path $base 'router_dirs') -Directory | Where-Object { $_.Name -like "$Board*" } | Select-Object -First 1).FullName
$esc = Join-Path $base "rows\$Board\escape.routes"
New-Item -ItemType Directory -Force $Out | Out-Null
$p = Start-Process -FilePath $py -ArgumentList @("$Code\tools\m6_t_m6_1.py", $bd, $esc, $Out, '--pcbr', $Pcbr, '--label', "`"$label`"", '--s3-time', $S3Time, '--threads', '2', '--stages', 'run,check,apply,judge') -RedirectStandardOutput "$Out.out" -RedirectStandardError "$Out.err" -WindowStyle Hidden -PassThru
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch {}
$p.WaitForExit()
$rc = $p.ExitCode
$p = Start-Process -FilePath $py -ArgumentList @("$Code\tools\m6_s3_opens.py", $Out, $esc, $bd) -RedirectStandardOutput "${Out}_opens.out" -RedirectStandardError "${Out}_opens.err" -WindowStyle Hidden -PassThru
$null = $p.Handle
$p.WaitForExit()
@{ seed = [int]$Seed; lanes = $Lanes; dmult = $DMult; s3_time = [int]$S3Time; pcbr = $Pcbr; code = $Code; label = $label } | ConvertTo-Json | Set-Content -Path (Join-Path $Out 'seed_arm.json') -Encoding utf8
exit $rc
