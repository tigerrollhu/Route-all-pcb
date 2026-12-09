# KiCad crash retry, both sites: identity test, for G on the box

**Label:** robustness fix check; not a reading of any arm.

KiCad 9.0.8 dies at random with rc=-11 inside its zone fill. The HT-35 diagnostic found it at two sites that ran once:
- **S0's pass 1:** `pipeline.py:1436` (`ingest.py one`, S0) and `:1459` (`ingest.py ref`, S0j), at router 9c73490.
  It hit H14 `one`, and H11, H15 and H27 `ref`.
- **The sign-off apply:** `signoff.py:255`, called once from `_kpy` at `:392`. Byte-identical inputs crashed 4 of 16
  runs. (Correction, coordinator 11-16: in fact 15 runs, 4 crashed; see results\ROLES\PCSIGN_C_CHECK, 7d332ed.)

The fix runs a crashed run again, at most 3 runs in all. Each retry is logged with the try, the rc and the seconds.
Every other failure behaves as before. What counts as a crash differs by site:
- **S0's pass 1** uses the rule S0's fill pass 2 already had (`ingest._crash_rc`, the same 3 runs):
  - a death by signal (rc < 0);
  - rc 75, `ingest.FILL_FAILED_RC`: KiCad's zone fill raised a Python exception, and `one` / `ref` wrote no
    `board.pcbr`;
  - a Windows fault (rc 0xC0000000 and up), which cannot happen on the box.
- **S0's pass 1 does not retry** three things:
  - our own timeout (rc -9 with err "timeout"), since a timeout is not a crash;
  - `strip`, S0's step before pass 1;
  - ingest.py's own pass 1 inside `full` / `batch` (`ingest_router` / `ingest_side`), which is not on the pipeline's
    path.
- **The sign-off apply** retries a death by signal only (rc < 0).

**The new tag's sets must start fresh; never resume a 9c73490 work dir.** S6's stage signature includes signoff.py,
which changed, so a resumed work dir signs off again. A batch resumed across the change would also mix rows with
and without the new fields: `batch` skips boards already in rows.jsonl. This test starts every run fresh (below).

What else changes, on the crash path only unless said:
- **Error text.** A failed KiCad call that ran once raises 9c73490's message byte for byte. This includes an apply
  that ends rc 1 and the zone export, and the text reaches the row's `error`. Only an apply that ran more than once
  adds `(rc=N; try k of at most 3, rcs [...])`.
- **Records.**
  - **The row.** It carries the kept sign-off's `apply_tries` and `apply_rcs`, plus `apply_attempts` after a retry.
    These are on every sign-off row.
  - **A failed S6 sign-off** whose apply ran more than once keeps those fields in its failure row.
  - **pipeline.json** gains `apply_attempts`, which lists every sign-off whose apply ran more than once (S6, each
    `S6 repair <k>`), kept or not.
  - **The repair history.** An `s6_repair` entry gets `apply_rcs` after a retry.
  - **Candidates** keep the fields in their own row.json.
- **Time.** A crashed run's seconds count: in S0's stage seconds for pass 1, and in `t_apply_s` / `t_signoff_s` for
  the sign-off. Both reach the board's `time_s`, as with pass 2's retry.
- **`board.pcbr.before_fill`.** A pass 1 whose fill raised (rc 75) moves an earlier `board.pcbr` aside. That happens
  only in a reused dir. When the retry ends rc 0, the copy made in that stage is removed, as pass 2 does after a
  good fill. A copy that was there before the stage stays.

The fix is one change at both sites:
- On 9c73490: router branch `retry-9c73490`, at commit `1e579d2`, for a tag of its own. It holds 9c73490 plus the
  fix and nothing else, in three commits:
  - `1910fd0`, the retry at both sites;
  - `6afa67c`, rc 75 in pass 1;
  - `1e579d2`, the code check's fixes: error text, records, `before_fill`.
- On master: `cb67d8b` (signoff.py), `0c26e02` (pipeline.py), `5b0bbfd` (rc 75 in pass 1) and `83cada5` (the same
  fixes).

This test shows that with no crash the new code gives the same outputs as the old, and that a forced crash at each
site is retried and gives the same output too.

## When

After T2R (coordinator). It is light: one process at a time under nice 10, with one KiCad process at a time.

## Copy

Copy this folder to the box as `/root/pcbr/tmp/signoff_retry/`, byte for byte. No file in it holds a CR, and
`.gitattributes` keeps it that way on a PC checkout. Do not put it inside the tag tree.

The folder holds:
- `run_signoff_retry.sh`, the runner;
- `signoff_retry_box.py`, the driver;
- `signoff_new.py` and `pipeline_new.py`, `1e579d2`'s `py/signoff.py` and `py/pipeline.py`;
- `EXPECTED.json`, the commits and sha256s.

## One command

```
bash /root/pcbr/tmp/signoff_retry/run_signoff_retry.sh
```

The pass line, printed last, with exit code 0:

```
**Verdict: PASS** (A H11 PASS, H14 PASS, H15 PASS, H27 PASS, H07 PASS, H41 PASS; B H04 PASS, H07 PASS, H12 PASS, H37 PASS, H38 PASS, H41 PASS)
```

