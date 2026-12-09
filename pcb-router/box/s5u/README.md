# box/s5u: the S5 clock fix's box runs (D, 11-16)

These are the box steps of design/S5_CLOCK_FIX.md section 6. They are `pcbr opt` replays only: no KiCad, read-only on
the stored sets, nothing deleted. Every output carries the label "S5 clock fix test: interim identity + H15
diagnostic; not a gate row" and enters no table.

## Order (director 11-16 ~00:20)
1. T2R.
2. The crash-retry identity test.
3. **U1:** tag T1, count mode.
4. **The constants commit (D) -> tag T2.**
5. **U2:** tag T2, charging.

U1 is not skipped (plan A is out). §2.1's formal H15 pre-flight comes later, on the merged-retest tag, and is not in
this folder. The default stays unset: these runs set `PCBR_S5UNITS` themselves.

## Files
| file | what |
|---|---|
| `s5u.sh` | The wrapper, `bash s5u.sh U1` or `bash s5u.sh U2`. It does h15x.sh's quiet check and unset list, then runs s5u_run.py. On a passed U1 it also runs s5u_rule.py. It writes a marker `runs/box/S5U_<run>_DONE`. |
| `s5u_run.py` | The cells, one job per core, the `same` comparison, the pass lines; writes `U.json` and `U.md`. |
| `s5u_rule.py` | Section 4's rule (judge b7d6041, fixed before any data) on U1's `U.json`; writes `RULE.json` and `RULE.md`. |

**Stage into `/root/pcbr/tmp/s5u/`:** the three files above, and the judge's `box/route_gate.py`, whose
`norm_routes` is the `same` filter.

**G fills in:**
- `S5U_T1` / `S5U_T2`: the tag dir names under `/root/pcbr/bin` and `/root/pcbr/code`.
- `S5U_PW`: the stored PW S5 set of §2.1 (a dir under `runs/box`; G names it). It is required: without it no run
  starts. `S5U_PW_IDS`: an optional file of board ids.
- `S5U_CORES`: default `2-17`. One job per core, so H15's cells have their own cores.

## Tags
- **T1:** router `s5clock-9c73490` at 5c38418: 5041a09, 48f7927, and the code check's fixes (W_UNIT 6.67e-8 among
  them). Built after the PC unit tests pass.
- **T2:** T1 plus D's constants commit. That commit sets `EXCESS_GRACE`, `U_FREE_SEG` and `U_FREE_VIA` in
  `rs/src/opt/topo.rs` from `RULE.json`, and changes nothing else.

## Cells
- **identity:**
  - Every board with a baseline S5 in the `--iset` sets (HT-35 arm I: `ht35_9c73490_RI`, then `ht35_9c73490_RIfl`, so
    H15 and the reruns come from RIfl), and the PW set.
  - Its reference is S5's stored output when the set ran on the gate exe `9c73490-202611151253`: `opt_s5.routes`
    where the S6 repair loop replaced opt.routes, else opt.routes. Otherwise it is a replay on that exe with the
    switches unset.
  - RI and RIfl must have run on the gate exe, else no run.
  - Every board a set lists (rows.jsonl, or the `--ids` file) must give a cell from it or from a later set, or the
    run does not start. That covers a missing S5 call, detail.routes or output, and a failed S5 (`opt_fallback`).
- **BX:** RMfl's S5 board file, RIfl's H15 detail.routes, RIfl's `--time-limit` (217.4). This is H15X's B-X.
- **BM:** RMfl's S5 board file, RMfl's detail.routes, RMfl's `--time-limit`. This is merged's own S5 input.

**Env (h15x_b.py's):**
- the driver env, plus the set's `set.json` env;
- judge variables dropped;
- OMP and OPENBLAS threads 1;
- `PCBR_LAMBDA_NM` from the board's pipeline.json `lambda_nm`.

Then U1 adds `PCBR_CHKUNITS=1 PCBR_S5UNITS=count`, U2 adds `PCBR_CHKUNITS=1 PCBR_S5UNITS=1`, and reference replays
add neither.

**Each job:**
```
taskset -c <core> <exe> opt board.pcbr detail.routes opt.routes --time-limit <stored string>
```
- Its inputs are copied into its own dir, with sha256 kept.
- Timeout: 4 x limit + 60 s.
- H15's cells run first, then the longest.

## Pass lines (fixed in S5_CLOCK_FIX.md section 6 before any run)
**U1 (`S5U_U1_VERDICT`) passes when:**
- every identity cell whose reference ends with `backstop 0` equals it under `same`;
- every job's `STAT seconds_units` has `chk=1`, with rc 0 or 1. Excluded cells are held to `chk=1` too.

Cells whose reference ends with backstop != 0 are listed as excluded: wall-bound, never identical. A missing input,
reference or output is a FAIL.
- FAIL: STOP. Nothing below runs; this goes back to B and D.
- PASS: s5u_rule.py runs.

**Rule (`S5U_RULE`):** GO with fs / fv / grace, or STOP when the pick has G > 1.0 or D < 1.5.
- STOP: no constants commit. It goes back to the coordinator, and then to the Fable.
- E_I is taken over every identity cell, the excluded ones included: they are interim boards too. The rule refuses to
  run (NOT_RUN) if any identity cell lacks `chk=1`.
- W_UNIT is 6.67e-8 s (the dated correction of 11-16 in S5_CLOCK_FIX.md section 4).
- RULE.md also reports the unit price B-X implies on the box. It is information only and moves no constant.
- A rule run that fails or prints no `S5U_RULE` line makes s5u.sh exit 1.

**U2 identity (`S5U_U2_IDENTITY`) passes when** every identity cell with reference backstop 0 equals its reference
under `same`, with `chk=1`, `charged` 0 (printed to 1e-6 s) and `first_charge=-` (no gate ever saw a charge).

**U2 H15 (`S5U_U2_H15`) passes when** BX and BM end with rc 0 or 1, `STAT backstop 0`, `chk=1` and `charged` > 0.

`S5U_U2_VERDICT` is PASS only when both pass. A fail goes back to the coordinator.

## Time
- **U1:** about the identity set's stored S5 wall (G: 30-40 min). BX and BM run to the backstop, about 15 min each,
  beside it.
- **U2:** about the same; BX and BM should end sooner.

## Out
`runs/box/s5u_<run>/` holds:
- `ENV.txt` and `load.log`;
- `run/U.json` and `run/U.md`: per cell the verdict, rc, wall, r, work, backstop, the `seconds_units` fields, and
  BX / BM's log lines;
- `run/cells/<set>__<board>/{new,ref}/`: the inputs, opt.routes, stdout and stderr;
- for U1, `rule/RULE.json` and `rule/RULE.md`.

Pull `U.json`, `U.md`, `RULE.*`, and BX / BM's opt.routes and stderr.
