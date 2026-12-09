<#
box\sync.ps1 - the Windows side of the Linux benchmark box (owner: G). ssh / scp with the key
C:\Users\notin\.ssh\cr_vast; every remote command is plain words: bash /root/pcbr/box.sh <sub> <args>.

  -Action login            one ssh round trip (uname, cpus, memory, pids); changes nothing
  -Action push             upload box.sh, install.sh, cleanup.sh; the code package (git archive of
                           -Commit + harness, tools, box, baseline); the boards of -Queues (default
                           q_equiv; comma list of baseline\ or box\ queue names); -Jar adds the
                           Freerouting jar (64.6 MB), -K9 the K9 sources of hard boards, -Refs the
                           Freerouting human-reference caches. Archives the box already has are skipped;
                           files > -PartMB are sent as parts over -Streams parallel scp streams (resumable)
  -Action scripts          upload only box.sh, install.sh, cleanup.sh (so install can start before the push)
  -Action install          start install.sh detached;  -Action install-status  poll it
  -Action build            unpack the pushed data + the last pushed code package, build pcbr detached;
                           -Action build-status  poll it
  -Action start            -Set NAME -Queue q1_pcbworld_test -Workers N [-Threads 4] [-Opts '--layers 2 --timeout 900']
  -Action status | stop | tables   -Set NAME
  -Action fr-start         -Set NAME [-Steps q1,q3] [-Jobs J]   Freerouting queue;  -Action fr-status -Set NAME
  -Action drc-equiv        -Set NAME: drc_equiv.py run on box\q_drc.json (detached);  -Action drc-status -Set NAME
  -Action use              -Tag TAG: code/current and bin/current -> that built tag
  -Action escape-start     -Set NAME -Tag TAG -Jobs J [-Variant strict|a3] [-BoardsRel runs/pcbr_ht/boards]
                           E's M4a escape set (run_escape.py, detached);  -Action escape-status -Set NAME
  -Action kdrc-start       -Set NAME -BoardsRel DIR -Jobs RUNS: judge DRC of every DIR/<board>/judge.kicad_pcb, RUNS
                           runs each, all in parallel (run_kdrc.py);  -Action kdrc-status -Set NAME
  -Action prep-pw          -BoardsRel boards/pcbworld_full -Jobs WORKERS -Steps 0,1,2,3: PCBWorld's prep chain on
                           all PCBench boards (prep_pw.py, detached);  -Action prep-status -BoardsRel DIR
  -Action judge-start      -Set NAME -BoardsRel REQDIR -Tag TAG -Jobs J: judge_hard per board of REQDIR/boards.json
                           (run_judge.py, detached);  -Action judge-status -Set NAME
  -Action pair-start       -Set NAME -Tag TAG -Jobs J -Opts '<boards> <time limit> <variant>...': B's pair_m5.py
                           --no-judge (detached);  -Action pair-status -Set NAME
  push -Extra FILE         also pack the files FILE lists (paths under the data root); -Queues '' for none
  pull -NoPkl              everything of the set except *.pkl
  -Action pull             -Set NAME: pack on the box, download, verify sha256, unpack into
                           C:\Users\notin\pcb-route-data\runs\box\<set>\. Default: rows, TABLE, CENSUS and small
                           per-board json only (the PC disk is short); -Light adds routes / board.pcbr / drc.json,
                           -NoPkl everything but *.pkl, -Full everything (these need >= 5 GB free on C:)
  -Action check            versions, cpus, memory, pids, running drivers
  -Action cleanup          dry run of cleanup.sh;  with -Yes: stop our processes, delete /root/pcbr, verify
