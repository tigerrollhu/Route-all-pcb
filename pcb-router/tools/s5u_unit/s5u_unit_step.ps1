# s5u_unit_step.ps1 (D, 11-16): one step of the S5 clock fix's PC unit tests (design\S5_CLOCK_FIX.md section 5), under
# the coordinator's conditions of 11-16 07:08:
#   - one heavy process at a time; cargo -j 4 and --test-threads=4;
#   - memory gate before each step: start only if free physical >= 4 GB and commit headroom >= 6 GB (Win32_OperatingSystem
#     FreePhysicalMemory / FreeVirtualMemory); readings while the process runs (5 s in, then every 60 s); every reading
#     logged with its time in <root>\MEM.log; a STOP reading mid-run lets the process finish, then the step exits 5;
#   - foreign heavy processes (python, pcbr, cargo, rustc, kicad, java, ...) not in this step's process tree are logged
#     with their times in <step>\FOREIGN.log (overlap window); none is touched;
#   - RUNARGS.txt beside the step's logs before the process starts (design\RUN_RECORDS.md: argv, cwd, exe / script
#     sha256, env by prefix only);
#   - BelowNormal priority on the process and its children; nothing is deleted; a step dir that exists is never reused
#     (a rerun gets a new -Name); a cargo target dir is fresh for each copy.
# Label: class 1 (unscored, not time-sensitive).
#   powershell -NoProfile -File s5u_unit_step.ps1 -Step <setup|step1|step2|step3|build_ref|build_new|step4> [-Name <dir name>]
param([Parameter(Mandatory = $true)][string]$Step, [string]$Name = '')
$ErrorActionPreference = 'Stop'
$Root = 'C:\Users\notin\pcb-route-data\runs\s5u_unit_1116'
$Code = 'C:\Users\notin\pcb-route-data\code'
$Git = 'D:\Codex-Managed\03_Runtimes_运行时\PortableGit-2.56.0.2\cmd\git.exe'
$Repo = 'D:\fuether\pcb-route\router_d_s5clock'
$Cargo = Join-Path $env:USERPROFILE '.cargo\bin\cargo.exe'
$Rustc = Join-Path $env:USERPROFILE '.cargo\bin\rustc.exe'
$Py = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$Tar = 'C:\Windows\system32\tar.exe'
$New = '5c38418'
$Ref = '9c73490'
$Cell = 'C:\Users\notin\pcb-route-data\runs\box\h15x_9c73490_pull\h15x_9c73490\B\BI'
$HeavyNames = @('python.exe', 'pythonw.exe', 'pcbr.exe', 'cargo.exe', 'rustc.exe', 'kicad.exe', 'kicad-cli.exe', 'pcbnew.exe',
    'java.exe', 'javaw.exe', 'freerouting.exe')

