# run_c.ps1 (coordinator, 11-16): the HT-35 diagnosis's sign-off check (c) on the PC: G's staged
# C:\Users\notin\pcb-route-data\runs\box\ht35_pcsign_9c73490\run_pcsign.py (= judge box\ht35diag\run_pcsign.py, 32cb64f)
# --step AB on its 6 boards, PC's own KiCad config, the PC's shared KiCad lock. Class 2 (director 11-16 07:4x):
#   - the PC must be quiet before the start: no foreign heavy process and none of ours; otherwise exit 4, nothing started;
#   - memory gate before the start: free physical >= 4 GB and commit headroom >= 6 GB, else exit 5;
#   - while it runs: a memory reading and a foreign-process check every 60 s, logged with times (MEM.log, FOREIGN.log);
#     a foreign process is never touched, only logged (the overlap window goes in the read-out as "overlapped");
#   - RUNARGS.txt before the process starts (design\RUN_RECORDS.md: argv, cwd, exe / script sha256, env by prefix only);
#   - BelowNormal priority; nothing deleted; a run dir that exists is never reused (a rerun gets a new -Name).
# Label: "HT-35 diagnosis (c): PC sign-off of arm I's final routes; HT, interim, KiCad sign-off: pending the HT-35 diagnosis".
#   powershell -NoProfile -File run_c.ps1 [-Name <dir name>]
param([string]$Name = 'c1')
$ErrorActionPreference = 'Stop'
$Root = 'C:\Users\notin\pcb-route-data\runs\pcsign_c_1116'
$Dir = Join-Path $Root $Name
$Py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$Stage = 'C:\Users\notin\pcb-route-data\runs\box\ht35_pcsign_9c73490'
$Script = Join-Path $Stage 'run_pcsign.py'
$Label = "HT-35 diagnosis (c): PC sign-off of arm I's final routes; HT, interim, KiCad sign-off: pending the HT-35 diagnosis"
$HeavyNames = @('python.exe', 'pythonw.exe', 'pcbr.exe', 'cargo.exe', 'rustc.exe', 'kicad.exe', 'kicad-cli.exe', 'pcbnew.exe',
    'java.exe', 'javaw.exe', 'freerouting.exe')
$EnvPrefixes = @('PCBR_', 'S5U_', 'KICAD', 'JAVA', 'PYTHON', 'OMP_', 'OPENBLAS_', 'RAYON_', 'MKL_', 'CARGO_', 'RUSTUP_')

if (Test-Path -LiteralPath $Dir) { Write-Host "exists $Dir"; exit 1 }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
New-Item -ItemType Directory -Path $Dir | Out-Null

function Write-PcsignMemReading {
    param([string]$Tag)
    $os = Get-CimInstance Win32_OperatingSystem
    $freeGb = $os.FreePhysicalMemory / 1MB
    $headGb = $os.FreeVirtualMemory / 1MB
    $gateWord = if ($freeGb -ge 4 -and $headGb -ge 6) { 'START_OK' } elseif ($freeGb -lt 2 -or $headGb -lt 3) { 'STOP' } else { 'NO_START' }
    $memLine = '{0} {1} free_physical_GB {2:N2} commit_headroom_GB {3:N2} gate {4}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'), $Tag, $freeGb, $headGb, $gateWord
    Add-Content -LiteralPath (Join-Path $Dir 'MEM.log') -Value $memLine -Encoding UTF8
    return $gateWord
}

function Get-PcsignTree {
    param([int]$RootPid)
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine)
    $mine = @{}
    if ($RootPid -gt 0) { $mine[$RootPid] = $true }
    $grew = $true
    while ($grew) {
        $grew = $false
        foreach ($q in $all) {
            if (-not $mine.ContainsKey([int]$q.ProcessId) -and $mine.ContainsKey([int]$q.ParentProcessId)) { $mine[[int]$q.ProcessId] = $true; $grew = $true }
        }
    }
    $foreign = @($all | Where-Object { ($HeavyNames -contains $_.Name.ToLower()) -and -not $mine.ContainsKey([int]$_.ProcessId) })
    return , $foreign
}