Common: -BoxHost H -Port P [-User root] [-DryRun: print the ssh / scp commands instead of running them]
#>
param(
    [Parameter(Mandatory = $true)][string]$Action,
    [string]$BoxHost = '',
    [int]$Port = 0,
    [string]$User = 'root',
    [string]$Commit = 'HEAD',
    [string]$Queues = 'q_equiv',
    [switch]$Jar,
    [switch]$K9,
    [switch]$Refs,
    [string]$Set = '',
    [string]$Queue = '',
    [int]$Workers = 0,
    [int]$Threads = 4,
    [string]$Opts = '',
    [string]$Steps = 'q1,q3',
    [int]$Jobs = 1,
    [switch]$Full,
    [switch]$Yes,
    [switch]$DryRun,
    [int]$Streams = 6,
    [double]$PartMB = 8,
    [string]$Tag = '',
    [string]$Variant = 'strict',
    [string]$BoardsRel = 'runs/pcbr_ht/boards',
    [switch]$NoPkl,
    [switch]$Light,
    [string]$Extra = ''
)
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)

$KeyFile = 'C:\Users\notin\.ssh\cr_vast'
$VenvPy = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$BoxDir = $PSScriptRoot
$PackPy = Join-Path $BoxDir 'pack.py'
$StageDir = 'C:\Users\notin\pcb-route-data\box_sync'
$OutDir = Join-Path $StageDir 'out'
$KnownHostsFile = Join-Path $StageDir 'known_hosts'
$PullRoot = 'C:\Users\notin\pcb-route-data\runs\box'
$RemoteBox = '/root/pcbr'
$RemoteInbox = '/root/pcbr/inbox'
$SshExe = 'C:\Windows\System32\OpenSSH\ssh.exe'
$ScpExe = 'C:\Windows\System32\OpenSSH\scp.exe'
$JarFile = 'C:\Users\notin\pcb-route-data\dl\freerouting\freerouting-2.5.0.jar'
New-Item -ItemType Directory -Force $OutDir | Out-Null

function Write-Step([string]$msg) { Write-Output ('[sync ' + (Get-Date -Format 'HH:mm:ss') + '] ' + $msg) }

function Assert-PlainWord([string]$word, [string]$what) {
    # remote commands go PowerShell -> ssh.exe -> bash: no quotes, spaces, pipes, $, parentheses
    if ($word -notmatch '^[A-Za-z0-9_.,=/:+@-]+$') { throw "$what '$word' is not a plain word (letters, digits, _ . , = / : + @ -)" }
}

function Get-SshOptions {
    if (-not $BoxHost -or $Port -le 0) { throw '-BoxHost and -Port are required' }
    Assert-PlainWord $BoxHost 'host'
    return @('-i', $KeyFile, '-o', 'BatchMode=yes', '-o', 'StrictHostKeyChecking=accept-new',
             '-o', "UserKnownHostsFile=$KnownHostsFile", '-o', 'ServerAliveInterval=30',
             '-o', 'ServerAliveCountMax=6', '-o', 'ConnectTimeout=30', '-q')
}

function Invoke-BoxSsh([string]$remoteCmd) {
    $sshArgs = @(Get-SshOptions) + @('-p', "$Port", "$User@$BoxHost", $remoteCmd)
    if ($DryRun) { Write-Output ('DRYRUN ssh ' + ($sshArgs -join ' ')); $script:BoxRc = 0; return @() }
    $outLines = & $SshExe @sshArgs
    $script:BoxRc = $LASTEXITCODE
    return $outLines
}

function Send-BoxSmall([string]$localPath, [string]$remotePath) {
    $scpArgs = @(Get-SshOptions) + @('-P', "$Port", $localPath, "${User}@${BoxHost}:$remotePath")
    if ($DryRun) { Write-Output ('DRYRUN scp ' + ($scpArgs -join ' ')); return }
    & $ScpExe @scpArgs
    if ($LASTEXITCODE -ne 0) { throw "scp $localPath failed ($LASTEXITCODE)" }
}

function Get-FileSha([string]$p) { return (Get-FileHash -Algorithm SHA256 -LiteralPath $p).Hash.ToLower() }

