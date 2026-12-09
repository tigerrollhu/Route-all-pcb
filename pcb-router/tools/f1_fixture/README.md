# F1 judge fixture: for G, on the box

**Label:** judge fixture; not a reading of any arm.

F1 measures whether fab_floor v7 (`tools/fab_floor.py`, `FAB_FLOOR_VERSION = 7`) counts a clearance shortfall under
0.5 µm. The spec is `design/FABFLOOR_LEAKWL_FABLE.md` §1 (judge d2b2515). Its lines are fixed there:
`fab_floor_clearance` must be 0 at 100 and 400 nm and 1 at 600 and 1000 nm, in every case. Any other count fails.

## When

Run it after the HT-35 gate and its diagnostic, and before T2R (the director's order). It is light: one process at
a time under nice 10, a few minutes.

## Copy

Copy this folder to the box as `/root/pcbr/tmp/f1_fixture/`, byte for byte. No file in it holds a CR.
- The folder holds `run_f1.sh`, `f1_run.py`, `cases.json`, `boards/` (45 case folders) and the rest.
- Do not put it inside the tag tree. The tag must stay equal to its commit, and the script checks this.
- `f1_run.py` checks the sha256 of every board file against `cases.json` and stops on any difference.

## One command

```
bash /root/pcbr/tmp/f1_fixture/run_f1.sh
```

- The script finds the HT-35 tag itself: the one dir under `/root/pcbr/code` whose `PACKAGE.json` has router
  9c7349085f17… and judge_git 839caa69bd8e…, with a clean judge tree. If it finds none or several, it stops and says
  so. You can then pass the tag as `$1`.
- `$2` sets the output dir. The default is `$PCBR_DATA/runs/box/F1_<tag>`, which must not exist yet.
- Expected time: about 10 minutes, under 30. There are 45 cases. Each runs one S0j, one fab_floor with its KiCad DRC
  and one probe DRC, about 10 to 20 s.
- Exit codes: 0 PASS; 1 FAIL, VOID or PARTIAL; 2 STOP (an input could not be made).

## Outputs

| path | what |
|---|---|
| `F1_<tag>/F1_SUMMARY.md` | the verdict on §1's lines and one table row per case |
| `F1_<tag>/F1_SUMMARY.json` | the same, as data |
| `F1_<tag>/F1_cases.tsv` | one line per case: case, pair kind, d, deficit, intended gap, KiCad's actual (probe and judge DRC), fab_floor_clearance, expected, PASS/FAIL, C2, geometry_ok |
| `F1_<tag>/F1_cases.jsonl` | the full record per case: S0j fields, fab_floor by_type and clearance_drc, every KiCad clearance violation, evaluate_row |
| `F1_<tag>/ENV.json` | tag check, KiCad and pcbnew versions, the PCBR_* variables dropped, start and end times |
| `F1_<tag>/STOP.json` | only when it stopped: the reason |
| `F1_<tag>/src`, `run/boards`, `run/judge`, `probe` | per case: the original board, the routed copy, S0j and fab_floor output, the probe DRC |
| `F1_<tag>.log`, `F1_<tag>.tar.gz` | the log, and the whole output dir packed |

## What to send back

- `F1_<tag>.tar.gz`, which is small.
- The verdict line the script prints last.
- If it stopped, also the last 40 lines of `F1_<tag>.log`.
- Do not change a board or a line, and do not rerun with changes. A stop or a FAIL goes back to the coordinator as
  it is.

## What it does, per case

The steps make each input the way the production judge makes it.

1. **The original board** is the case's `.kicad_pcb` and `.kicad_pro`. They carry the designer clearance as the
   Default net class clearance. There is no `.kicad_dru` and no zone, and the board minimum clearance is 0.
2. **S0j**, the judge-side S0: `ingest.ingest_side(board, run/judge/<case>, id, with_drc=False, mode="ref")`, as
   `box/m5c_s0j.py` runs it. It writes `ingest_report.json` (fab_rule, impedance, fab_bga_regions, fab_via), which is
   fab_floor's `--report`.
3. **The routed board** is the same file, copied to `run/boards/<case>/out.kicad_pcb`.
4. **fab_floor**: `bench.fab_floor(row, wd)`, the call `bench.augment` makes on every signed-off row. It runs with
   `--report`, `--human` and `--project` set to the case board, and without `--router-report`, which only exempts
   via_in_pad. `bench.evaluate_row` then gives the C2 reading.
5. **KiCad's own actual.** It is read from fab_floor's DRC report (`run/judge/<case>/fab_floor/fab_drc/drc.json`) and
   from a probe DRC run at the bound + 2 µm, which reports the pair at every deficit.
   - `geometry_ok` holds when the probe has exactly one clearance violation, on the intended pair, with a text
     actual within 50 nm of the intended gap.
   - If any of the 30 lined cases fails this, the verdict is VOID, not PASS or FAIL.

## The cases (45)

**Pair kinds**
- `tt`: two parallel 0.254 mm tracks.
- `tv45`: a 0.254 mm track at 45° passing the side of a through via, board 0589's kind. The via is about 1.48 mm.
- `tp`: a 0.254 mm track along the long edge of a 1.2 × 0.8 mm SMD rect pad.

**Clearances**
- `d75`: Default class 0.075 mm, a designer value below the floor. The bound is 75 µm.
- `dunset`: Default class 0.04 mm, which is unmakeable and so unset. The bound is the floor, 88.9 µm.
- `x100`: **info only, outside §1.** Default class 0.1 mm, above the floor, so the bound is min(d, F) = 88.9 µm. It
  shows how v7 reads a shortfall under the floor when d > F. From the code, v7's DRC runs at d and its hits count
  against 88.9 µm with no epsilon, so 100 and 400 nm count there. No verdict depends on x100.

**Deficits**
- 100, 400, 600 and 1000 nm, plus 0 nm, the control at exactly the bound, which must count 0.
- So there are 24 lined cases, 6 controls and 15 info cases.

## Geometry

Coordinates are whole nm. `GAPS.txt` lists every intended gap, and `CHECK.txt` holds the plain-Python check:
`check_boards.py` reads the files with `tools/kpcb_lite.py` and recomputes every pair exactly.
- **tt and tp** have exact integer gaps.
- **tv45** cannot have an exact integer gap, because a 45° line through integer points is an irrational distance
  from any integer point. The via sits at (−665 857, +665 857) nm from the foot of the perpendicular. The squared
  centre distance is then exactly 941 664² + 2 (Pell), so the gap is the intended value + 1.06 × 10⁻⁶ nm.
- **tt's track B** leaves its parallel run through 0.2 mm segments. These sit 27 µm farther away, so the near pair
  is the only pair under any bound used.

## Files

`make_boards.py` (writes boards, `cases.json` and `GAPS.txt`) · `check_boards.py` (plain-Python check) ·
`f1_run.py` (the run) · `run_f1.sh` (box wrapper) · `test_f1_fab_floor.py`.

The test joins the judge's tests once F1 passes. It runs groups d75 and dunset on the repo's own tree. It is
skipped without KiCad or with `F1_SKIP=1`, and its skip check starts no process.
