"""FX-FIRSTROW: the readers a future step runs read an id's FIRST row (JUDGE_MERGED 5.3, JM:330 "Where an id has more than
one row, the first is the row"; coordinator 11-17 14:1x on J's line 39, item 1: readers that any table, v2 round, pin,
Q2 self-test, 1.11 / 1.12, ROLES retest, 7-board re-sign or the L0 pack line runs again read the first row, by F7).
Against expected.json, written before the code. Light: no KiCad, no pcbr; nothing outside --work is written.

  venv python -B -I tools/fixtures/firstrow/run_fx.py [--work DIR]

- tools/hardtier_table.py (a table): run on a copy of itself and tools/summarize_rows.py in a new tree whose
  hardtier/ref_table.jsonl and baseline/fr_hard_rows.jsonl hold a board twice; the table shows each board's first row
  and lists the later rows it did not read.
- tools/judge_hard_runs.py (1.11 / 1.12 run judge_hard; its report reads pos / neg / fr / capc2 jsonl): the reader
  the report calls (first_rows, before the fix latest), taken from the file with ast and run alone on a jsonl holding a
  (rows, slug) twice; and no call of a last-row reader is left in the file.
- box/rejudge_l0.py read_rows (the scored rejudge after the pin): on a set whose rows.jsonl holds b1 twice, the first
  row's orig and the id order of first appearance.
"""
import ast
import json
import os
import shutil
import subprocess
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
ARGV = sys.argv[1:]
WORK = os.path.abspath(ARGV[ARGV.index("--work") + 1]) if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_firstrow_")
if os.path.exists(WORK) and os.listdir(WORK):
    sys.exit("FX-FIRSTROW: --work must be new or empty: %s" % WORK)
os.makedirs(WORK, exist_ok=True)
EXP = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
RES = []


def case(name, got):
    RES.append((name, got == EXP[name], got, EXP[name]))


def wl(p, rows):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")


# ---- tools/hardtier_table.py
T = os.path.join(WORK, "ht")
os.makedirs(os.path.join(T, "tools"))
for n in ("hardtier_table.py", "summarize_rows.py"):
    shutil.copy2(os.path.join(R, "tools", n), os.path.join(T, "tools", n))
REF1 = {"slug": "s1", "layers": 2, "pads": 111, "nets": 7, "vias": 3, "wl_mm": 4000.0, "drc_saved": {"errors": 5}}
REF2 = dict(REF1, pads=999, vias=88)
wl(os.path.join(T, "hardtier", "ref_table.jsonl"),
   [REF1, {"slug": "s2", "layers": 4, "pads": 222, "nets": 9, "vias": 4, "wl_mm": 5000.0, "drc_saved": {"errors": 0}}, REF2])
FR1 = {"id": "Hs1", "error": "first-fr-error", "fr_unrouted": 12, "time_s": 3600}
FR2 = {"id": "Hs1", "error": "second-fr-error", "fr_unrouted": 34, "time_s": 60}
wl(os.path.join(T, "baseline", "fr_hard_rows.jsonl"), [FR1, FR2])
out_md = os.path.join(WORK, "ht_table.md")
p = subprocess.run([sys.executable, "-B", "-I", os.path.join(T, "tools", "hardtier_table.py"), out_md],
                   capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120)
md = open(out_md, encoding="utf-8").read() if os.path.exists(out_md) else ""
s1 = [ln for ln in md.splitlines() if ln.startswith("| s1 |")]
case("hardtier_table: runs (rc 0, one s1 line)", {"rc": p.returncode, "s1_lines": len(s1)})
case("hardtier_table: s1 shows the first ref_table row (pads 111, vias 3), not the later one (999, 88)",
     {"first": bool(s1) and "| 111 |" in s1[0] and "| 3 |" in s1[0], "later": bool(s1) and ("999" in s1[0] or "| 88 |" in s1[0])})
case("hardtier_table: s1 shows the first Freerouting row (first-fr-error), not the later one",
     {"first": bool(s1) and "first-fr-error" in s1[0], "later": bool(s1) and "second-fr-error" in s1[0]})
case("hardtier_table: the later rows it did not read are listed (ref_table s1 row 3, fr_hard_rows s1 row 2)",
     {"ref": "ref_table.jsonl: s1 row 3" in md, "fr": "fr_hard_rows.jsonl: s1 row 2" in md})

# ---- tools/judge_hard_runs.py
src = open(os.path.join(R, "tools", "judge_hard_runs.py"), encoding="utf-8").read()
tree = ast.parse(src)
fns = {n.name: n for n in tree.body if isinstance(n, ast.FunctionDef)}
name = "first_rows" if "first_rows" in fns else "latest"
ns = {"json": json, "os": os}
exec(compile(ast.Module(body=[fns[name]], type_ignores=[]), "judge_hard_runs.py", "exec"), ns)
jl = os.path.join(WORK, "jhr", "pos.jsonl")
wl(jl, [{"rows": "A", "slug": "s1", "n": 1}, {"rows": "A", "slug": "s2", "n": 2}, {"rows": "A", "slug": "s1", "n": 3},
        {"rows": "B", "slug": "s1", "n": 4}])
got = ns[name](jl)
case("judge_hard_runs: the report's reader keeps each (rows, slug)'s first line, in order of first appearance",
     [r["n"] for r in got])
calls = sorted({n.func.id for n in ast.walk(tree) if isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                and n.func.id in ("latest", "first_rows")})
case("judge_hard_runs: the report calls first_rows only (no latest left)", calls)

# ---- box/rejudge_l0.py read_rows
sys.path.insert(0, os.path.join(R, "box"))
import rejudge_l0 as RJ  # noqa: E402  (stdlib imports only at module level)
sd = os.path.join(WORK, "rj_set")
wl(os.path.join(sd, "rows.jsonl"), [{"id": "b1", "orig": "first.kicad_pcb"}, {"id": "b2", "orig": "b2.kicad_pcb"},
                                    {"id": "b1", "orig": "later.kicad_pcb"}])
rows, order = RJ.read_rows(sd)
case("rejudge_l0.read_rows: b1's row is its first (orig first.kicad_pcb), the order is first appearance",
     {"b1": rows["b1"]["orig"], "order": order})

with open(os.path.join(WORK, "observed.json"), "w", encoding="utf-8") as f:
    json.dump({n: g for n, _, g, _ in RES}, f, indent=1)
bad = [r for r in RES if not r[1]]
for n, ok, g, w in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", n, "" if ok else " (got %s, want %s)" % (json.dumps(g), json.dumps(w))))
print("FX-FIRSTROW %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
