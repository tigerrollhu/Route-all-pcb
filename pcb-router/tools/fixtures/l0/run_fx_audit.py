"""FX-L0 audit cases (J2, 11-16): tools/l0_table.py against expected_audit.json (written before the code). Judge fixture;
not a reading of any arm. Link 1 only: no Q1 input and no Q1 key (coordinator 18:03); the Q1 cases stay in run_fx.py.

  venv python -B -I tools/fixtures/l0/run_fx_audit.py [--work DIR]      exit 0 PASS, 1 FAIL; one line per case

Every case runs in its own try: code that is not built yet (a missing name, an unknown option) is that case's FAIL.
The end-to-end runs write under --work (default: a new temp folder); nothing is deleted.
"""
import contextlib
import io
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
TOOLS = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, TOOLS)
import l0_table as L  # noqa: E402

RESULTS = []
E2E = os.path.join(HERE, "e2e_audit")


def case(name, fn, want):
    try:
        got = fn()
        ok = got == want
    except BaseException as ex:  # noqa: BLE001  (SystemExit of an unknown option included)
        got, ok = "raised %r" % (ex,), False
    RESULTS.append((name, ok, got, want))


class StubBench:
    @staticmethod
    def stale_rows(rr):
        return {"before_v7": [b for b in rr if b.startswith("s")], "no_fab": [b for b in rr if b.startswith("k")]}


def capped_row():
    return {"id": "x", "kinds": [], "_e": {"c1": True, "c2": False, "c3": True, "c5": True, "all4": False,
                                           "cause": "capped, not comparable (error:clearance)"}}


def run_main(argv):
    """-> (rc, res or None, md or None); raises what main raises."""
    out = argv[1]
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        rc = L.main(argv)
    res = md = None
    if os.path.exists(os.path.join(out, "L0_TABLE.json")):
        res = json.load(open(os.path.join(out, "L0_TABLE.json"), encoding="utf-8"))
    if os.path.exists(os.path.join(out, "L0_TABLE.md")):
        md = open(os.path.join(out, "L0_TABLE.md"), encoding="utf-8").read()
    return rc, res, md


def e2e_cases(label, E, run):
    """run: () -> (rc, res, md), called once; every case reads its result."""
    box = {}

    def get():
        if "r" not in box:
            try:
                box["r"] = run()
            except BaseException as ex:  # noqa: BLE001
                box["r"] = ex
        if isinstance(box["r"], BaseException):
            raise box["r"]
        return box["r"]
    if "PW-679 boards" in E:
        case("%s PW-679 boards" % label, lambda: get()[1]["tiers"]["PW-679"]["OLD"]["boards"], E["PW-679 boards"])
    if "D3-C (hard) boards" in E:
        case("%s D3-C boards" % label, lambda: get()[1]["tiers"]["D3-C (hard)"]["OLD"]["boards"], E["D3-C (hard) boards"])
    for key in ("a_pass", "b_beats", "c3star"):
        for arm, v in (E.get(key) or {}).items():
            case("%s %s %s" % (label, key, arm), lambda key=key, arm=arm: get()[1]["tiers"]["PW-679"][arm][key], v)
    if "c2_drc_clean NEW (M61 control)" in E:
        case("%s M61 c2_drc_clean NEW (control)" % label, lambda: get()[1]["tiers"]["PW-679"]["NEW"].get("c2_drc_clean"),
             E["c2_drc_clean NEW (M61 control)"])
    for key in ("stale", "human_informed", "machine", "pin_marks", "c2_not_comparable"):
        if key in E:
            case("%s %s" % (label, key), lambda key=key: get()[1].get(key), E[key])
    if "rc" in E:
        case("%s return code" % label, lambda: get()[0], E["rc"])
    for s in E.get("md_contains", []):
        case("%s md contains %r" % (label, s), lambda s=s: s in (get()[2] or ""), True)
    for s in E.get("md_lacks", []):
        case("%s md lacks %r" % (label, s), lambda s=s: s not in (get()[2] or "x" + s), True)


