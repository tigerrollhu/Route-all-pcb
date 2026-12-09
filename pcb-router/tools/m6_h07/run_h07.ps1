# run_h07.ps1 (coordinator, 11-16): item 11 step 4's 9 held H07 jobs (runs\m6\queue\19xx_s4_H07_*.hold), one at a time in
# name order (1923, 1933-1935, 1945-1947, then the reruns 1948, 1949), each with the job file's own command unchanged
# (M6's m6_s4job.ps1 in the frozen runs\m6\s4\code tree). M6's queue runner exited idle at 04:15:42 and is not used.
# Class 2 (director 11-16 ~07:50):
#   - before each job: the PC must be quiet (no heavy process outside this wrapper) and free >= 4 GB, headroom >= 6 GB;
#     the first job exits 4 / 5 if not; a later job waits up to 30 min (logged each 60 s), then the chain stops (exit 4/5);
#   - while a job runs: a memory reading and a foreign-process check every 60 s, logged with times (MEM.log, FOREIGN.log);
#     a foreign process is never touched, only logged (the job is then marked "overlapped" in the read-out);
#     a STOP reading (free < 2 GB or headroom < 3 GB) lets the running job finish, then the chain stops (exit 5);
#   - RUNARGS.txt per job before it starts (design\RUN_RECORDS.md: argv, cwd, script sha256, env by prefix only);
#   - BelowNormal priority on the job's shell (its children inherit; m6_s4job.ps1 sets BelowNormal on its python too);
#   - nothing deleted; a finished job's .hold is renamed .done (as M6's runner does) and its rc goes in queue.log;
#     a job whose -Out dir exists is not started (the chain stops, exit 3).
#   powershell -NoProfile -File run_h07.ps1 [-Name <log dir name>]
param([string]$Name = 'h1')
$ErrorActionPreference = 'Stop'
$Root = 'C:\Users\notin\pcb-route-data\runs\h07_s4_1116'
$Dir = Join-Path $Root $Name
$Queue = 'C:\Users\notin\pcb-route-data\runs\m6\queue'
$JobScript = 'C:\Users\notin\pcb-route-data\runs\m6\s4\code\tools\m6_item11\m6_s4job.ps1'
$PsExe = (Get-Command powershell).Source
$HeavyNames = @('python.exe', 'pythonw.exe', 'pcbr.exe', 'cargo.exe', 'rustc.exe', 'kicad.exe', 'kicad-cli.exe', 'pcbnew.exe',
    'java.exe', 'javaw.exe', 'freerouting.exe')
$EnvPrefixes = @('PCBR_', 'S5U_', 'KICAD', 'JAVA', 'PYTHON', 'OMP_', 'OPENBLAS_', 'RAYON_', 'MKL_', 'CARGO_', 'RUSTUP_')

if (Test-Path -LiteralPath $Dir) { Write-Host "exists $Dir"; exit 1 }
New-Item -ItemType Directory -Force -Path $Root | Out-Null
New-Item -ItemType Directory -Path $Dir | Out-Null
$ChainLog = Join-Path $Dir 'CHAIN.log'

function Write-H07Chain {
    param([string]$Msg)
    $line = (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK') + ' ' + $Msg
    Add-Content -LiteralPath $ChainLog -Value $line -Encoding UTF8
    Write-Host $line
}

function Write-H07MemReading {
    param([string]$Tag)
    $os = Get-CimInstance Win32_OperatingSystem
    $freeGb = $os.FreePhysicalMemory / 1MB
    $headGb = $os.FreeVirtualMemory / 1MB
    $gateWord = if ($freeGb -ge 4 -and $headGb -ge 6) { 'START_OK' } elseif ($freeGb -lt 2 -or $headGb -lt 3) { 'STOP' } else { 'NO_START' }
    $memLine = '{0} {1} free_physical_GB {2:N2} commit_headroom_GB {3:N2} gate {4}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'), $Tag, $freeGb, $headGb, $gateWord
    Add-Content -LiteralPath (Join-Path $Dir 'MEM.log') -Value $memLine -Encoding UTF8
    return $gateWord
}

function Get-H07Foreign {
    # heavy processes outside this wrapper's own tree (the wrapper, its job shell and every descendant)
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name, CommandLine)
    $mine = @{}
    $mine[[int]$PID] = $true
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

function Write-H07Foreign {
    param([string]$Tag)
    $foreign = Get-H07Foreign
    $t = Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'
    if ($foreign.Count -eq 0) { $txt = "$t $Tag foreign none" }
    else {
        $parts = foreach ($f in $foreign) { $cl = [string]$f.CommandLine; '{0} {1} [{2}]' -f $f.ProcessId, $f.Name, $cl.Substring(0, [Math]::Min(160, $cl.Length)) }
        $txt = "$t $Tag foreign " + ($parts -join ' | ')
    }
    Add-Content -LiteralPath (Join-Path $Dir 'FOREIGN.log') -Value $txt -Encoding UTF8
    return $foreign.Count
}