function Get-S5uMemoryReading {
    param([string]$Tag)
    $os = Get-CimInstance Win32_OperatingSystem
    $freeGb = $os.FreePhysicalMemory / 1MB
    $headGb = $os.FreeVirtualMemory / 1MB
    $gateWord = if ($freeGb -ge 4 -and $headGb -ge 6) { 'START_OK' } elseif ($freeGb -lt 2 -or $headGb -lt 3) { 'STOP' } else { 'NO_START' }
    $memLine = '{0} {1} free_physical_GB {2:N2} commit_headroom_GB {3:N2} gate {4}' -f (Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'), $Tag, $freeGb, $headGb, $gateWord
    Add-Content -LiteralPath (Join-Path $Root 'MEM.log') -Value $memLine -Encoding UTF8
    Write-Host $memLine
    return $gateWord
}

function Get-S5uFileSha {
    param([string]$Path)
    return (Get-FileHash -Algorithm SHA256 -LiteralPath $Path).Hash.ToLower()
}

function Get-S5uTree {
    # this step's process tree: the started process and every descendant (one CIM query)
    param([int]$RootPid)
    $all = @(Get-CimInstance Win32_Process | Select-Object ProcessId, ParentProcessId, Name)
    $mine = @{}
    if ($RootPid -gt 0) { $mine[$RootPid] = $true }
    $grew = $true
    while ($grew) {
        $grew = $false
        foreach ($q in $all) {
            if (-not $mine.ContainsKey([int]$q.ProcessId) -and $mine.ContainsKey([int]$q.ParentProcessId)) { $mine[[int]$q.ProcessId] = $true; $grew = $true }
        }
    }
    return , @($all, $mine)
}

function Write-S5uForeign {
    param([string]$StepDir, [int]$RootPid, [string]$Tag)
    $pair = Get-S5uTree -RootPid $RootPid
    $all = $pair[0]
    $mine = $pair[1]
    $stamp = Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK'
    $foreignLines = @()
    foreach ($q in $all) {
        if ($HeavyNames -contains $q.Name.ToLower() -and -not $mine.ContainsKey([int]$q.ProcessId)) {
            $foreignLines += '{0} {1} foreign {2} pid {3} parent {4}' -f $stamp, $Tag, $q.Name, $q.ProcessId, $q.ParentProcessId
        }
    }
    if ($foreignLines.Count -eq 0) { $foreignLines = @("$stamp $Tag foreign none") }
    Add-Content -LiteralPath (Join-Path $StepDir 'FOREIGN.log') -Value $foreignLines -Encoding UTF8
    # BelowNormal on this step's own children that came up Normal (a venv python.exe is a launcher of a child interpreter)
    foreach ($id in @($mine.Keys)) {
        try { $cp = Get-Process -Id $id -ErrorAction Stop; if ($cp.PriorityClass -eq 'Normal') { $cp.PriorityClass = 'BelowNormal' } } catch { }
    }
}

function Write-S5uRunArgs {
    param([string]$StepDir, [string]$Exe, [string[]]$ArgList, [string]$Cwd, [string]$Script = '', [string]$Title = '')
    $envLines = Get-ChildItem env: | Where-Object {
        $_.Name -match '^(PCBR_|S5U_|KICAD|JAVA|PYTHON|OMP_|OPENBLAS_|RAYON_|MKL_)' -or $_.Name -match '_NUM_THREADS$' -or $_.Name -eq 'PATH'
    } | Sort-Object Name | ForEach-Object { '  {0}={1}' -f $_.Name, $_.Value }
    $rec = @(
        "== process $Title",
        "time $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')",
        'label class 1 (unscored, not time-sensitive): S5 clock fix PC unit tests, design\S5_CLOCK_FIX.md section 5',
        "step $Step",
        "exe $Exe",
        "exe_sha256 $(Get-S5uFileSha $Exe)"
    )
    if ($Script) { $rec += "script $Script"; $rec += "script_sha256 $(Get-S5uFileSha $Script)" }
    $rec += "cwd $Cwd"
    $rec += 'argv_json ' + (ConvertTo-Json -Compress -InputObject (@($Exe) + $ArgList))
    $rec += 'env (design\RUN_RECORDS.md rule 3: by prefix only):'
    $rec += $envLines
    # from 11-16 07:17 (after step 2): CARGO_* / RUSTUP_* / RUSTFLAGS also recorded, since CARGO_TARGET_DIR and
    # CARGO_BUILD_JOBS steer the cargo runs and rule 3's list does not cover them (still by prefix, not the whole env)
    $rec += 'env extra (not in rule 3 list; steer cargo):'
    $rec += @(Get-ChildItem env: | Where-Object { $_.Name -match '^(CARGO_|RUSTUP_|RUSTFLAGS$|RUSTC$)' } | Sort-Object Name |
        ForEach-Object { '  {0}={1}' -f $_.Name, $_.Value })
    Add-Content -LiteralPath (Join-Path $StepDir 'RUNARGS.txt') -Value $rec -Encoding UTF8
}

function Invoke-S5uLoggedProcess {
    param([string]$StepDir, [string]$Exe, [string[]]$ArgList, [string]$Cwd, [string]$Script = '')
    Write-S5uRunArgs -StepDir $StepDir -Exe $Exe -ArgList $ArgList -Cwd $Cwd -Script $Script -Title $Step
    Write-S5uForeign -StepDir $StepDir -RootPid 0 -Tag 'before'
    $proc = Start-Process -FilePath $Exe -ArgumentList $ArgList -WorkingDirectory $Cwd -NoNewWindow -PassThru `
        -RedirectStandardOutput (Join-Path $StepDir 'stdout.txt') -RedirectStandardError (Join-Path $StepDir 'stderr.txt')
    $null = $proc.Handle
    try { $proc.PriorityClass = 'BelowNormal' } catch { }
    Set-Content -LiteralPath (Join-Path $StepDir 'PID.txt') -Value "$($proc.Id) started $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')" -Encoding UTF8
    $script:SawStop = $false
    $waitMs = 5000
    while (-not $proc.WaitForExit($waitMs)) {
        $g = Get-S5uMemoryReading "$Step during pid $($proc.Id)"
        if ($g -eq 'STOP') { $script:SawStop = $true }
        Write-S5uForeign -StepDir $StepDir -RootPid $proc.Id -Tag 'during'
        $waitMs = 60000
    }
    $proc.WaitForExit()
    $exitCode = $proc.ExitCode
    Set-Content -LiteralPath (Join-Path $StepDir 'EXIT.txt') -Value "rc $exitCode ended $(Get-Date -Format 'yyyy-MM-ddTHH:mm:ssK')" -Encoding UTF8
    return $exitCode
}

New-Item -ItemType Directory -Force -Path $Root | Out-Null
New-Item -ItemType Directory -Force -Path $Code | Out-Null
$dirName = if ($Name) { $Name } else { $Step }
$StepPath = Join-Path $Root $dirName
if (Test-Path -LiteralPath $StepPath) { Write-Host "exists $StepPath (a rerun gets a new -Name)"; exit 3 }
New-Item -ItemType Directory -Path $StepPath | Out-Null
$gateAtStart = Get-S5uMemoryReading "$dirName before"
if ($gateAtStart -ne 'START_OK') { Write-Host "memory gate $gateAtStart at the start of ${dirName}: not started"; exit 4 }

# no inherited switch reaches a test, except the ones a step sets itself
foreach ($v in @(Get-ChildItem env: | Where-Object { $_.Name -match '^(PCBR_|S5U_)' })) { Remove-Item -LiteralPath "env:$($v.Name)" }
$env:OMP_NUM_THREADS = '1'
$env:OPENBLAS_NUM_THREADS = '1'
$env:CARGO_BUILD_JOBS = '4'
$script:SawStop = $false

function Get-S5uTarget {
    param([string]$Commit, [bool]$MustBeFresh)
    $t = Join-Path $Code "target_s5u_$Commit"
    if ($MustBeFresh -and (Test-Path -LiteralPath $t)) { Write-Host "target dir $t exists, not fresh"; exit 3 }
    return $t
}

$rc = 99
switch ($Step) {
    'setup' {
        foreach ($c in @($New, $Ref)) {
            $d = Join-Path $Code "s5u_$c"
            if (Test-Path -LiteralPath $d) { Write-Host "exists $d"; exit 3 }
            $tarFile = Join-Path $StepPath "s5u_$c.tar"
            $gitArgs = @('-C', $Repo, 'archive', '--format=tar', '-o', $tarFile, $c)
            Write-S5uRunArgs -StepDir $StepPath -Exe $Git -ArgList $gitArgs -Cwd $StepPath -Title "git archive $c"
            & $Git @gitArgs
            if ($LASTEXITCODE -ne 0) { Write-Host "git archive $c rc $LASTEXITCODE"; exit 1 }
            New-Item -ItemType Directory -Path $d | Out-Null
            $tarArgs = @('-xf', $tarFile, '-C', $d)
            Write-S5uRunArgs -StepDir $StepPath -Exe $Tar -ArgList $tarArgs -Cwd $StepPath -Title "tar $c"
            & $Tar @tarArgs
            if ($LASTEXITCODE -ne 0) { Write-Host "tar $c rc $LASTEXITCODE"; exit 1 }
            $revArgs = @('-C', $Repo, 'rev-parse', $c)
            Write-S5uRunArgs -StepDir $StepPath -Exe $Git -ArgList $revArgs -Cwd $StepPath -Title "git rev-parse $c"
            $full = & $Git @revArgs
            Add-Content -LiteralPath (Join-Path $StepPath 'COPIES.txt') -Value "$c $full -> $d (tar sha256 $(Get-S5uFileSha $tarFile))" -Encoding UTF8
        }
        Write-S5uRunArgs -StepDir $StepPath -Exe $Cargo -ArgList @('-V') -Cwd $StepPath -Title 'cargo -V'
        $cv = & $Cargo -V
        Write-S5uRunArgs -StepDir $StepPath -Exe $Rustc -ArgList @('-vV') -Cwd $StepPath -Title 'rustc -vV'
        $rv = & $Rustc -vV
        Write-S5uRunArgs -StepDir $StepPath -Exe $Py -ArgList @('-I', '-V') -Cwd $StepPath -Title 'python -V'
        $pv = & $Py -I -V
        Set-Content -LiteralPath (Join-Path $StepPath 'TOOLCHAIN.txt') -Value (@($cv) + @($rv) + @($pv)) -Encoding UTF8
        Get-Content -LiteralPath (Join-Path $StepPath 'COPIES.txt') | ForEach-Object { Write-Host $_ }
        Get-Content -LiteralPath (Join-Path $StepPath 'TOOLCHAIN.txt') | ForEach-Object { Write-Host $_ }
        $rc = 0
    }
    'step1' {
        $env:CARGO_TARGET_DIR = Get-S5uTarget -Commit $New -MustBeFresh $true
        $rs = Join-Path $Code "s5u_$New\rs"
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Cargo -Cwd $rs -ArgList @('test', '--release', '--offline', '-j', '4',
            '--manifest-path', (Join-Path $rs 'Cargo.toml'), '--', '--test-threads=4')
    }
    'step2' {
        $env:CARGO_TARGET_DIR = Get-S5uTarget -Commit $New -MustBeFresh $false
        $env:PCBR_CHKUNITS = '1'
        $rs = Join-Path $Code "s5u_$New\rs"
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Cargo -Cwd $rs -ArgList @('test', '--release', '--offline', '-j', '4',
            '--manifest-path', (Join-Path $rs 'Cargo.toml'), 'opt::', '--', '--test-threads=4')
    }
    'step3' {
        $pyScript = Join-Path $Code "s5u_$New\py\test_generators.py"
        $scratch = Join-Path $StepPath 'tmp'
        New-Item -ItemType Directory -Path $scratch | Out-Null
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Py -Cwd $StepPath -Script $pyScript -ArgList @('-I', $pyScript, $scratch)
    }
    'build_ref' {
        $env:CARGO_TARGET_DIR = Get-S5uTarget -Commit $Ref -MustBeFresh $true
        $rs = Join-Path $Code "s5u_$Ref\rs"
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Cargo -Cwd $rs -ArgList @('build', '--release', '--offline', '-j', '4',
            '--manifest-path', (Join-Path $rs 'Cargo.toml'))
    }
    'build_new' {
        $env:CARGO_TARGET_DIR = Get-S5uTarget -Commit $New -MustBeFresh $false
        $rs = Join-Path $Code "s5u_$New\rs"
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Cargo -Cwd $rs -ArgList @('build', '--release', '--offline', '-j', '4',
            '--manifest-path', (Join-Path $rs 'Cargo.toml'))
    }
    'step4' {
        $pyScript = 'D:\fuether\pcb-route\tools\s5u_pc_ident.py'
        $newExe = Join-Path (Get-S5uTarget -Commit $New -MustBeFresh $false) 'release\pcbr.exe'
        $refExe = Join-Path (Get-S5uTarget -Commit $Ref -MustBeFresh $false) 'release\pcbr.exe'
        Set-Content -LiteralPath (Join-Path $StepPath 'EXES.txt') -Value @("new $New $newExe sha256 $(Get-S5uFileSha $newExe)",
            "ref $Ref $refExe sha256 $(Get-S5uFileSha $refExe)") -Encoding UTF8
        $rc = Invoke-S5uLoggedProcess -StepDir $StepPath -Exe $Py -Cwd $StepPath -Script $pyScript -ArgList @('-I', $pyScript,
            '--pcbr', $newExe, '--ref-pcbr', $refExe, '--cell', $Cell, '--route-gate', 'D:\fuether\pcb-route\box\route_gate.py',
            '--out', (Join-Path $StepPath 'ident'), '--time-limit', '217.4')
    }
    default { Write-Host "unknown step $Step"; exit 2 }
}
$null = Get-S5uMemoryReading "$dirName after (rc $rc)"
if ($script:SawStop) { Write-Host "S5U_UNIT $dirName rc $rc MEMORY_STOP_SEEN: no new step"; exit 5 }
Write-Host "S5U_UNIT $dirName rc $rc"
exit $rc