def main(argv):
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fxl0a_")
    os.makedirs(work, exist_ok=True)
    exp = json.load(open(os.path.join(HERE, "expected_audit.json"), encoding="utf-8"))
    U = exp["unit"]
    old = L.BENCH
    L.BENCH = StubBench
    k = "U1 M49 AM:694 stale_ids leaves out a kind-6 row that bench.stale_rows lists"
    case(k, lambda: L.stale_ids({"k6": {"id": "k6", "kinds": ["missing measure"]}, "s1": {"id": "s1", "kinds": []}}),
         U[k]["want"])
    L.BENCH = old
    k = "U2 M61 AM:744 a capped-not-comparable row carries no own-failure kind"
    case(k, lambda: L.own_failure(capped_row()), U[k]["want"])
    k = "U3 M61 AM:744 a capped-not-comparable row is not (a)"
    case(k, lambda: L.ok(capped_row()), U[k]["want"])
    k = "U4 M58 AM:731 a W on C3 when the pins' wl_ref_trim_mm differ reads T"
    case(k, lambda: L.a1("W", L.reads_moved("c3", ["wl_ref_trim_mm"])), U[k]["want"])
    k = "U5 M58 AM:731 a W on C1 when only the pins' wl_ref_trim_mm differs stands"
    case(k, lambda: L.a1("W", L.reads_moved("c1", ["wl_ref_trim_mm"])), U[k]["want"])
    k = "U6 M58 AM:731 an L stands"
    case(k, lambda: L.a1("L", True), U[k]["want"])
    rm = [v for kk, v in exp.items() if kk.startswith("reads_moved")][0]
    for measure, fields, want in rm:
        case("M58 reads_moved(%s, %s)" % (measure, fields), lambda m=measure, f=fields: L.reads_moved(m, f), want)

    base = [os.path.join(E2E, "runs"), None, "--pw", "OLD", "NEW", "NEWN", "--code", os.path.join(E2E, "code"),
            "--d3", os.path.join(E2E, "d3.json"), "--pwt", os.path.join(E2E, "pwt.json"),
            "--pack", "TESTPACK", "--pin", "PX", "--env-id", "TESTENV", "--script-commit", "fixture"]

    def argv_for(name, extra=()):
        a = list(base)
        a[1] = os.path.join(work, name)
        if os.path.exists(a[1]):
            raise SystemExit("exists " + a[1] + " (give a new --work)")
        return a + list(extra)
    e2e_cases("e2e no pin (M16, M14, M49, M61)", exp["e2e_no_pin"], lambda: run_main(argv_for("no_pin")))
    e2e_cases("e2e pin (M12, M46 U)", exp["e2e_pin"], lambda: run_main(argv_for(
        "pin", ["--pin-manifest", os.path.join(E2E, "pins", "REF_PIN_PX.json")])))

    def invalid():
        import valid as VA   # tools/ is on sys.path
        reads = [os.path.join(E2E, "runs", s, "rows.jsonl") for s in ("OLD", "NEW", "NEWN")]
        vf = os.path.join(work, "valid_fail.json")
        with open(vf, "w", encoding="utf-8") as f:
            json.dump({"verdict": "FAIL", "checks": {c: {"ok": c != VA.CHECKS[0], "problems": [] if c != VA.CHECKS[0] else ["fixture"]}
                                                     for c in VA.CHECKS},
                       "inputs": {VA.norm(x): VA.sha256_file(x) for x in reads}}, f)
        return run_main(argv_for("invalid", ["--valid", vf]))
    e2e_cases("e2e invalid (M24)", exp["e2e_invalid"], invalid)

    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-L0 audit %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001  (code not built yet, or broken: a FAIL, never a pass)
        import traceback
        traceback.print_exc()
        print("FX-L0 audit FAIL: %r" % (ex,))
        sys.exit(1)