function Send-BoxArchive([string]$localPath) {
    # into /root/pcbr/inbox/<leaf>; skipped when the box has it with the same sha256; large files in
    # parts over parallel streams (per-stream speed is the limit on the PC's uplink), resumable
    $leaf = Split-Path $localPath -Leaf
    Assert-PlainWord $leaf 'file name'
    if ($localPath -match '\s') { throw "local path with spaces: $localPath" }
    $sha = Get-FileSha $localPath
    $have = @(Invoke-BoxSsh "bash $RemoteBox/box.sh has $leaf")
    if (($have -join ' ') -match "^yes $sha") { Write-Step "box already has $leaf"; return }
    $size = (Get-Item -LiteralPath $localPath).Length
    Write-Step ("send {0} ({1:N1} MB)" -f $leaf, ($size / 1MB))
    if ($size -le $PartMB * 1MB) {
        Send-BoxSmall $localPath "$RemoteInbox/$leaf"
    } elseif ($DryRun) {
        Write-Output ("DRYRUN split into {0} parts of {1} MB, scp them over {2} parallel streams, box.sh join $leaf $sha" -f [math]::Ceiling($size / ($PartMB * 1MB)), $PartMB, $Streams)
        return
    } else {
        $partDir = Join-Path $OutDir 'parts'
        & $VenvPy -I $PackPy split $localPath --mb $PartMB --dir $partDir | Out-Null
        if ($LASTEXITCODE -ne 0) { throw "pack.py split $leaf failed" }
        $parts = @(Get-Content -LiteralPath (Join-Path $partDir "$leaf.parts") -Encoding ASCII | ForEach-Object {
                $f = $_ -split ' '; [pscustomobject]@{ Name = $f[0]; Sha = $f[2] } })
        for ($round = 1; $round -le 4; $round++) {
            $remoteSums = @{}
            foreach ($ln in @(Invoke-BoxSsh "bash $RemoteBox/box.sh partsums $leaf")) {
                $f = "$ln" -split ' '
                if ($f.Count -ge 3) { $remoteSums[$f[0]] = $f[2] }
            }
            $todoParts = @($parts | Where-Object { $remoteSums[$_.Name] -ne $_.Sha })
            if ($todoParts.Count -eq 0 -or $DryRun) { break }
            Write-Step ("round {0}: {1} of {2} parts to send, {3} streams" -f $round, $todoParts.Count, $parts.Count, $Streams)
            $procList = @()
            foreach ($pt in $todoParts) {
                while (@($procList | Where-Object { -not $_.HasExited }).Count -ge $Streams) { Start-Sleep -Milliseconds 400 }
                $scpArgs = @(Get-SshOptions) + @('-P', "$Port", (Join-Path $partDir $pt.Name), "${User}@${BoxHost}:$RemoteInbox/$($pt.Name)")
                $proc = Start-Process -FilePath $ScpExe -ArgumentList $scpArgs -NoNewWindow -PassThru
                $null = $proc.Handle
                $procList += $proc
            }
            foreach ($proc in $procList) { $proc.WaitForExit() }
        }
        if ($DryRun) { Write-Output "DRYRUN parallel scp of $($parts.Count) parts, then join"; return }
        $joinOut = @(Invoke-BoxSsh "bash $RemoteBox/box.sh join $leaf $sha")
        $joinOut
        if (($joinOut -join ' ') -notmatch "joined $leaf $sha") { throw "join of $leaf failed" }
        Get-ChildItem -LiteralPath $partDir -Filter "$leaf.part*" | Remove-Item -Confirm:$false
    }
    $have = @(Invoke-BoxSsh "bash $RemoteBox/box.sh has $leaf")
    if ($DryRun) { return }
    if (($have -join ' ') -notmatch "^yes $sha") { throw "sha256 of $leaf on the box differs: $have" }
    Write-Step "box has $leaf (sha256 ok)"
}

