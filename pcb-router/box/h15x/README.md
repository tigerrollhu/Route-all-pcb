# H15X (box, G)

Spec: `design/ROLES_HT35_FABLE.md` section 1 (Fable f7215be) and its director's rulings (f8cdc9e, 11-15 ~22:30).
Label of everything here: **"merged layer roles, H15 diagnostic; not a gate row"**. Not reported outward; enters no table.

Place in the box queue: after R2 writes DONE, before the T2R 4-board test, nothing beside it.

## Files
- `h15x.sh`: the driver. It checks that R2's marker exists and that the box is quiet, applies the gate's unset list,
  runs step A, and then step B only when A says RUN_B. Its marker is `R/H15X_9c73490_DONE` (rc, step, decision,
  verdict). Out: `R/h15x_9c73490/` (`A/`, `B/`, `ENV.txt`, `load.log`).
- `h15x_a.py`, step A (1.3): reads the gate's stored files where they lie, with no run. It reads
  `ht35_9c73490_{RM,RMfl,RIfl,RI}`: rows.jsonl, set.json, every board's pipeline.json, and in H15's work dir
  pipeline.json, stages.json, opt.routes, detail.routes and board.pcbr.
  - Its helpers come from the tag's `box/roles_ht35_ro.py` (the gate driver, judge 839caa6). It imports
    `board_facts`, `inner_routable`, `board_diff_roles_only` and `norm_routes` (route_gate's `same` filter) and edits none of them.
  - **Item 1**, for H15's three S5 runs:
    - r = STAT `seconds` / `--time-limit`, where the limit is read from the S5 call in pipeline.json's log;
    - `seconds_work`, the six work counters, clock, backstop, fell_back and guard_split_nets;
    - every log line with its `t=`;
    - the call (board file, wall, rc, RESULT), limits.S5, lambda_nm, and stages S5 and S3.open;
    - the wall per call against the weights (seg 1.02 us, via 1.62 us, A* pop 2e-8 s).
  - **Item 2:** RM's and RMfl's H15 detail.routes under the `same` filter.
  - **Item 3:** r for every board of the four sets, sorted, with the "opened" boards apart. A board is opened when arm
    M's router-side board.pcbr routes an inner layer that arm I's does not. It also gives the scope count: opened boards with
    r(M) >= 1.5 x r(I).
  - **Item 4:** `board_diff_roles_only` on the two H15 board files that S5 read (RIfl, RMfl).
  - Decision, by the Fable's fixed lines:
    - **STOP:** an input is missing, or S3 differs between M's two runs, or the board files differ in more than roles.
    - **SKIP_B:** r(RIfl) >= 3.0. The cause is not specific to merged; it is an S5 clock item.
    - **RUN_B:** anything else.
- `h15x_b.py`, step B (1.4): `pcbr opt` twice, one cell after the other, alone, on one core (`taskset -c 2`), with
  the gate's exe `/root/pcbr/bin/9c73490-202611151253/pcbr` (its sha256 is checked against RIfl's set.json).

  | cell | board file | input routes | --time-limit |
  |---|---|---|---|
  | B-I | the one RIfl's S5 read | RIfl's detail.routes | RIfl's, as its string |
  | B-X | the one RMfl's S5 read | RIfl's detail.routes | RIfl's, as its string |

  - Inputs are copied into `B/BI` and `B/BX`, with their sha256 recorded; the gate's sets are not touched.
  - One env serves both cells: env.sh, then the gate's unset list, then RIfl's set.json env. Judge variables are
    dropped as the pipeline's `_drop_judge_env` drops them. OPENBLAS and OMP threads are set to 1, and
    PCBR_LAMBDA_NM = "%.0f" of RIfl's pipeline.json lambda_nm. The env must hold PCBR_A16=0 and PCBR_S3_ADAPT=0.
  - The timeout is 4 x limit + 60 s, as the pipeline's.
  - Kept per cell: opt.routes, stdout, stderr, wall, rc, and the load and cgroup memory before and after.

## Lines (the Fable's, fixed; applied as written)
- **Valid** only if B-I ends with `backstop 0` and equals RIfl's stored opt.routes under the `same` filter (each
  work dir -> `<WD>`). Otherwise the result is **VOID** and B-X is not read.
- **GO:** B-X ends with `STAT backstop 1`.
- **KILL:** B-X ends with `backstop 0` and r(B-X) <= 1.5 x r(B-I).
- **Between:** `backstop 0` and r(B-X) > 1.5 x r(B-I).
- Not in the Fable's text, so reported as its own case: B-X runs past 4 x limit + 60 s and is killed by the timeout
  (`BX_TIMEOUT`). The pipeline counts such a run as a backstop.

## Run
```
cd /root; setsid nohup bash /root/pcbr/tmp/h15x/h15x.sh > /root/pcbr/tmp/h15x/h15x.out 2>&1 < /dev/null &
```
Time: step A takes minutes. Step B takes about as long as arm I's stored S5 for B-I, and at most 4 x the limit plus
the tail for B-X: about 20-25 min in all.
