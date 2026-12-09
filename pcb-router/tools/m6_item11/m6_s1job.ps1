param([Parameter(Mandatory = $true)][string]$Src, [Parameter(Mandatory = $true)][string]$Out, [string]$Seed = '0',
      [string]$Trim = '0', [string]$Code = 'D:\fuether\pcb-route', [switch]$Judge, [switch]$Heavy, [string]$Pcbr = '')
# M6 item 11 step 1 job: groups_first.py --trim-from <Src> <Out> (steps 3-6 on a stored round 0) with
# PCBR_GROUPS_TRIM=<Trim>, then (-Judge) tune_m6.py --own check,apply,judge on <Out>. Code = a tree with router\py and
# tools (a frozen export for measured runs). Settings as step 0: 2 threads, PCBR_DEBUG=1, interim roles, NECK_FIXED unset.
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
# helper scripts (m6_waitfree.ps1) sit beside this file; as run on 11-15 they sat in the session scratch dir, byte-identical (c7e4fc0)
$sp = $PSScriptRoot
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = $Seed
if ($Trim -eq '1') { $env:PCBR_GROUPS_TRIM = '1' } else { Remove-Item Env:PCBR_GROUPS_TRIM -ErrorAction SilentlyContinue }
if ($Heavy) {
    while ($true) {
        $w = & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $sp 'm6_waitfree.ps1') -MaxSec 1800 -Step 30 -MinFreeGB 8
        if ($w -match 'CLEAR') { break }
    }
} else {
    while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
}
New-Item -ItemType Directory -Force $Out | Out-Null
$ga = @("$Code\router\py\groups_first.py", '--trim-from', $Src, $Out, '--threads', '2'); if ($Pcbr) { $ga += @('--pcbr', $Pcbr) }
$p = Start-Process -FilePath $py -ArgumentList $ga -RedirectStandardOutput "$Out\groups_first.log" -RedirectStandardError "$Out\groups_first.err" -WindowStyle Hidden -PassThru
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch {}
$p.WaitForExit()
$rc = $p.ExitCode
if ($rc -eq 0 -and $Judge) {
    $gfj = Get-Content "$Out\groups_first.json" -Raw | ConvertFrom-Json
    $p = Start-Process -FilePath $py -ArgumentList @("$Code\tools\m6_t_m6_1.py", $gfj.board_dir, $gfj.pre, $Out, '--pcbr', $gfj.pcbr, '--stages', 'check,apply,judge') -RedirectStandardOutput "$Out\t_m6_1.out" -RedirectStandardError "$Out\t_m6_1.err" -WindowStyle Hidden -PassThru
    $null = $p.Handle
    try { $p.PriorityClass = 'BelowNormal' } catch {}
    $p.WaitForExit()
    $rc = $p.ExitCode
}
exit $rc

