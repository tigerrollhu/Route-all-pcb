# EQUIV: the box against the PC on one frozen commit (owner: G)

Box numbers count only after this check has passed for the commit the box runs. The commit must be
44d0123 or later (older pipeline.py / signoff.py use msvcrt and stop on Linux).

## Step 0: DRC alone (once per KiCad build)

The judge's kicad-cli DRC (`--format json --severity-all --units mm --all-track-errors`, harness
`evaluate.run_drc`) on human boards, as saved and after `kboard.py refill`, on both machines:

```
# PC
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I D:\fuether\pcb-route\box\drc_equiv.py run D:\fuether\pcb-route\box\q_drc.json C:\Users\notin\pcb-route-data\runs\box\drc3_pc
# box (detached), then pull
& D:\fuether\pcb-route\box\sync.ps1 -Action drc-equiv -Set drc3 @B
& D:\fuether\pcb-route\box\sync.ps1 -Action drc-status -Set drc3 @B
& D:\fuether\pcb-route\box\sync.ps1 -Action pull -Full -Set drc3 @B
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I D:\fuether\pcb-route\box\drc_equiv.py compare C:\Users\notin\pcb-route-data\runs\box\drc3_pc C:\Users\notin\pcb-route-data\runs\box\drc3 --md C:\Users\notin\pcb-route-data\runs\box\drc3\DRC_EQUIV.md
```

`q_drc.json`: 0532, 0571, 0673 (PCBWorld; none of the 154 PCBWorld boards has a zone) and H13, H24
(K9 ref_refill + constraints/hard.kicad_dru; 111 zones).

Result 2026-11-14 (PC KiCad 9.0.8 MSVC vs box KiCad 9.0.8 built from the tag with gcc):
identical on all 5 boards in both stages: count of every uncapped type, item uuids of every
violation, unconnected count and nets, every zone fill (the box's refills = PC run 1 on all 111
zones; two PC runs differ from each other in 1 zone on H13 and 1 on H24, two box runs do not).
Different between the machines and also between two runs on the PC alone, so not compared:
the item subset of a type kicad-cli capped (>= 199; H24 hole_clearance 202 / 200 / 202 / 200 on
four PC runs) and which two items an unconnected entry names (same nets).

Found and fixed on the way: KiCad's UI language. The PC's KiCad (language Default on a zh-CN
Windows) writes Chinese descriptions, and pipeline.py `_drc_nets` takes the net from the end of a
pad's text; in English the net is mid-string (H24: 125 of 624 items lost their net). The box KiCad
is built with translations and runs with `LC_ALL=zh_CN.UTF-8` (env.sh `PCB_KICAD_LANG`, applied by
harness `kicad_env()` to KiCad processes only); its zh_CN kicad.mo is the PC's size (911577 bytes).

Accepted (coordinator, 2026-11-14): the names of KiCad's implicit rules inside descriptions differ
(PC: "board setup constraints hole" in English, box: translated) in annular_width, hole_clearance,
hole_to_hole, copper_edge_clearance and text_height, and SaveBoard writes footprints in another
order (0673) and other TrueType render caches (H13, fonts); neither affects scoring.

## Step 1: the EQUIV set on one commit

`q_equiv.json`: 10 PW-T2 (0003, 0018, 0022 with a space in its id, 0024, 0046, 0091, 0344, 0448, 0571,
0599), 3 PW-M (0511, 0532, 0673), 1 hard board (H32, 773 pads, 4 layers).

```
$C = '7034e77'      # the frozen commit
# PC: the same commit as a snapshot (router at the commit + harness/tools/box/baseline), C's frozen exe
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I D:\fuether\pcb-route\box\pack.py code --out C:\Users\notin\pcb-route-data\runs\box\equiv_code --commit $C
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I D:\fuether\pcb-route\box\pack.py unpack <code_...tar.xz> C:\Users\notin\pcb-route-data\runs\box\equiv_code\$C
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I C:\Users\notin\pcb-route-data\runs\box\equiv_code\$C\router\py\pipeline.py batch D:\fuether\pcb-route\box\q_equiv.json C:\Users\notin\pcb-route-data\runs\box\equiv1_pc --jobs 3 --threads 4 --pcbr C:\Users\notin\pcb-route-data\runs\pcbr_m1\_frozen_7034e77\pcbr.exe --redo --timeout 3600
# box: code package of the same commit, pcbr built there, one worker per board
& D:\fuether\pcb-route\box\sync.ps1 -Action push -Commit $C -Queues 'q1_pcbworld_test,q3_pcbworld_multilayer,q_equiv' -Refs -K9 @B
& D:\fuether\pcb-route\box\sync.ps1 -Action build @B
& D:\fuether\pcb-route\box\sync.ps1 -Action start -Set equiv1 -Queue q_equiv -Workers 14 -Threads 4 -Opts '--timeout 3600 --timeout-hard 3600' @B
& D:\fuether\pcb-route\box\sync.ps1 -Action status -Set equiv1 @B
& D:\fuether\pcb-route\box\sync.ps1 -Action pull -Set equiv1 @B
# compare
C:\Users\notin\pcb-route-data\venv\Scripts\python.exe -I D:\fuether\pcb-route\box\equiv_compare.py C:\Users\notin\pcb-route-data\runs\box\equiv1_pc C:\Users\notin\pcb-route-data\runs\box\equiv1 --queue D:\fuether\pcb-route\box\q_equiv.json --label-a pc --label-b box --out C:\Users\notin\pcb-route-data\runs\box\equiv1\EQUIV_RESULT.md
```