function Write-PcsignForeign {
    param([string]$Tag, [int]$RootPid)
    $foreign = Get-PcsignTree -RootPid $RootPid
    $t = Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'
    if ($foreign.Count -eq 0) { $txt = "$t $Tag foreign none" }
    else {
        $parts = foreach ($f in $foreign) { $cl = [string]$f.CommandLine; '{0} {1} [{2}]' -f $f.ProcessId, $f.Name, $cl.Substring(0, [Math]::Min(160, $cl.Length)) }
        $txt = "$t $Tag foreign " + ($parts -join ' | ')
    }
    Add-Content -LiteralPath (Join-Path $Dir 'FOREIGN.log') -Value $txt -Encoding UTF8
    return $foreign.Count
}

# 1. quiet check and memory gate
$n0 = Write-PcsignForeign -Tag 'before' -RootPid 0
if ($n0 -ne 0) { Set-Content -LiteralPath (Join-Path $Dir 'EXIT.txt') -Value "not started: PC not quiet ($n0 heavy processes, FOREIGN.log)" -Encoding UTF8; exit 4 }
$gate0 = Write-PcsignMemReading -Tag 'before'
if ($gate0 -ne 'START_OK') { Set-Content -LiteralPath (Join-Path $Dir 'EXIT.txt') -Value "not started: memory gate $gate0 (MEM.log)" -Encoding UTF8; exit 5 }

# 2. run record
$argList = @('-I', $Script, '--step', 'AB')
$envLines = Get-ChildItem Env: | Where-Object {
    $k = $_.Name.ToUpper(); ($k -eq 'PATH') -or $k.EndsWith('_NUM_THREADS') -or (@($EnvPrefixes | Where-Object { $k.StartsWith($_) }).Count -gt 0)
} | Sort-Object Name | ForEach-Object { '  {0}={1}' -f $_.Name, $_.Value }
$rec = @(
    '== process pcsign_c ' + $Name,
    'time ' + (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'),
    'label ' + $Label,
    'exe ' + $Py,
    'exe_sha256 ' + (Get-FileHash -Algorithm SHA256 -LiteralPath $Py).Hash.ToLower(),
    'script ' + $Script,
    'script_sha256 ' + (Get-FileHash -Algorithm SHA256 -LiteralPath $Script).Hash.ToLower(),
    'inputs_tgz_sha256 ' + (Get-FileHash -Algorithm SHA256 -LiteralPath (Join-Path $Stage 'pull\ht35_pcsign_9c73490.tgz')).Hash.ToLower(),
    'cwd ' + $Stage,
    'argv ' + ((@($Py) + $argList) -join ' '),
    'priority BelowNormal (children inherit)',
    'set inside the script: PCBR_ROLES=interim, PYTHONFAULTHANDLER=1; KICAD_CONFIG_HOME not set (PC own config); shared lock runs\.kicad_lock_D',
    'its own output: ' + $Stage + '\out_<UTC>\ (meta.json, SUMMARY.json, A\, B\)',
    'env (design\RUN_RECORDS.md rule 3: by prefix only):'
) + $envLines
Set-Content -LiteralPath (Join-Path $Dir 'RUNARGS.txt') -Value $rec -Encoding UTF8

# 3. start, watch, record the exit
$p = Start-Process -FilePath $Py -ArgumentList $argList -WorkingDirectory $Stage -NoNewWindow -PassThru `
    -RedirectStandardOutput (Join-Path $Dir 'stdout.txt') -RedirectStandardError (Join-Path $Dir 'stderr.txt')
$null = $p.Handle
try { $p.PriorityClass = 'BelowNormal' } catch { Add-Content -LiteralPath (Join-Path $Dir 'MEM.log') -Value "priority not set: $_" -Encoding UTF8 }
Set-Content -LiteralPath (Join-Path $Dir 'PID.txt') -Value ("pid {0} started {1}" -f $p.Id, (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')) -Encoding UTF8
$stopSeen = $false
Start-Sleep -Seconds 5
while (-not $p.HasExited) {
    $gw = Write-PcsignMemReading -Tag 'during'
    if ($gw -eq 'STOP') { $stopSeen = $true }
    $null = Write-PcsignForeign -Tag 'during' -RootPid $p.Id
    for ($i = 0; $i -lt 60 -and -not $p.HasExited; $i++) { Start-Sleep -Seconds 1 }
}
$p.WaitForExit()
$null = Write-PcsignMemReading -Tag 'after'
$endLine = 'rc {0} ended {1}' -f $p.ExitCode, (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')
if ($stopSeen) { $endLine += ' (a STOP memory reading was seen mid-run; MEM.log)' }
Set-Content -LiteralPath (Join-Path $Dir 'EXIT.txt') -Value $endLine -Encoding UTF8
Write-Host $endLine
exit $p.ExitCode