function Send-BoxScripts {
    # LF only (CRs from PowerShell-made files break bash), sha256 checked on the box
    $pairs = @(@('box.sh', "$RemoteBox/box.sh"), @('install.sh', "$RemoteBox/install.sh"), @('cleanup.sh', '/root/pcbr_cleanup.sh'))
    $lfDir = Join-Path $OutDir 'scripts'
    New-Item -ItemType Directory -Force $lfDir | Out-Null
    $want = @{}
    foreach ($pr in $pairs) {
        $src = Join-Path $BoxDir $pr[0]
        $dst = Join-Path $lfDir $pr[0]
        $bytes = [System.IO.File]::ReadAllBytes($src)
        $lf = [byte[]]@($bytes | Where-Object { $_ -ne 13 })
        [System.IO.File]::WriteAllBytes($dst, $lf)
        $want[$pr[1]] = Get-FileSha $dst
    }
    Invoke-BoxSsh "mkdir -p $RemoteInbox" | Out-Null
    foreach ($pr in $pairs) { Send-BoxSmall (Join-Path $lfDir $pr[0]) $pr[1] }
    $sums = @(Invoke-BoxSsh "sha256sum $RemoteBox/box.sh $RemoteBox/install.sh /root/pcbr_cleanup.sh")
    if ($DryRun) { return }
    foreach ($ln in $sums) {
        $f = "$ln" -split '\s+'
        if ($f.Count -ge 2 -and $want.ContainsKey($f[1]) -and $want[$f[1]] -ne $f[0]) { throw "sha256 mismatch for $($f[1])" }
    }
    Write-Step 'scripts on the box: box.sh, install.sh, /root/pcbr_cleanup.sh (sha256 ok)'
}

function Read-JsonLines($lines) {
    $objs = @()
    foreach ($ln in $lines) { if ("$ln".StartsWith('{')) { $objs += ("$ln" | ConvertFrom-Json) } }
    return $objs
}

