# box/: running benchmark sets on a rented Linux box (owner: G)

Windows stays the development machine. The box only runs sets of boards at a frozen commit; every
row it makes counts only after box/EQUIV.md has passed for that commit.

## Files

| file | runs on | what |
|---|---|---|
| `sync.ps1` | PC | everything the PC does with the box: ssh / scp with `C:\Users\notin\.ssh\cr_vast`, plain-word remote commands only |
| `pack.py` | PC + box | code package (git archive of a commit + harness, tools, box, baseline), board package (the boards a queue names), safe unpack, split |
| `box.sh` | box | install / build / unpack / start / status / stop / tables / pack; long steps detached with a marker file |
| `install.sh` | box | Ubuntu 22.04 / 24.04 setup, idempotent (below) |
| `run_set.py` | box (PC for tests) | detached fan-out runner: queue json + frozen pcbr + N workers, memory-aware, resumable, DONE.json marker |
| `cleanup.sh` | box | deletes everything of ours (`/root/pcbr`) before the box goes back; dry run unless `--yes` |
| `equiv_compare.py` | PC | PC vs box rows of the same commit: judge inputs, routes, scored numbers, causes |
| `drc_equiv.py` | both | DRC-only check of two KiCad builds on human boards (as saved, after refill) |
| `run_escape.py` | box | E's M4a escape set: plan_escape.py run per board, J at a time, resumable |
| `run_kdrc.py` | box | long judge DRCs (A's fromTo-false test): every `<dir>/<board>/judge.kicad_pcb`, R runs each |
| `prep_pw.py` | box | PCBWorld's own pcbench_prep chain (convert_v9, drc_fix_v9, make_guide, sort_prefix) on all 1182 PCBench boards |
| `pw679.py` | PC | rebuild vs the paper's `d3.json` (compare), `baseline\q5_pcbworld_679.json` (queue), four criteria by D3 tier + census (tiers) |
| `q_equiv.json` | both | the EQUIV set: 10 PW-T2, 3 PW-M, 1 hard board |
| `q_drc.json` | both | the DRC-only set: 3 PCBWorld, H13, H24 |
| `q_pwt.json` | both | PW-T: the paper's test split exactly (d3.json easy / medium / hard `test`: 99 + 10 + 10 = 119, 0080 included), box-built boards |
| `q_pwm.json` | both | PW-M 36 (the q3 boards), box-built boards |
| `test_plat.py` | both | self-test of `router/py/plat.py` (paths, argv, lock, kill_tree, memory) |

`router/py/plat.py` holds every Windows / Linux difference (paths from `PCBR_DATA` / `PCBR_ROOT`,
`.exe`, msvcrt lock vs flock, `taskkill` vs SIGSTOP+SIGKILL of the tree, psapi vs /proc memory).
On Windows every call is the one the code made before.

## Box layout

Everything of ours is under `/root/pcbr` (marker `.pcbr_box`): `env.sh`, `venv`, `cargo`, `rustup`,
`code/<tag>` (+ `code/current`), `bin/<tag>/pcbr` (+ `bin/current`), `data` (= `$PCBR_DATA`, the
PC's `C:\Users\notin\pcb-route-data` layout), `data/runs/box/<set>` (results), `inbox`, `outbox`,
`logs`, `xdg` (KiCad config), `tmp`. Outside it: apt packages and, for KiCad route 3, the KiCad
install in `/usr/local` (its file list: `install/kicad_install_manifest.txt`).

## install.sh pins

- KiCad exactly 9.0.8: route 1 PPA `kicad=9.0.8*`; route 2 the PPA's published 9.0.8 .deb
  (Launchpad API); route 3 (used on 2026-11-14: the PPA moved to 9.0.9 and deleted the 9.0.8
  files) the upstream 9.0.8 tag from gitlab.com/kicad/code/kicad, built with the PPA package's
  Build-Depends (cmake Release -O2, FindProtobuf, docs / i18n / QA off) into `/usr/local`.
  The route used is in `install/kicad_route.txt`. No KiCad libraries (the PC has no fp-lib-table).
- Rust 1.99.0 (rustup minimal), venv = the PC venv's `pip freeze` (wheels only, `pip check`),
  Java (openjdk 25 headless) + the PC's freerouting-2.5.0.jar (sha256 checked).
- Summary in `install/summary.txt`: pids.max, ulimits, cgroup cpu / memory, disk, versions.

## Commands (PC, PowerShell)

```
$B = @{ BoxHost = '<host>'; Port = <port> }
& D:\fuether\pcb-route\box\sync.ps1 -Action login @B
& D:\fuether\pcb-route\box\sync.ps1 -Action scripts @B          # box.sh, install.sh, cleanup.sh only
& D:\fuether\pcb-route\box\sync.ps1 -Action install @B          # detached; poll:
& D:\fuether\pcb-route\box\sync.ps1 -Action install-status @B
& D:\fuether\pcb-route\box\sync.ps1 -Action push @B -Commit <sha> -Queues 'q1_pcbworld_test,q3_pcbworld_multilayer,q_equiv' -Refs -K9 -Jar
& D:\fuether\pcb-route\box\sync.ps1 -Action build @B            # unpack data + code, cargo build (detached); poll:
& D:\fuether\pcb-route\box\sync.ps1 -Action build-status @B
& D:\fuether\pcb-route\box\sync.ps1 -Action start @B -Set <name> -Queue q_equiv -Workers 14 -Threads 4
& D:\fuether\pcb-route\box\sync.ps1 -Action status @B -Set <name>
& D:\fuether\pcb-route\box\sync.ps1 -Action pull @B -Set <name>  # -> C:\Users\notin\pcb-route-data\runs\box\<name>\
& D:\fuether\pcb-route\box\sync.ps1 -Action check @B
& D:\fuether\pcb-route\box\sync.ps1 -Action use -Tag <tag> @B    # code/current, bin/current -> a built tag (build moves them)
& D:\fuether\pcb-route\box\sync.ps1 -Action drc-equiv -Set drc3 @B   # DRC-only PC/box check (EQUIV.md step 0); drc-status
& D:\fuether\pcb-route\box\sync.ps1 -Action escape-start -Set m4a_strict -Tag <tag> -Jobs 35 @B   # E's M4a set; escape-status
& D:\fuether\pcb-route\box\sync.ps1 -Action push -Queues '' -Extra <list.txt> @B   # extra data files (paths under the data root)
& D:\fuether\pcb-route\box\sync.ps1 -Action pull -NoPkl -Set m4a_strict @B         # everything but *.pkl
& D:\fuether\pcb-route\box\sync.ps1 -Action prep-pw -BoardsRel boards/pcbworld_full -Jobs 32 -Steps '0,1,2,3' @B  # PW-1182 chain; prep-status
& D:\fuether\pcb-route\box\sync.ps1 -Action kdrc-start -Set kdrc_fromto -BoardsRel <dir> -Jobs 2 @B             # kdrc-status
& D:\fuether\pcb-route\box\sync.ps1 -Action cleanup @B          # dry run; -Yes deletes (only when the box is returned)
```

PW-679 (2026-11-14): PCBWorld's chain on the box (stock 9.0.8, 32 workers, 2.5 min) gives exactly the
paper's 679 boards, each at the paper's index (`C:\Users\notin\pcb-route-data\boards\pcbworld_full\
PW679_COMPARE.md`); the 154 boards the PC built earlier are the same items and the same .kicad_pro
(only uuids and save order differ). The queue `baseline\q5_pcbworld_679.json` points at
`boards\pcbworld_full\newdrc`; on the box it goes in by absolute path (`/root/pcbr/data/queues/`).
make_guide.py writes `/tmp/_make_guide_refill_helper.py` (ours; cleanup.sh removes it).

KiCad on the box speaks the PC's language: the PC's KiCad (language Default, zh-CN Windows) writes
Chinese DRC descriptions and pipeline.py reads net names out of them, so install.sh builds KiCad
with translations, generates zh_CN.UTF-8, and env.sh sets `PCB_KICAD_LANG`, which harness
`kicad_env()` puts into `LC_ALL` / `LANG` of KiCad processes only.

Quote comma lists (`-Queues 'a,b'`): unquoted, PowerShell passes an array. `-Opts` takes extra
run_set.py options as plain words, e.g. `-Opts '--layers 2 --redo'`; `-Opts '--env PCBR_KEEP=0'` puts
an environment variable into every board's pipeline and pcbr and into the driver itself, where bench.augment
runs the PW judge extras (`--env PCBR_JUDGE_EXTRAS=0` turns them off; recorded in set.json and as `run_env`
per row). Every push builds a new code
tag (`<short sha>-<yyyymmddHHMM>`); `build` makes it `code/current` and `bin/current`.

## run_set.py on the box

`box.sh start <set> <queue> <workers> <threads> [options]` = `run_set.py start <queue> --set <set>
--pcbr bin/current/pcbr --workers W --threads T`. Per board it runs the `pipeline.py batch` step
(`run_one_lockfair`), so `rows.jsonl`, `TABLE.md` and `CENSUS.md` have batch's format. Each
worker has its own KiCad lock and KiCad config dir. Memory caps: 6 GB per hard board, 2 GB per
PCBWorld board (killed above the cap, row "memory cap"). Same arguments again = resume; changed
arguments need `--restart` (and `--redo` to rerun boards that have rows). `DONE.json` is the
completion marker. `stop` kills the driver and its boards by exact PID.

Each row also gets (run_set, 11-14): `backstop` (stages whose `STAT backstop` is not 0: S3 = detail,
S5 = opt, others by file stem), `reproducible` (no S3 / S5 backstop), `code_git`, `code_tag`,
`code_dirty` (False: the package is a git archive of the commit), `code_parts` (content hashes of
router/py, harness, tools, constraints, computed as router/py/codecopy.py does, so they compare with
a PC row's CODE.json `parts`), `code_py_hash`, `pcbr_sha256`. After bench's tables, TABLE.md gets a
`backstop` column and a "Counted" line: a row whose S3 or S5 backstop fired is not reproducible and
counts as failed (coordinator 11-14). `run_set.py tables` redoes both.

## Rules on the box

Kill only by exact PID; never delete anything but `/root/pcbr` (cleanup.sh checks the marker and
lists what it would kill); never stop or destroy the box (the user decides); clean up only when
the box is returned. Scripts go over scp with CR stripped (sync.ps1 does it), never through a
PowerShell pipe. `nproc` honours `OMP_NUM_THREADS=1` from env.sh: scripts use
`env -u OMP_NUM_THREADS nproc`.
