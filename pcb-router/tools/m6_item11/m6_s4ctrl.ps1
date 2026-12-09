param([Parameter(Mandatory = $true)][string]$Src, [Parameter(Mandatory = $true)][string]$Out, [string]$Seed = '0', [string]$Rounds = '3',
      [string]$Code = 'C:\Users\notin\pcb-route-data\runs\m6\s2\code', [string]$Pcbr = 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f.exe')
# M6 item 11 step 4, off-identity control of the band rounds: the code just before step 4 (runs\m6\s2\code = router
# 0f9ad41 py, the parent state of 06c9de8's groups_first.py; 948d867 lacks 0f9ad41's KEEPOUT fix and stops on H21;
# pcbr_4cebf9f.exe) runs `groups_first.py --rounds-from` on a copy of a step-1 trim-on round 0 (<Src> copied to
# <Out>; --rounds-from writes into the dir it is given), with the settings m6_s4job.ps1 gives the off arm
# (PCBR_GROUPS_TRIM=1, 2 threads, S3 240 s, S4 300 s, PCBR_SEED0, PCBR_DEBUG=1, interim roles). Its round_<k> files
# are then compared with the off arm's (m6_identity.py --files).
$py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
foreach ($k in 'PCBR_NECK_FIXED', 'PCBR_TUNE_DEBUG', 'PCBR_TUNE_DEBUG_NET', 'PCBR_GROUPS_LANES', 'PCBR_GROUPS_LANES_DMULT', 'PCBR_GROUPS_ROUNDS', 'PCBR_ONLY', 'PCBR_LENCAP', 'PCBR_RESERVE_ORDER', 'PCBR_TUNE_CLAIM') { Remove-Item "Env:$k" -ErrorAction SilentlyContinue }
$env:OMP_NUM_THREADS = '1'; $env:OPENBLAS_NUM_THREADS = '1'; $env:MKL_NUM_THREADS = '1'
$env:PCBR_DEBUG = '1'; $env:PCBR_ROLES = 'interim'; $env:PCBR_SEED0 = $Seed; $env:PCBR_GROUPS_TRIM = '1'
while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt 6) { Start-Sleep -Seconds 20 }
if (Test-Path $Out) { throw "$Out exists; a fresh control goes to a new folder" }
Copy-Item $Src $Out -Recurse
$p = Start-Process -FilePath $py -ArgumentList @("$Code\router\py\groups_first.py", '--rounds-from', $Out, '--rounds', $Rounds, '--pcbr', $Pcbr, '--threads', '2', '--s3-time', '240', '--tune-time', '300') -RedirectStandardOutput "$Out\rounds_ctrl.out" -RedirectStandardError "$Out\rounds_ctrl.err" -WindowStyle Hidden -PassThru
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch {}
$p.WaitForExit()
exit $p.ExitCode
