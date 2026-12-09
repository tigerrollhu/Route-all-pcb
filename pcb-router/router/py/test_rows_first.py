"""bench.load_rows reads an id's FIRST row (JUDGE_MERGED 5.3, JM:330 "Where an id has more than one row, the first is
the row"; coordinator 11-17 13:1x, a v2 F7 fix: the last row used to win), and the later rows are listed
(bench.later_rows; write_tables puts them in CENSUS.md). L's test, written before the code; expected values inline.

  venv python -I test_rows_first.py [py dir]

No KiCad, no pcbr; a temp dir (small) stays in place.
"""
import importlib.util
import inspect
import json
import os
import sys
import tempfile

ARGV = sys.argv[1:]
PY = os.path.abspath(ARGV[0]) if ARGV else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
spec = importlib.util.spec_from_file_location("bench_under_test", os.path.join(PY, "bench.py"))
bench = importlib.util.module_from_spec(spec)
spec.loader.exec_module(bench)

RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


d = tempfile.mkdtemp(prefix="rows_first_")
p = os.path.join(d, "rows.jsonl")
with open(p, "w", encoding="utf-8", newline="\n") as f:
    for r in ({"id": "b1", "unconnected": 0, "n": 1}, {"id": "b2", "unconnected": 3, "n": 2},
              {"id": "b1", "unconnected": 7, "n": 3}, {"no_id": True}, {"id": "b3", "unconnected": 1, "n": 4},
              {"id": "b1", "unconnected": 9, "n": 5}):
        f.write(json.dumps(r) + "\n")
rows, order = bench.load_rows(p)
case("load_rows: the first row of each id", {i: r.get("n") for i, r in rows.items()}, {"b1": 1, "b2": 2, "b3": 4})
case("load_rows: the order of first appearance", order, ["b1", "b2", "b3"])
lr = getattr(bench, "later_rows", None)
case("later_rows: the rows after each id's first, in file order",
     {i: [r.get("n") for r in rs] for i, rs in lr(p).items()} if lr else None, {"b1": [3, 5]})
case("later_rows: a file with one row per id", lr(os.path.join(d, "none.jsonl")) if lr else None, {})
case("write_tables lists the later rows", "later_rows(" in inspect.getsource(bench.write_tables), True)

bad = [x for x in RES if not x[1]]
for name, ok, got, want in RES:
    print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
print("TEST-ROWS-FIRST %s: %d cases, %d failed (temp %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), d))
sys.exit(1 if bad else 0)