- **Code.** The old side is the tag `/root/pcbr/code/9c73490-202611151253`, copied whole and only read. Its
  `PACKAGE.json` must name router `9c7349085f17…`, and its `signoff.py` and `pipeline.py` must have the old sha256s
  in `EXPECTED.json`. The new side is a second copy with those two files replaced; their sha256s are checked too.
  The driver checks that the two trees differ in those two files only, so no new tag is needed for the test.
- **Inputs.** They come from the gate's arm I folders, `$PCBR_DATA/runs/box/ht35_9c73490_RI/boards/<id>` and
  `.../judge/<id>`, which are read only. The original board, the worker's KiCad config and the `PCBR_*` settings
  come from each board's `bench.log`.
- **Python.** The driver and the pipeline run on `/root/pcbr/venv/bin/python`, as the gate did. The KiCad side runs
  on `/usr/bin/python3`, and the script stops if the harness names another one. It also stops unless kicad-cli and
  pcbnew both say 9.0.8.
- **Options.** `$1` sets the output dir. The default is `$PCBR_DATA/runs/box/signoff_retry_9c73490-202611151253`,
  which must not exist yet. `SR_PARTS=A` or `SR_PARTS=B` runs one part. `SR_TAG` and `SR_SET` override the tag and
  the set.
- **Expected time.** About 50 minutes, under 1.5 hours.
  - Part A, about 25 minutes: S0 and S0j take about 1 minute per run (gate: 26 s each on H12).
  - Part B, about 20 minutes: one apply took 1.5 to 10.5 s in the diagnostic, plus one DRC per sign-off.
  - Old runs that crash naturally, which is the defect, add a few reruns.
- **Disk.** About 7 GB, because every run keeps its own copies. The script stops below 15 GB free.
- **Exit codes.** 0 is PASS; 1 is FAIL, VOID or PARTIAL; 2 is STOP, when an input or check failed before a verdict.

## The two parts

**Part A: S0's pass 1.**
- **Boards.** H11, H14, H15 and H27, whose pass 1 crashed in the diagnostic; H07, which has custom rules, so the
  fill's pass 2 follows; and H41.
- **Run.** Each run is `pipeline.py <orig> <wd> --id <id> --threads 4 --pcbr <fake>`, the gate's own call.
- **The fake pcbr** exits 2. S0 and S0j run for real, then S0h and S3 fail at once and nothing routes.
- **Hook.** `PCBR_TEST_PASS1_SEGV=<run dir>/segv`. The first pass-1 run of S0 and of S0j writes the marker
  `segv.S0` or `segv.S0j`. It is replaced by a process that writes "partial" into the files the stage clears and
  kills itself with SIGSEGV. The retry then runs the real `one` or `ref`.
- **rc 75.** The box cannot make KiCad's fill raise on demand, so this test forces rc -11 only. The unit tests
  (`router/py/test_pass1_retry.py`, on the PC) cover rc 75, its log line, the bound, our timeout and `strip`, and
  check that pass 1 retries exactly the rcs pass 2 retries. A natural rc 75 that the retry recovers in a `new` or
  `segv` run is handled like a natural -11: the run is not accepted, is rerun, and becomes an extra (below).

**Part B: the sign-off apply.**
- **Boards.** H04, H07, H12, H37, H38 and H41, whose first sign-off failed on arm I.
- **Run.** The script stages the gate's `board.pcbr`, `opt.routes`, `bare.*`, `human_trim.routes` and
  `human_stats.json`. It computes the human ref once with the old code, then runs `signoff.signoff`.
- **Hook.** `PCBR_TEST_APPLY_SEGV=<run dir>/segv.marker`. The first apply kills itself with SIGSEGV just before the
  zone fill.

**The four runs per board.** Each is a fresh process at the same absolute paths, with a fresh copy of the worker's
KiCad config. After each run its folder is renamed to `runs/<name>_try<k>/`, so nothing is deleted.
- **Fresh.** Every run starts in a new run dir. The driver checks this before the process starts and stops (STOP)
  otherwise:
  - Part A's dir holds nothing but the KiCad config copy, so `pipeline.py` runs every stage from nothing.
  - Part B's dir holds only the staged inputs above and the primed `ref/ref_stats.json`, with no `stages.json`,
    `row.json` or sign-off output.
  - No run resumes a gate work dir or an earlier run.
- **`old`.** The old tree. If KiCad crashes, which is the defect itself, the run is repeated, up to 4 times.
- **`new`.** The new tree with both hooks unset. It is accepted with no retry.
- **`old2`.** The old tree again. This is the control: it shows KiCad's own differences between two runs.
- **`segv`.** The new tree with the part's hook set. Part A accepts it when `pass1_attempts` rcs are `[-11, 0]` for
  both S0 and S0j; part B when `apply_rcs` is `[-11, 0]`.
