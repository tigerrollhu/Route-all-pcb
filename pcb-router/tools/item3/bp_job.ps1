# Item 3 BUSPLAN: one job, one process, after the quiet check (design\ITEM3_BUILD_BRIEF.md "PC rules"; RUN_RECORDS.md
# rules 1-3 and 6). Used by bp_jobs.py; can be called by hand.
#   powershell -NoProfile -ExecutionPolicy Bypass -File bp_job.ps1 -Out <new dir> -Exe <exe> -ArgsJson '["a","b"]'
#     [-Cwd <dir>] [-EnvJson '{"K":"V"}'] [-Unset 'K1,K2'] [-Label L] [-TimeoutMin 30] [-Exclude <pid,...>]
# - Out must not hold a RUNARGS.txt (a rerun goes to a new folder; nothing is deleted).
# - Quiet check (quiet_check.ps1) before the start, repeated every 30 s until it passes; every check goes to
#   <Out>\FOREIGN.log with System's cores. M6's queue checks by name only (tools\m6_h07\run_h07.ps1); this replaces it.
# - RUNARGS.txt: argument line, working directory, exe and sha256 (and the script's for a python job), env by the
#   prefixes of RUN_RECORDS.md rule 3 plus CARGO_ / RUSTUP_.
# - BLAS / OpenMP threads = 1. The child runs at BelowNormal priority, as M6's jobs. It is never killed: at
#   -TimeoutMin the wait goes on, and EXIT.txt says timeout=1 (the bench timeout of CONSTANTS row 46).
# - EXIT.txt: rc, start, end, wall seconds, timeout flag. stdout / stderr beside it (-StdoutName / -StderrName).
# - Every job waits while D:\fuether\pcb-family\PC_TIMED_SLOT.txt's last line is BUSY for another session (director's
#   rule, 11-16). -Slot heavy|light is recorded only (since the coordinator's ruling of 11-16 14:25 PT a light job waits
#   too).
# - -Class timed (default) | untimed (coordinator's ruling 11-16 14:25 PT): a timed step needs the full quiet check
#   (rule 6, CPU guards included) and re-checks every 10 min (600 s) when it fails; an untimed step needs the memory
#   gates only (quiet_check.ps1 -Class untimed) and re-checks every 120 s. A step is timed if any time it records is
#   read by a line, a cap or a report, or if it runs under a time limit that could cut it short.
param([Parameter(Mandatory = $true)][string]$Out, [Parameter(Mandatory = $true)][string]$Exe,
      [Parameter(Mandatory = $true)][string]$ArgsJson, [string]$Cwd = "", [string]$EnvJson = "{}", [string]$Unset = "",
      [string]$Label = "", [double]$TimeoutMin = 30, [string]$Exclude = "",
      [string]$StdoutName = "stdout.txt", [string]$StderrName = "stderr.txt", [string]$Slot = "heavy",
      [string]$SlotFile = "D:\fuether\pcb-family\PC_TIMED_SLOT.txt", [string]$Class = "timed")