switch ($Action) {
    'login' {
        Invoke-BoxSsh 'uname -srm; nproc; head -3 /proc/meminfo; cat /sys/fs/cgroup/pids.max; cat /sys/fs/cgroup/memory.max; df -h /root'
    }
    'push' {
        Send-BoxScripts
        Write-Step "code package of $Commit"
        $codeOut = Read-JsonLines (& $VenvPy -I $PackPy code --out $OutDir --commit $Commit)
        if ($LASTEXITCODE -ne 0) { throw 'pack.py code failed' }
        $codeArc = $codeOut[0].archive
        Write-Step ("code {0}: commit {1}, {2} files; router files changed but not committed (not packed): {3}" -f `
                $codeOut[1].tag, $codeOut[1].commit, $codeOut[1].files, $codeOut[1].router_dirty_not_packed)
        $qArg = if ($Queues) { $Queues } else { 'none' }   # PowerShell 5.1 drops '' arguments to native commands
        $dataArgs = @('-I', $PackPy, 'data', '--out', $OutDir, '--queues', $qArg)
        if ($K9) { $dataArgs += '--k9' }
        if ($Refs) { $dataArgs += '--refs' }
        if ($Extra) { $dataArgs += @('--extra', $Extra) }
        $dataOut = Read-JsonLines (& $VenvPy @dataArgs)
        if ($LASTEXITCODE -ne 0) { throw 'pack.py data failed' }
        $dataArc = $dataOut[0].archive
        Write-Step ("boards of {0}: {1} files, {2:N1} MB raw, missing boards: {3}" -f $Queues, $dataOut[1].files, ($dataOut[1].raw_bytes / 1MB), ($dataOut[1].missing_boards -join ','))
        Send-BoxArchive $codeArc
        Send-BoxArchive $dataArc
        if ($Jar) {
            Send-BoxArchive $JarFile
            Invoke-BoxSsh "bash $RemoteBox/box.sh place-jar"
        }
        $state = @{ code = (Split-Path $codeArc -Leaf); tag = $codeOut[1].tag; commit = $codeOut[1].commit;
                    data = (Split-Path $dataArc -Leaf); queues = $Queues; host = $BoxHost; port = $Port; t = (Get-Date -Format 's') }
        if (-not $DryRun) { $state | ConvertTo-Json | Set-Content -Encoding UTF8 (Join-Path $StageDir 'last_push.json') }
        Write-Step "pushed; next: -Action install (first time), then -Action build"
    }
    'scripts' { Send-BoxScripts }
    'install' { Invoke-BoxSsh "bash $RemoteBox/box.sh install" }
    'install-status' { Invoke-BoxSsh "bash $RemoteBox/box.sh install-status" }
    'build' {
        $state = Get-Content -Raw -Encoding UTF8 (Join-Path $StageDir 'last_push.json') | ConvertFrom-Json
        Assert-PlainWord $state.code 'code archive'
        Invoke-BoxSsh "bash $RemoteBox/box.sh unpack-data-all"
        Invoke-BoxSsh "bash $RemoteBox/box.sh unpack-code $($state.code)"
    }
    'build-status' { Invoke-BoxSsh "bash $RemoteBox/box.sh build-status" }
    'start' {
        if (-not $Set -or -not $Queue -or $Workers -le 0) { throw 'start needs -Set, -Queue and -Workers' }
        Assert-PlainWord $Set 'set'; Assert-PlainWord $Queue 'queue'
        $optWords = @($Opts -split '\s+' | Where-Object { $_ })
        foreach ($w in $optWords) { Assert-PlainWord $w 'option' }
        if ($Tag) {  # -Tag: the pcbr of that built tag with code/current's python (e.g. an old exe under new py)
            Assert-PlainWord $Tag 'tag'
            Invoke-BoxSsh ("bash $RemoteBox/box.sh start-exe $Set $Queue $Workers $Threads $Tag " + ($optWords -join ' '))
        } else {
            Invoke-BoxSsh ("bash $RemoteBox/box.sh start $Set $Queue $Workers $Threads " + ($optWords -join ' '))
        }
    }
    { $_ -in @('status', 'stop', 'tables', 'fr-status', 'drc-equiv', 'drc-status') } {
        if (-not $Set) { throw "$Action needs -Set" }
        Assert-PlainWord $Set 'set'
        Invoke-BoxSsh "bash $RemoteBox/box.sh $Action $Set"
    }
    'fr-start' {
        if (-not $Set) { throw 'fr-start needs -Set' }
        Assert-PlainWord $Set 'set'; Assert-PlainWord $Steps 'steps'
        Invoke-BoxSsh "bash $RemoteBox/box.sh fr-start $Set $Steps $Jobs"
    }
    'pull' {
        if (-not $Set) { throw 'pull needs -Set' }
        Assert-PlainWord $Set 'set'
        $mode = if ($Full) { 'full' } elseif ($NoPkl) { 'nopkl' } elseif ($Light) { 'light' } else { 'rows' }
        $free = (Get-PSDrive C).Free
        if ($mode -ne 'rows' -and $free -lt 5GB) { throw ("C: has {0:N2} GB free (< 5 GB, coordinator rule): pull without -Full/-NoPkl/-Light" -f ($free / 1GB)) }
        $packOut = @(Invoke-BoxSsh "bash $RemoteBox/box.sh pack $Set $mode")
        if ($DryRun) { $packOut; break }
        $last = ("" + $packOut[-1]) -split ' '
        if ($last.Count -lt 3) { throw "box.sh pack: $packOut" }
        $remoteSha = $last[0]; $remotePath = $last[2]
        Assert-PlainWord $remotePath 'remote path'
        $pullDir = Join-Path $StageDir 'pull'
        New-Item -ItemType Directory -Force $pullDir | Out-Null
        $localArc = Join-Path $pullDir "$Set.tar.xz"
        Write-Step ("download {0} ({1:N1} MB)" -f $remotePath, ([double]$last[1] / 1MB))
        $scpArgs = @(Get-SshOptions) + @('-P', "$Port", "${User}@${BoxHost}:$remotePath", $localArc)
        & $ScpExe @scpArgs
        if ($LASTEXITCODE -ne 0) { throw 'scp download failed' }
        if ((Get-FileSha $localArc) -ne $remoteSha) { throw 'sha256 of the downloaded archive differs' }
        & $VenvPy -I $PackPy unpack $localArc $PullRoot
        Write-Step "results in $PullRoot\$Set"
    }
    'check' { Invoke-BoxSsh "bash $RemoteBox/box.sh check" }
    'use' { Assert-PlainWord $Tag 'tag'; Invoke-BoxSsh "bash $RemoteBox/box.sh use $Tag" }
    'escape-start' {
        if (-not $Set -or -not $Tag -or $Jobs -le 0) { throw 'escape-start needs -Set, -Tag and -Jobs' }
        foreach ($w in @($Set, $Tag, $Variant, $BoardsRel)) { Assert-PlainWord $w 'argument' }
        Invoke-BoxSsh "bash $RemoteBox/box.sh escape-start $Set $Tag $Variant $Jobs $BoardsRel"
    }
    'escape-status' { Assert-PlainWord $Set 'set'; Invoke-BoxSsh "bash $RemoteBox/box.sh escape-status $Set" }
    'kdrc-start' {
        foreach ($w in @($Set, $BoardsRel)) { Assert-PlainWord $w 'argument' }
        Invoke-BoxSsh "bash $RemoteBox/box.sh kdrc-start $Set $BoardsRel $([Math]::Max(1, $Jobs))"
    }
    'kdrc-status' { Assert-PlainWord $Set 'set'; Invoke-BoxSsh "bash $RemoteBox/box.sh kdrc-status $Set" }
    'judge-start' {
        foreach ($w in @($Set, $BoardsRel, $Tag)) { Assert-PlainWord $w 'argument' }
        Invoke-BoxSsh "bash $RemoteBox/box.sh judge-start $Set $BoardsRel $Tag $([Math]::Max(1, $Jobs))"
    }
    'judge-status' { Assert-PlainWord $Set 'set'; Invoke-BoxSsh "bash $RemoteBox/box.sh judge-status $Set" }
    'pair-start' {
        # -Opts '<boards> <time limit> <variant> <variant> ...' (variants as name:K=V,K=V; plain words)
        $w = @($Opts -split '\s+' | Where-Object { $_ })
        foreach ($x in @($Set, $Tag) + $w) { Assert-PlainWord $x 'argument' }
        if ($w.Count -lt 3) { throw "pair-start needs -Opts '<boards> <time limit> <variant>...'" }
        Invoke-BoxSsh ("bash $RemoteBox/box.sh pair-start $Set $Tag $($w[0]) $([Math]::Max(1, $Jobs)) $($w[1]) " + (($w | Select-Object -Skip 2) -join ' '))
    }
    'pair-status' { Assert-PlainWord $Set 'set'; Invoke-BoxSsh "bash $RemoteBox/box.sh pair-status $Set" }
    'prep-pw' {
        foreach ($w in @($BoardsRel, $Steps)) { Assert-PlainWord $w 'argument' }
        Invoke-BoxSsh "bash $RemoteBox/box.sh prep-pw $BoardsRel $([Math]::Max(1, $Jobs)) $Steps"
    }
    'prep-status' { Assert-PlainWord $BoardsRel 'dir'; Invoke-BoxSsh "bash $RemoteBox/box.sh prep-status $BoardsRel" }
    'cleanup' {
        # only cleanup.sh, to /root (no mkdir of /root/pcbr: a re-created tree has no marker)
        $lfDir = Join-Path $OutDir 'scripts'
        New-Item -ItemType Directory -Force $lfDir | Out-Null
        $cl = Join-Path $lfDir 'cleanup.sh'
        [System.IO.File]::WriteAllBytes($cl, [byte[]]@([System.IO.File]::ReadAllBytes((Join-Path $BoxDir 'cleanup.sh')) | Where-Object { $_ -ne 13 }))
        Send-BoxSmall $cl '/root/pcbr_cleanup.sh'
        $sum = @(Invoke-BoxSsh 'sha256sum /root/pcbr_cleanup.sh')
        if (-not $DryRun -and (("" + $sum[0]) -split '\s+')[0] -ne (Get-FileSha $cl)) { throw 'cleanup.sh sha256 on the box differs' }
        if ($Yes) {
            Invoke-BoxSsh 'bash /root/pcbr_cleanup.sh --yes'
            $left = @(Invoke-BoxSsh "ls -d $RemoteBox /root/pcbr_cleanup.sh")
            if ($DryRun) { break }
            if ($left.Count -eq 0) { Write-Step 'box clean: /root/pcbr and the cleanup script are gone' }
            else { Write-Step "still there: $left" }
        } else {
            Invoke-BoxSsh 'bash /root/pcbr_cleanup.sh'
            Write-Step 'dry run only; -Yes deletes'
        }
    }
    default { throw "unknown -Action $Action" }
}