- **Natural crashes.** A run counts only when no natural crash touched it. A natural crash that a retry recovered
  makes the run an **extra**, and the next try runs:
  - Part A: `fill_attempts`, from S0's fill pass 2 retry, in any tree; or `pass1_attempts` in `new`.
  - Part B: `apply_attempts` in `new`.

  An extra is compared with `old` and reported apart, with what was recovered. It is not part of the verdict.

## How runs are compared

Every run is compared with `old`, file by file, over its work dir and judge dir.

| file | compared as |
|---|---|
| `*.kicad_pcb` | box/g2canon's canon: uuid lines dropped, copper records sorted. The raw sha256 is reported too. |
| `drc/drc.json` | box/rejudge_cmp's multiset, without uuids, date and time |
| other `*.json` | every leaf by its path, with key order kept, dropping three kinds of key: timing (`s`, `t`, `seconds`, any key ending in `_s`); the new fields (`apply_tries`, `apply_rcs`, `apply_attempts`, `pass1_attempts`); and `pipeline.json`'s top-level `code`, which holds the tree's hashes and differs by design. For part A's `segv` run, `pipeline.json`'s `log` is dropped too, since it holds the crashed runs. |
| every other file | raw bytes |

**Code paths.** `old` and `new` run from their own copies of the tag, `code/old` and `code/new`. `pipeline.json`'s
log names each tree's own `ingest.py`, because `_run` logs the command with only its first word shortened. So in
JSON strings and in raw bytes, both trees' paths read as `<CODE>`. Nothing else is replaced or dropped, and a
different file under `<CODE>` still differs. CMP.json lists the paths read as `<CODE>`.

**Verdicts.**
- A pair is `EQUAL`. Or it is `EQUAL BUT CONTROL NOISE`, when each difference also appears between `old` and `old2`
  (the same JSON leaf, or the same file). Otherwise it is `DIFFERS`.
- Extras are reported apart, in CMP.json and as `extra, reported apart` lines in SUMMARY.md. They don't count
  toward the verdict.
- A board passes when both pairs (old vs new, old vs segv) do not differ, and these checks hold:
  - **Part A:** `new` has no `pass1_attempts`, no retry entry in the log and no marker; `segv` has rcs `[-11, 0]` at
    S0 and S0j, two retry entries and both markers; `old` has no `pass1_attempts`.
  - **Part B:** `new` has `apply_tries` 1, `apply_rcs` `[0]` and no `apply_attempts`, ran with the hook unset and
    wrote no marker; `segv` has `apply_tries` 2, `apply_rcs` `[-11, 0]`, one retry line and a marker; the `old` row
    has no new fields.

## Outputs

| path | what |
|---|---|
| `<out>/SUMMARY.md` | the verdict, one table row per part and board, and the lines and notes per board |
| `<out>/SUMMARY.json` | the same, as data |
| `<out>/ENV.json` | tag and package, KiCad paths and versions, code tree check, disk, start and end |
| `<out>/STOP.json` | only when it stopped: the reason |
| `<out>/A_s0/<id>/CMP.json`, `<out>/B_signoff/<id>/CMP.json` | per board: every run (rc, rcs, seconds, errors), every comparison, the verdict |
| `<out>/A_s0/<id>/runs/<name>_try<k>/` | each run: `boards/<id>`, `judge/<id>`, `pipeline.out`, `pipeline.err`, `segv.S0` / `segv.S0j` (segv only), `xdg` |
| `<out>/B_signoff/<id>/runs/<name>_try<k>/` | each run: `boards/<id>`, `judge/<id>`, `RESULT.json`, `one.out`, `one.err`, `segv.marker` (segv only), `xdg` |
| `<out>/B_signoff/<id>/in`, `prime` | the staged inputs, and the ref computation with its board copy |
| `<out>/code/old`, `code/new`, `pcbr_fake` | the two code trees and the fake pcbr |
| `<out>.log`, `<out>.tar.gz` | the log, and the output dir packed without boards, model / DRC / apply JSON, configs or code (small) |

## What to send back

- `<out>.tar.gz`.
- The verdict line the script prints last.
- If it stopped, `STOP.json` and the last 40 lines of `<out>.log`.

Do not change a file and rerun. A STOP, FAIL or VOID goes back to the coordinator as it is.

## Known gaps (coordinator 11-16, from the delta check: results/RETRY_CODE_CHECK, judge 42cf336)

These are accepted as they are. None of them changes a route, a verdict or the no-retry identity with 9c73490.
- **D1, a unit-test condition, not a box condition.** test_signoff_retry.py:328-339 compares the old and new error texts, and those texts contain the old file's name.
  - The `--old` file must be 9c73490's `router/py/signoff.py`, under that name. It is taken from the 9c73490 scratch tree.
  - A copy under another name, such as `signoff_new.py`'s twin, makes that check fail falsely.
- **F4, two low gaps in the records.** Both lose only the apply record, never a route or an error text.
  - An apply that is retried and then followed by a later failure in the same sign-off, such as a DRC error, keeps no `apply_*` fields.
  - A repair sign-off that raises still escapes `run_board` (pipeline.py:640-643), exactly as at 9c73490. Changing it would break the no-retry identity, so it stays.
