param([string]$Src = 'C:\Users\notin\pcb-route-data\runs\m6\src_0419119\rs', [string]$Out = 'pcbr_0419119.exe',
      [string]$Log = 'C:\Users\notin\pcb-route-data\runs\m6\build_m6_0419119.log', [double]$MinFreeGB = 6)
# M6: light build (coordinator rule 11-15): cargo build --release -j 2 --offline at BelowNormal, free >= 6 GB, of an
# exported router tree (git archive, no checkout), into runs\m6\target_repo; the exe is copied to runs\m6\exe\<Out>.
while (((Get-CimInstance Win32_OperatingSystem).FreePhysicalMemory / 1MB) -lt $MinFreeGB) { Start-Sleep -Seconds 20 }
$env:CARGO_TARGET_DIR = 'C:\Users\notin\pcb-route-data\runs\m6\target_repo'
$log = $Log
$t0 = Get-Date
cmd /c "start """" /belownormal /b /wait C:\Users\notin\.cargo\bin\cargo.exe build --release -j 2 --offline --manifest-path $Src\Cargo.toml > $log 2>&1"
$rc = $LASTEXITCODE
"build exit=$rc seconds=" + [int]((Get-Date) - $t0).TotalSeconds
Get-Content $log -Tail 3
if ($rc -eq 0) { Copy-Item 'C:\Users\notin\pcb-route-data\runs\m6\target_repo\release\pcbr.exe' "C:\Users\notin\pcb-route-data\runs\m6\exe\$Out" -Force; Get-Item "C:\Users\notin\pcb-route-data\runs\m6\exe\$Out" | Select-Object Length, LastWriteTime }
