"""FX-L0: tools/l0_table.py against expected.json (written before the code). Judge fixture; not a reading of any arm.

  venv python -B -I tools/fixtures/l0/run_fx.py      exit 0 PASS, 1 FAIL; one line per case
"""
import contextlib
import io
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, TOOLS)
import l0_table as L  # noqa: E402

RESULTS = []


def case(name, got, want):
    ok = got == want
    RESULTS.append((name, ok, got, want))


def main():
    rows = json.load(open(os.path.join(HERE, "rows.json"), encoding="utf-8"))
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    R = rows["rows"]
    for k, want in exp["ok"].items():
        case("ok %s" % k, L.ok(R[k]), want)
    for k, want in exp["c3s"].items():
        case("c3s %s" % k, L.c3s(R[k]), want)
    for k, want in exp["beats"].items():
        case("beats %s" % k, L.beats(R[k]), want)
    for k, want in exp["kinds_of"].items():
        case("kinds_of %s" % k, L.kinds_of(R[k]), want)
    for k, want in exp["signoff_field_all4"].items():
        case("signoff_field %s" % k, L.signoff_field(R[k], "all4"), want)
    try:
        L.crit({"id": "x"}, "all4")
        raised = False
    except Exception:  # noqa: BLE001
        raised = True
    case("crit without _e raises", raised, exp["crit_without_e_raises"])
    case("not_comparable removed", not hasattr(L, "not_comparable"), exp["not_comparable_removed"])
    p = rows["paired"]
    got = L.paired(p["a"], p["b"], p["ids"])
    want = dict(exp["paired"])
    lo = want.pop("left_out_ids")
    for k, v in want.items():
        case("paired %s" % k, got.get(k), v)
    case("paired left_out ids", sorted((got.get("left_out") or {}).keys()), lo)
    for W, Lc in rows["lines"]:
        g = [L.go2(W, Lc), L.near15(W, Lc), L.kill2(W, Lc), L.lclause(W, Lc)]
        case("lines %d,%d" % (W, Lc), g, exp["lines"]["%d,%d" % (W, Lc)])
    try:
        L.go2(4.0, 0)
        refused = False
    except TypeError:
        refused = True
    case("lines refuse a float", refused, exp["lines_refuse_float"])
    for k, want in exp["a1"].items():
        o, m = k.split(",")
        case("a1 %s" % k, L.a1(o, m == "true"), want)

    class StubBench:
        @staticmethod
        def stale_rows(rr):
            return {"before_v7": [b for b in rr if b.startswith("s")], "pre_landing": []}
    old = L.BENCH
    L.BENCH = StubBench
    case("stale ids from bench.stale_rows", L.stale_ids({"s1": {}, "x1": {}}), exp["stale_ids_from_bench"])
    L.BENCH = old
    # end to end: main() on the e2e set with the stub code package
    e2e = os.path.join(HERE, "e2e")
    out = tempfile.mkdtemp(prefix="fxl0_")
    try:
        argv = [os.path.join(e2e, "runs"), out, "--pw", "OLD", "NEW", "NEWN", "--code", os.path.join(e2e, "code"),
                "--d3", os.path.join(e2e, "d3.json"), "--pwt", os.path.join(e2e, "pwt.json"),
                "--pack", "TESTPACK", "--pin", "TESTPIN", "--env-id", "TESTENV", "--script-commit", "fixture"]
        with contextlib.redirect_stdout(io.StringIO()):
            L.main(argv)
        res = json.load(open(os.path.join(out, "L0_TABLE.json"), encoding="utf-8"))
        md = open(os.path.join(out, "L0_TABLE.md"), encoding="utf-8").read()
        E = exp["e2e"]
        for k, v in E["provenance"].items():
            case("e2e provenance %s" % k, res["provenance"].get(k), v)
        for key in ("a_pass", "b_beats", "c3star"):
            for arm, v in E[key].items():
                case("e2e %s %s" % (key, arm), res["tiers"]["PW-679"][arm].get(key), v)
        case("e2e wall_backstop_as_run", res["wall_backstop_as_run"], E["wall_backstop_as_run"])
        case("e2e backstop_in_a", res.get("backstop_in_a"), E["backstop_in_a"])
        case("e2e stale", res.get("stale"), E["stale"])
        case("e2e lines_2_7 verdict", str(res["lines_2_7"]["verdict"]).startswith(E["lines_2_7_verdict_prefix"]), True)
        for s in E["md_contains"]:
            case("e2e md contains %r" % s, s in md, True)
        try:
            with contextlib.redirect_stderr(io.StringIO()):
                L.main(argv + ["--row-fields"])
            refused = False
        except SystemExit as ex:
            refused = ex.code == 2
        case("e2e --row-fields refused", refused, E["row_fields_refused"])
        case("e2e drc_exclusions_emptied (Q1 1.8)", res.get("drc_exclusions_emptied"), E["drc_exclusions_emptied"])
        case("e2e md names the Q1 count", E["md_contains_q1"] in md, True)
        # JUDGE_MERGED 5.1: the read-out checks valid.py's file against the rows files it reads
        V = E["validity (JUDGE_MERGED 5.1)"]
        case("e2e validity line without --valid", V["none_line"] in md, True)
        import valid as VA   # tools/ is on sys.path (TOOLS)
        reads = [os.path.join(e2e, "runs", s, "rows.jsonl") for s in ("OLD", "NEW", "NEWN")]

        def vfile(name, verdict, paths):
            p = os.path.join(out, name)
            with open(p, "w", encoding="utf-8") as f:
                json.dump({"verdict": verdict, "checks": {c: {"ok": verdict == "PASS", "problems": []} for c in VA.CHECKS},
                           "inputs": {VA.norm(x): VA.sha256_file(x) for x in paths}}, f)
            return p
        for label, vf, rc_key, line_key in (
                ("FAIL file", vfile("vf.json", "FAIL", reads), "fail_rc", "fail_line"),
                ("PASS file", vfile("vp.json", "PASS", reads), "pass_rc", "pass_line"),
                ("PASS file missing one rows file", vfile("vu.json", "PASS", reads[:2]), "uncovered_rc", "fail_line")):
            o2 = os.path.join(out, label.replace(" ", "_"))
            with contextlib.redirect_stdout(io.StringIO()):
                rc = L.main([o if o != out else o2 for o in argv] + ["--valid", vf])
            md2 = open(os.path.join(o2, "L0_TABLE.md"), encoding="utf-8").read()
            case("e2e --valid %s: return code" % label, rc, V[rc_key])
            case("e2e --valid %s: md line" % label, V[line_key] in md2, True)
            case("e2e --valid %s: verdict table %s" % (label, "absent" if V[line_key] == V["fail_line"] else "present"),
                 V["fail_has_no"] in md2, V[line_key] != V["fail_line"])
    finally:
        shutil.rmtree(out, ignore_errors=True)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-L0 %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main())
    except Exception as ex:  # noqa: BLE001  (code not built yet, or broken: a FAIL, never a pass)
        import traceback
        traceback.print_exc()
        print("FX-L0 FAIL: %r" % (ex,))
        sys.exit(1)