if ($Class -notin @("timed", "untimed")) { throw "-Class timed|untimed" }
$ErrorActionPreference = "Stop"
$here = $PSScriptRoot
if (Test-Path (Join-Path $Out "RUNARGS.txt")) { throw "$Out holds a run; a rerun goes to a new folder" }
New-Item -ItemType Directory -Force $Out | Out-Null
# Windows PowerShell 5.1: ConvertFrom-Json writes a JSON array as ONE object; the pipe through ForEach-Object flattens
# it into a string array (without it, $argv is a one-element array holding the array, and "the first *.py arg" was the
# whole list: 11-16 14:29 PT, the groups jobs stopped at Get-FileHash before RUNARGS.txt, nothing started)
$argv = @((ConvertFrom-Json $ArgsJson) | ForEach-Object { [string]$_ })
$envs = ConvertFrom-Json $EnvJson
foreach ($k in ($Unset -split ",")) { if ($k) { Remove-Item "Env:$k" -ErrorAction SilentlyContinue } }
foreach ($pr in $envs.PSObject.Properties) { Set-Item -Path "Env:$($pr.Name)" -Value ([string]$pr.Value) }
$env:OMP_NUM_THREADS = "1"; $env:OPENBLAS_NUM_THREADS = "1"; $env:MKL_NUM_THREADS = "1"
$env:PYTHONDONTWRITEBYTECODE = "1"
if (-not $Cwd) { $Cwd = $Out }
# our own run: this script and its launcher chain (parent python / powershell processes only; the chain stops at the
# first other process, so the session's own app is not excluded), each "pid@created" from own_chain.ps1: a parent is
# never created after its child, and quiet_check.ps1 checks each entry again at every sample (L19, 11-17)
$own = @(& (Join-Path $here "own_chain.ps1") -Start $PID)
foreach ($x in ($Exclude -split ",")) { if ($x.Trim()) { $own += $x.Trim() } }
$flog = Join-Path $Out "FOREIGN.log"
$waited = 0
while ($true) {
    # the director's PC schedule (11-16): a heavy job waits while the last line of PC_TIMED_SLOT.txt is BUSY for
    # another session (our own BUSY line, written by bp_jobs.py around a timed set, is no reason to wait)
    $last = @(Get-Content -LiteralPath $SlotFile -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -and -not $_.StartsWith("#") }) | Select-Object -Last 1
    if ($last -and $last.StartsWith("BUSY") -and -not $last.Contains("BUSPLAN-builder")) {
        Add-Content -LiteralPath $flog -Value "[$(Get-Date -Format 'yyyy-MM-dd HH:mm:ss zzz')] slot BUSY, waiting: $last" -Encoding utf8
        Start-Sleep -Seconds 60
        $waited += 60
        continue
    }
    & powershell -NoProfile -ExecutionPolicy Bypass -File (Join-Path $here "quiet_check.ps1") -Log $flog -Label "before $Label" -Exclude ($own -join ",") -Class $Class | Out-Null
    if ($LASTEXITCODE -eq 0) { break }
    $nap = if ($Class -eq "timed") { 600 } else { 120 }
    Start-Sleep -Seconds $nap
    $waited += $nap + 5
}
$prefixes = @("PCBR_", "S5U_", "KICAD", "JAVA", "PYTHON", "OMP_", "OPENBLAS_", "RAYON_", "MKL_", "CARGO_", "RUSTUP_")
$envl = Get-ChildItem Env: | Where-Object { $n = $_.Name; ($prefixes | Where-Object { $n.StartsWith($_) }) -or $n.EndsWith("_NUM_THREADS") -or $n -eq "PATH" } | Sort-Object Name
$exeHash = (Get-FileHash -Algorithm SHA256 -LiteralPath $Exe).Hash.ToLower()
$t0 = Get-Date
$rec = @()
$rec += "== job $Label"
$rec += "time $($t0.ToString('yyyy-MM-ddTHH:mm:sszzz'))"
$rec += "quiet_wait_s $waited (FOREIGN.log)"
$rec += "class $Class (timed: full quiet check; untimed: memory gates only)"
$rec += "pc_slot ($Slot) last line: " + (@(Get-Content -LiteralPath $SlotFile -ErrorAction SilentlyContinue | Where-Object { $_.Trim() -and -not $_.StartsWith("#") }) | Select-Object -Last 1)
$rec += "exe $Exe"
$rec += "exe_sha256 $exeHash"
$scr = @($argv | Where-Object { $_ -like "*.py" }) | Select-Object -First 1
if ($scr) {
    $rec += "script $scr"
    $rec += "script_sha256 $((Get-FileHash -Algorithm SHA256 -LiteralPath $scr).Hash.ToLower())"
}
$rec += "cwd $Cwd"
$rec += "argv_json " + (ConvertTo-Json -Compress -InputObject (@($Exe) + $argv))
$rec += "env (design\RUN_RECORDS.md rule 3: by prefix only, plus CARGO_ / RUSTUP_):"
foreach ($e in $envl) { $rec += "  $($e.Name)=$($e.Value)" }
$rec += "unset_by_job $Unset"
$rec += "timeout_min $TimeoutMin (never killed; EXIT.txt timeout=1 when reached)"
Set-Content -LiteralPath (Join-Path $Out "RUNARGS.txt") -Value $rec -Encoding utf8
$q = { param($s) if ($s -match '[\s"]') { '"' + ($s -replace '"', '\"') + '"' } else { $s } }
$argline = ($argv | ForEach-Object { & $q $_ }) -join " "
$p = Start-Process -FilePath $Exe -ArgumentList $argline -WorkingDirectory $Cwd -RedirectStandardOutput (Join-Path $Out $StdoutName) -RedirectStandardError (Join-Path $Out $StderrName) -WindowStyle Hidden -PassThru
$null = $p.Handle
try { $p.PriorityClass = "BelowNormal" } catch {}
Set-Content -LiteralPath (Join-Path $Out "PID.txt") -Value "pid $($p.Id) start $($t0.ToString('s'))" -Encoding utf8
$to = 0
if (-not $p.WaitForExit([int]($TimeoutMin * 60000))) { $to = 1; $p.WaitForExit() }
$t1 = Get-Date
Set-Content -LiteralPath (Join-Path $Out "EXIT.txt") -Value ("rc {0} start {1} end {2} wall_s {3} timeout {4}" -f $p.ExitCode, $t0.ToString('s'), $t1.ToString('s'), [math]::Round(($t1 - $t0).TotalSeconds, 1), $to) -Encoding utf8
exit $p.ExitCode
