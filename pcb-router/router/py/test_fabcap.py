"""JUDGE_MERGED X1.5 third bullet and X13 (:554), a v7 fix (coordinator, K-L14): bench.evaluate_row reads fab_floor's
own clearance cap flag (the row's fab_floor.clearance_drc.capped; build 2's from fab_floor_build2): capped with a counted
hit, fab_floor_clearance fails; capped with no counted hit, it is "capped, not comparable". Against
test_fixtures/fabcap/expected.json (written before the code).

Runs in a combined tree (judge repo tools/combo_tree.py). No KiCad and no pcbr process.

  venv python -B -I <combo>/router/py/test_fabcap.py
"""
import copy
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
TMP = tempfile.mkdtemp(prefix="fabcap_")
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
os.environ.pop("PCB_JENV", None)
import bench  # noqa: E402
sys.path.insert(1, os.path.join(os.path.dirname(os.path.dirname(HERE)), "harness"))   # the combo tree's harness

EXP = json.load(open(os.path.join(HERE, "test_fixtures", "fabcap", "expected.json"), encoding="utf-8"))
RES = []
KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
        "ref_drc_route_by_type", "ref_drc_capped_types")


def case(name, got, want):
    RES.append((name, got == want, got, want))


def main():
    base = EXP["base_row"]
    for name, c in EXP["rows"].items():
        r = copy.deepcopy(base)
        if c.get("unstable"):   # a board marked "reference unstable": build 2 = the row's own values, fab output build 2
            r["ref_marks"] = ["reference unstable"]
            r.update({"ref2_" + k: copy.deepcopy(base[k]) for k in KEYS})
            r["fab_floor_build2"] = {"fab_floor_version": 7}
            r["fab_floor_by_type_build2"] = copy.deepcopy(base["fab_floor_by_type"])
        for k, v in (c.get("set") or {}).items():
            r[k] = v
        e = bench.evaluate_row(r)
        got = {"c2": e.get("c2"), "c2_not_comparable": e.get("c2_not_comparable"),
               "fab_floor_clearance excess": (e.get("excess_by_type") or {}).get("fab_floor_clearance")}
        if "cause_contains" in c["want"]:
            cause = bench.census_cause(e)
            got["cause_contains"] = c["want"]["cause_contains"] if (cause and c["want"]["cause_contains"] in cause) else cause
        case(name, got, c["want"])
    bad = [x for x in RES if not x[1]]
    for name, ok, got, want in RES:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("test_fabcap %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RES), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