`--threads` must be the same on both sides: since 7034e77 S3 stops on a work clock that models the
batch makespan per thread count (C).

## Pass rule (coordinator, 2026-11-14)

Per board: completion, vias, WL (wl_mm) and the DRC excess per uncapped type identical. Capped
types (>= 199 reports on either side, judge side included) are listed apart and not compared: their
subsets vary between runs on one machine, and B is moving them to pcbr counts. The judge side (S0
output without SOURCE lines, human numbers) is compared too; board.pcbr's `SOURCE` line holds the
original's path and the routes' `SOURCE` its FNV hash, so both are ignored.

## What can still differ, and why

- S3 before 7034e77 stopped on wall time (or process CPU), so on a slower or busier machine it ran
  fewer iterations: different routes on every board whose S3 hit its limit (0599 on PW-T2, most
  PW-M boards). equiv_compare marks a stage time-limited when its seconds reached 90 % of its
  `--time-limit` or an `OPEN ... time` record exists. From 7034e77 S3 counts deterministic work;
  only a run whose STAT shows `backstop 1` (wall backstop at 1.25 x limit) can still differ.
  From 00f8168 S5 counts work too (backstop 4 x) and the pipeline derives the S5 / repair budgets
  from work seconds (t_det), so pipeline.py of the frozen commit must run on both sides.
- Boards that switch S3 to M2 (STAT `switched_at`) price vias with f64::exp; glibc and the Windows
  libm may differ in the last ulp (C). pcbr's other libm calls (check.rs sin/cos, length.rs
  atan2/sin/cos/hypot) can do the same. Within one machine runs are identical.
- Stages other than S3 that still stop on wall time (D's S5 / sign-off repair limits) can differ
  on time-limited boards; equiv_compare names them.
- STAT lines (threads, seconds, clock) differ and are never compared.

## Results

| date | commit | result |
|---|---|---|
| 2026-11-14 | 7034e77 (PC: C's frozen exe; box: built there) | FAIL by the rule; every difference comes from a stage that depends on wall time. 7 boards identical. S3 (work clock): detail.routes byte-identical on 13 of 14, including 0673, which switched to M2. H32 hit S3's backstop on both sides (wall 310 s, work 120 s on the box). S5 opt differs on 0344, 0448, 0571, 0599, 0673: its Work::late(0.3..0.9) gates are fractions of a wall --time-limit, which the pipeline itself derives from wall time (0599: 22 s on the PC, 30 s on the box). With --time-limit 1000, opt on 0571 gives byte-identical routes on both machines. 0046: board.pcbr OUTLINE differs by 1-8 nm (KiCad arc to polygon; OUTLINE also varies between runs on one PC, H21), routes and scores identical. Wall: box 331 s (14 workers x 4 threads), PC 1126 s (batch --jobs 3, PC shared). Full table: `C:\Users\notin\pcb-route-data\runs\box\equiv1\EQUIV_RESULT.md` |
| 2026-11-14 | 00f8168 (D's S5 work clock; PC: D's frozen exe C3F773D1..., pipeline.py of 00f8168 on both) | FAIL by the rule on 1 board (H32); the other 13 pass. 12 identical in everything, 0046 identical routes and scores (board.pcbr OUTLINE nm, as at 7034e77). The five S5 boards of the 7034e77 run (0344, 0448, 0571, 0599, 0673) are now identical, routes included. H32: S3 ends on its wall backstop on both machines (STAT backstop 1 at 305 s of wall; seconds_work 55.8 on the PC, 119.6 on the box: the work weights undercount H32's sequential plan phase), then M2 switch; completion 0.9241 / 0.9831, vias 145 / 182. No other backstop in S3 or S5 on either side. Waits for C's H32 fix. Wall: box 330 s, PC 1188 s (board time 605 s / 901 s). Full table: `C:\Users\notin\pcb-route-data\runs\box\equiv2\EQUIV_RESULT.md` |
| 2026-11-14 | 19d8e4c (C's H32 fix: checker calls on the S3 work clock; PC: C's frozen exe 26B81B47..., both sides run pipeline.py of the same code archive, codecopy on the PC) | **PASS**: 14 of 14 identical, routes included (H32 too; 0046's board.pcbr matches this time). No S3 / S5 / repair backstop on either side. Python code parts hash the same on both sides (router/py 432e9d1c, harness 6fd35306, tools a59937db, constraints f52d7ca3). Wall: box 204 s (14 workers x 4 threads), PC 1155 s (batch --jobs 3; board time 473 s / 1037 s). Full table: `C:\Users\notin\pcb-route-data\runs\box\equiv3\EQUIV_RESULT.md` |
| 2026-11-14 | 2327794 (D: S5 / repair budgets in reference seconds; HEAD Rust incl. E's escape work budgets; PC: D's frozen exe 81D59140..., both sides the same code archive) | **PASS**: 14 of 14 identical, routes included. No backstop on either side. Python parts the same (router/py ed9a9b68, harness e7424fbd, tools d3047c98, constraints f52d7ca3). Wall: box 171 s, PC 309 s (board time 441 s / 801 s). Full table: `C:\Users\notin\pcb-route-data\runs\box\equiv4\EQUIV_RESULT.md` |
