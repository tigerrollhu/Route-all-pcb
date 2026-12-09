$ErrorActionPreference = 'Continue'
$vpy = 'C:\Users\notin\pcb-route-data\venv\Scripts\python.exe'
$batch = 'D:\fuether\pcb-route\harness\batch_fr.py'
$B = 'D:\fuether\pcb-route\baseline'
$R = 'C:\Users\notin\pcb-route-data\runs'
$env:OPENBLAS_NUM_THREADS = '1'
$env:OMP_NUM_THREADS = '1'
# batch_fr.py skips ids already in the rows file, so this script resumes where it stopped.
"queue start " + (Get-Date -Format 'MM-dd HH:mm:ss')
& $vpy -I $batch "$B\q1_pcbworld_test.json" "$R\fr_pcbworld" "$B\fr_pcbworld_rows.jsonl" --timeout 1800 --passes 10
"q1 done " + (Get-Date -Format 'MM-dd HH:mm:ss')
& $vpy -I $batch "$B\q2_hard10.json" "$R\fr_hard" "$B\fr_hard_rows.jsonl" --timeout 3600 --passes 10
"q2 done " + (Get-Date -Format 'MM-dd HH:mm:ss')
& $vpy -I $batch "$B\q3_pcbworld_multilayer.json" "$R\fr_pcbworld" "$B\fr_pcbworld_rows.jsonl" --timeout 1800 --passes 10
"q3 done " + (Get-Date -Format 'MM-dd HH:mm:ss')
& $vpy -I $batch "$B\q4_hard_rest.json" "$R\fr_hard" "$B\fr_hard_rows.jsonl" --timeout 3600 --passes 10
"q4 done " + (Get-Date -Format 'MM-dd HH:mm:ss')
