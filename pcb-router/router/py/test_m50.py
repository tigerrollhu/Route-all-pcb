"""AUDIT_MERGED M50 (final JUDGE_MERGED X1.5, first bullet), router side: bench.evaluate_row hands the row's
drc_rule_severity (the board rules beside our board, recorded by evaluate.run_drc / score) to evaluate.excess_by_type,
so a type capped on our board with no error listed is "capped, not comparable" when those rules can give it severity
error; signoff's own C2 call passes the same record. Against test_fixtures/m50/expected.json (written before the code).

Runs in a combined tree (judge repo tools/combo_tree.py). No KiCad and no pcbr process.

  venv python -B -I <combo>/router/py/test_m50.py
"""
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="m50_")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
os.environ.pop("PCB_JENV", None)
import bench  # noqa: E402
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(HERE)), "harness"))   # the combo tree's harness

EXP = json.load(open(os.path.join(HERE, "test_fixtures", "m50", "expected.json"), encoding="utf-8"))
RES = []


def case(name, got, want):
    RES.append((name, got == want, got, want))


def main():
    base = EXP["base_row"]
    for name, c in EXP["rows"].items():
        r = dict(base)
        r.update(c.get("set") or {})
        for k in c.get("drop") or []:
            r.pop(k, None)
        e = bench.evaluate_row(r)
        got = {"c2": e.get("c2"), "c2_not_comparable": e.get("c2_not_comparable")}
        if "cause_contains" in c["want"]:
            cause = bench.census_cause(e)
            got["cause_contains"] = c["want"]["cause_contains"] if (cause and c["want"]["cause_contains"] in cause) else cause
        case(name, got, c["want"])
    src = open(os.path.join(HERE, "signoff.py"), encoding="utf-8").read()
    for name, needle in EXP["signoff_source"].items():
        case(name, needle in src, True)
    bad = [x for x in RES if not x[1]]
    for name, ok, got, want in RES:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("test_m50 %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RES), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
