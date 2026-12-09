"""FX-EVAL: harness/evaluate.py's excess_by_type, cap table, strict_c2 and score's renamed fields (JUDGE_MERGED X1, X2,
X13), drc_compare_form (CAP-L, RULES_GAPS 11-18 01:28) and tools/judge_hard.py's cap imports, against expected.json
(written before the code). No KiCad process: score's
DRC and stats calls are replaced by the fixture's canned results. K cases (K, 11-17; AUDIT_MERGED M50, X1.5's first
bullet): a type capped on our board with no error listed, whose board rules can give it severity error, is "capped, not
comparable"; the rules are read beside the board run_drc checks and recorded on the row (drc_rule_severity).

  venv python -B -I tools/fixtures/eval/run_fx.py [--main D:\\fuether\\pcb-route]
--main: a tree with router\\py and constraints\\ (read only; judge_hard imports pcbr_io and hardrules from there).
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "harness"))
RESULTS = []


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def _two(rs):
    """the two keys X1.5 reads from a rule_severity record"""
    return {k: rs.get(k) for k in ("setup", "dru_severity_error")} if isinstance(rs, dict) else rs


def _files(d, stem, pro, dru):
    """<d>/<stem>.kicad_pro (a dict as JSON, a string as written, None: no file) and <d>/<stem>.kicad_dru"""
    os.makedirs(d, exist_ok=True)
    for ext, v in ((".kicad_pro", pro), (".kicad_dru", dru)):
        if v is not None:
            with open(os.path.join(d, stem + ext), "w", encoding="utf-8") as f:
                f.write(v if isinstance(v, str) else json.dumps(v))
    return os.path.join(d, stem + ".kicad_pro"), os.path.join(d, stem + ".kicad_dru")


def m50(E, exp):
    """K cases (AUDIT_MERGED M50, final JM X1.5 first bullet): the board's own rule severities, read beside the board
    run_drc checks, recorded on the row, and read by excess_by_type for a type capped on our board with no error listed."""
    import tempfile
    sec = [k for k in exp if k.startswith("K_board_rule_severity")][0]
    for name, c in exp[sec].items():
        d = tempfile.mkdtemp(prefix="fx_eval_m50_")
        pro, dru = _files(d, "x", c["pro"], c["dru"])
        try:
            got = _two(E.board_rule_severity(pro, dru))
        except Exception as ex:  # noqa: BLE001  (before the code: no such function)
            got = "error %r" % (ex,)
        case(name, got, c["want"])
    c = exp[[k for k in exp if k.startswith("K_run_drc_rule_severity")][0]]
    d = tempfile.mkdtemp(prefix="fx_eval_m50_drc_")
    _files(d, "x", c["pro"], c["dru"])
    open(os.path.join(d, "x.kicad_pcb"), "w").close()

    class FakeStep:
        @staticmethod
        def run(step, cmd, reports=(), **kw):
            with open(reports[0], "w", encoding="utf-8") as f:
                json.dump({"violations": [], "unconnected_items": []}, f)
            return "", ""
    real = (E._kstep, E.route_uuids)
    E._kstep, E.route_uuids = (lambda: FakeStep), (lambda board: set())
    try:
        got = _two(E.run_drc(os.path.join(d, "x.kicad_pcb"), workdir=d).get("rule_severity"))
    except Exception as ex:  # noqa: BLE001
        got = "error %r" % (ex,)
    finally:
        E._kstep, E.route_uuids = real
    case("K16 M50 run_drc records the rules beside the board", got, c["want"])
    c = exp[[k for k in exp if k.startswith("K_score_rule_severity")][0]]
    s = exp["score"]
    real = (E.run_drc, E.board_stats)
    E.run_drc = lambda routed, refill=True, workdir=None: dict(s["drc"], rule_severity=c["rule_severity"])
    E.board_stats = lambda routed, workdir=None: dict(s["stats"])
    try:
        row = E.score("x.kicad_pcb", s["ref"], {"unconnected": 10}, workdir=os.path.join(HERE, "_unused"))
    finally:
        E.run_drc, E.board_stats = real
    case("K17 M50 score writes drc_rule_severity", row.get("drc_rule_severity"), c["rule_severity"])


def cap_view(E, exp):
    """CAP-L (RULES_GAPS 11-18 01:28; coordinator 01:3x-01:5x): evaluate.drc_compare_form, the form in which the judge
    compares DRC per-type counts for equality (J3's pins/pin_tool.py drc_compare_form, pin1 bc5523d, the same form):
    every count of a type capped under X13.2 is the token "capped"; below its limit a count stays its number."""
    sec = exp[[k for k in exp if k.startswith("cap_view")][0]]
    fn = getattr(E, "drc_compare_form", None)
    case("cap_view token CAPPED", getattr(E, "CAPPED", None), sec["token"])
    for name, c in sec["equal"].items():
        try:
            forms = [json.dumps(fn(s), sort_keys=True) for s in c["sets"]]
            got = len(set(forms)) == 1
        except Exception as ex:  # noqa: BLE001  (before the code: no such function)
            got = "error %r" % (ex,)
        case("cap_view equal " + name, got, c["want"])
    for name, c in sec["view"].items():
        try:
            got = fn(c["in"])
        except Exception as ex:  # noqa: BLE001
            got = "error %r" % (ex,)
        case("cap_view " + name, got, c["want"])


def main(argv):
    main_tree =argv[argv.index("--main") + 1] if "--main" in argv else r"D:\fuether\pcb-route"
    if os.name == "nt":   # the director's 11-16 17:2x PC rule (kicad_env.private_config): a private pair for the faked step
        import tempfile
        p = tempfile.mkdtemp(prefix="fx_eval_kcfg_")
        os.environ["KICAD_CONFIG_HOME"] = os.path.join(p, "config", "kicad")
        os.environ["KICAD_CACHE_HOME"] = os.path.join(p, "cache", "kicad")
        os.makedirs(os.path.join(p, "config", "kicad", "9.0"))   # RULES_GAPS 18:18: the config names its language
        with open(os.path.join(p, "config", "kicad", "9.0", "kicad_common.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"system": {"language": "简体中文"}}) + "\n")
    import evaluate as E
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    for name, c in exp["excess_by_type"].items():
        r = E.excess_by_type(c["ours"], c["human"])
        w = c["want"]
        case(name + ": excess_by_type", r["excess_by_type"], w["excess_by_type"])
        case(name + ": not_comparable", r["not_comparable"], w["not_comparable"])
        case(name + ": split_missing", r["split_missing"], w["split_missing"])
        case(name + ": c2 part holds", r["c2"], w["c2"])
    for name, c in exp["capped_types"].items():
        case("capped_types " + name, E.capped_types(c["by_type"], c["unconnected"]), c["want"])
    for k, v in exp["limits"].items():
        case("limit " + k, getattr(E, k), v)
    for name, c in exp["strict_c2"].items():
        cnt = c["counts"]
        fn = (lambda cnt=cnt: (cnt[0], cnt[1])) if cnt else None
        verdict, d = E.strict_c2(c["ours"], c["human"], fn)
        case(name, verdict, c["want"])
        if c.get("want_pcbr_printed"):
            case(name + ": pcbr counts printed", "pcbr" in d, True)
    s = exp["score"]
    real = (E.run_drc, E.board_stats)
    E.run_drc = lambda routed, refill=True, workdir=None: dict(s["drc"])
    E.board_stats = lambda routed, workdir=None: dict(s["stats"])
    try:
        row = E.score("x.kicad_pcb", s["ref"], {"unconnected": 10}, workdir=os.path.join(HERE, "_unused"))
    finally:
        E.run_drc, E.board_stats = real
    for k, v in s["want_keys"].items():
        case("score %s" % k, row.get(k), v)
    for k in s["absent_keys"]:
        case("score has no %s" % k, k in row, False)
    # X13.2 inside run_drc: the KiCad step is faked (no process), its report written from the case's counts
    key = [k for k in exp if k.startswith("run_drc_capped")]
    if key:
        rc = exp[key[0]]

        class FakeStep:
            @staticmethod
            def run(step, cmd, reports=(), **kw):
                viol = [{"severity": k.split(":", 1)[0], "type": k.split(":", 1)[1], "items": []}
                        for k, n in rc["counts"].items() for _ in range(n)]
                with open(reports[0], "w", encoding="utf-8") as f:
                    json.dump({"violations": viol, "unconnected_items": [{}] * rc["unconnected"]}, f)
                return "", ""
        real2 = (E._kstep, E.route_uuids)
        E._kstep, E.route_uuids = (lambda: FakeStep), (lambda board: set())
        import tempfile
        try:
            got = E.run_drc("x.kicad_pcb", workdir=tempfile.mkdtemp(prefix="fx_eval_drc_"))["capped_types"]
        finally:
            E._kstep, E.route_uuids = real2
        case("run_drc capped_types per type total", sorted(got), rc["want"])
    else:
        case("run_drc capped case present", False, True)
    m50(E, exp)
    cap_view(E, exp)
    sys.path.insert(1, os.path.join(main_tree, "constraints"))
    sys.path.insert(2, os.path.join(main_tree, "router", "py"))
    sys.path.insert(0, os.path.join(ROOT, "tools"))
    import judge_hard as J
    jh = exp["judge_hard_imports"]
    case("judge_hard CAP_DEFAULT", J.CAP_DEFAULT, jh["CAP_DEFAULT"])
    case("judge_hard CAP_BY_TYPE", J.CAP_BY_TYPE, jh["CAP_BY_TYPE"])
    case("judge_hard is_capped clearance 499", J.is_capped({"clearance": 499}, "clearance"), jh["is_capped clearance 499"])
    case("judge_hard is_capped clearance 498", J.is_capped({"clearance": 498}, "clearance"), jh["is_capped clearance 498"])
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-EVAL %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-EVAL FAIL: %r" % (ex,))
        sys.exit(1)