$jobs = @(Get-ChildItem -LiteralPath $Queue -Filter '19*_s4_H07_*.hold' | Sort-Object Name)
Write-H07Chain ("chain start pid {0}; {1} jobs: {2}" -f $PID, $jobs.Count, (($jobs | ForEach-Object { $_.Name }) -join ' '))
if ($jobs.Count -ne 9) { Write-H07Chain "expected 9 held H07 jobs, found $($jobs.Count); stop"; exit 2 }
$first = $true
foreach ($j in $jobs) {
    $tag = $j.BaseName
    $cmd = (Get-Content -LiteralPath $j.FullName -Raw).Trim()
    if ($cmd -match "-Out '([^']+)'") { $outDir = $Matches[1] } else { Write-H07Chain "$tag has no -Out; stop"; exit 2 }
    if (Test-Path -LiteralPath $outDir) { Write-H07Chain "$tag -Out exists ($outDir); not started; stop"; exit 3 }
    # gate: quiet and memory
    $waited = 0
    while ($true) {
        $nf = Write-H07Foreign -Tag "$tag before"
        $gw = Write-H07MemReading -Tag "$tag before"
        if ($nf -eq 0 -and $gw -eq 'START_OK') { break }
        if ($gw -eq 'STOP') { Write-H07Chain "$tag memory STOP before start; chain stops"; exit 5 }
        if ($first -or $waited -ge 1800) {
            $why = if ($nf -ne 0) { "not quiet ($nf heavy)" } else { "memory gate $gw" }
            Write-H07Chain "$tag not started: $why after $waited s; chain stops"
            if ($nf -ne 0) { exit 4 } else { exit 5 }
        }
        Start-Sleep -Seconds 60; $waited += 60
    }
    $first = $false
    # run record
    $jd = Join-Path $Dir $tag
    New-Item -ItemType Directory -Path $jd | Out-Null
    $envLines = Get-ChildItem Env: | Where-Object {
        $k = $_.Name.ToUpper(); ($k -eq 'PATH') -or $k.EndsWith('_NUM_THREADS') -or (@($EnvPrefixes | Where-Object { $k.StartsWith($_) }).Count -gt 0)
    } | Sort-Object Name | ForEach-Object { '  {0}={1}' -f $_.Name, $_.Value }
    $rec = @(
        '== process h07 ' + $tag,
        'time ' + (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'),
        'label item 11 step 4, H07 (class 2); module test: members only, own copper; pairs absent; interim layer roles (m6_s4job.ps1 adds its own label to seed_arm.json)',
        'exe ' + $PsExe + ' -NoProfile -ExecutionPolicy Bypass -Command <job command>',
        'job_file ' + $j.FullName,
        'job_command ' + $cmd,
        'job_script ' + $JobScript,
        'job_script_sha256 ' + (Get-FileHash -Algorithm SHA256 -LiteralPath $JobScript).Hash.ToLower(),
        'pcbr_sha256 ' + (Get-FileHash -Algorithm SHA256 -LiteralPath 'C:\Users\notin\pcb-route-data\runs\m6\exe\pcbr_4cebf9f_s4.exe').Hash.ToLower(),
        'cwd ' + $Queue,
        'out ' + $outDir,
        'priority BelowNormal on the job shell (children inherit)',
        'set inside m6_s4job.ps1: OMP/OPENBLAS/MKL_NUM_THREADS=1, PCBR_DEBUG=1, PCBR_ROLES=interim, PCBR_SEED0, PCBR_GROUPS_TRIM=1, PCBR_RESERVE_ORDER / PCBR_TUNE_CLAIM per arm; 10 PCBR_* unset first',
        'env of the wrapper (design\RUN_RECORDS.md rule 3: by prefix only):'
    ) + $envLines
    Set-Content -LiteralPath (Join-Path $jd 'RUNARGS.txt') -Value $rec -Encoding UTF8
    # start and watch
    $p = Start-Process -FilePath $PsExe -ArgumentList @('-NoProfile', '-ExecutionPolicy', 'Bypass', '-Command', $cmd) -WorkingDirectory $Queue `
        -WindowStyle Hidden -PassThru
    $null = $p.Handle
    try { $p.PriorityClass = 'BelowNormal' } catch { Write-H07Chain "$tag priority not set: $_" }
    $t0 = Get-Date
    Write-H07Chain "$tag start pid $($p.Id)"
    $stopSeen = $false; $overlap = $false
    Start-Sleep -Seconds 5
    while (-not $p.HasExited) {
        if ((Write-H07MemReading -Tag "$tag during") -eq 'STOP') { $stopSeen = $true }
        if ((Write-H07Foreign -Tag "$tag during") -gt 0) { $overlap = $true }
        for ($i = 0; $i -lt 60 -and -not $p.HasExited; $i++) { Start-Sleep -Seconds 1 }
    }
    $p.WaitForExit()
    $rc = $p.ExitCode
    $secs = [Math]::Round(((Get-Date) - $t0).TotalSeconds, 1)
    $null = Write-H07MemReading -Tag "$tag after"
    $endLine = '{0} rc {1} ended {2} wall {3} s overlap {4} stop_reading {5}' -f $tag, $rc, (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'), $secs, $(if ($overlap) { 'OVERLAPPED' } else { 'ALONE' }), $stopSeen
    Set-Content -LiteralPath (Join-Path $jd 'EXIT.txt') -Value $endLine -Encoding UTF8
    Write-H07Chain $endLine
    Rename-Item -LiteralPath $j.FullName -NewName ($j.Name -replace '\.hold$', '.done')
    Add-Content -LiteralPath (Join-Path $Queue 'queue.log') -Value ((Get-Date -Format 'HH:mm:ss') + " job $($j.Name) rc=$rc (coordinator run_h07.ps1, $Dir)") -Encoding utf8
    if ($stopSeen) { Write-H07Chain "memory STOP seen during $tag; chain stops"; exit 5 }
}
Write-H07Chain 'DONE all 9 H07 jobs'
exit 0
