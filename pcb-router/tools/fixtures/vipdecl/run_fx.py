"""FX-VIPDECL: the via-in-pad declaration a row's exemptions read comes from the pin (AUDIT_MERGED M44 D; final
JUDGE_MERGED 1.2, 1.10, 5.8; v2 F7), against expected.json, written before the code. Light: no KiCad, no pcbr.

  venv python -B -I tools/fixtures/vipdecl/run_fx.py [--router D:\\fuether\\pcb-route\\router_link1\\py] [--work DIR]
--router: the router's py dir whose bench.py is tested (read only; its ingest.py gives judge_dir_for).
tools/fab_floor.py is loaded with stand-in pcbnew / kquiet / ingest / kpcb_lite / vip_kind modules (only its pure
functions and its main's source are tested); harness/evaluate.py with a stand-in KiCad step; bench.py with a stand-in
evaluate; box/pinseed.py as it is.
"""
import copy
import hashlib
import importlib.util
import inspect
import json
import os
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RESULTS = []
LABEL = "requires filled via-in-pad (POFV)"   # the stand-in ingest's VIP_POFV_LABEL


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def wjson(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def stand_ins():
    out = {n: types.ModuleType(n) for n in ("kquiet", "pcbnew", "kpcb_lite", "vip_kind")}
    ing = types.ModuleType("ingest")
    ing.FAB_FLOOR_NM, ing.FAB_FLOOR_BGA_NM, ing.FAB_PAIR_NECK_TOL_NM = 88900, 76200, 500000
    ing.VIP_POFV_LABEL = LABEL

    def nothing(*a, **k):
        return None
    ing.designer_unset = ing.is_neck = ing.neck_tol = nothing
    out["ingest"] = ing
    return out


def norm(p):
    return os.path.normcase(os.path.abspath(p)) if p else p


def main(argv):
    router = argv[argv.index("--router") + 1] if "--router" in argv else r"D:\fuether\pcb-route\router_link1\py"
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_vipdecl_")
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    names = ("kquiet", "pcbnew", "kpcb_lite", "vip_kind", "ingest")
    saved = {k: sys.modules.get(k) for k in names}
    sys.modules.update(stand_ins())
    try:
        FF = load("fab_floor_fx", os.path.join(ROOT, "tools", "fab_floor.py"))
    finally:
        for k, v in saved.items():
            if v is not None:
                sys.modules[k] = v
            else:
                sys.modules.pop(k, None)
    BS0 = {"filling": False, "capping": False, "filled_capped": False}
    BS1 = {"filling": True, "capping": True, "filled_capped": True}
    RR = {"via_in_pad": {"fp_field": ["U2"], "board_setup": dict(BS1), "board_setup_all_fps": True, "switch": True,
                         "bga_packages": [{"ref": "U1", "pads": 100, "was_vip": False, "label": LABEL},
                                          {"ref": "U5", "pads": 64, "was_vip": False, "label": "other"}]},
          "fab_rule": {}}
    RR_OFF = copy.deepcopy(RR)
    RR_OFF["via_in_pad"]["switch"] = False
    RR_NOBLOCK = {"fab_rule": {}}
    DECL = {"fp_field": ["U3"], "board_setup": dict(BS0)}
    DECL_ALL = {"fp_field": ["U3"], "board_setup": dict(BS1)}
    BLOCK = {"fp_field": ["U3"], "board_setup": dict(BS0), "fab_bga_regions": ["U1", "U5"]}
    # fab_floor.vip_state(rr, decl)
    V = exp["vip_state"]

    def vs(rr, decl, key):
        want = V[key]
        try:
            st = FF.vip_state(rr, decl)
        except Exception as ex:  # noqa: BLE001  (before the code: vip_state takes the router report only)
            st = {"raised": repr(ex)}
        case("vip_state: " + key, {k: st.get(k) for k in want}, want)
    vs(RR, DECL, "router report with PCBR_VIP labels and its own declarations; the pin's declaration")
    vs(RR, DECL_ALL, "the pin's board setup filled and capped: every footprint")
    vs(RR, None, "no pin (an unscored run): the router report's declarations, as before")
    vs(None, DECL, "no router report, a pin")
    vs(RR_OFF, DECL, "switch off in the router report: no pofv, the pin's declaration")
    vs(RR_NOBLOCK, DECL, "a router report without a via_in_pad block, a pin")
    vs(None, None, "neither")
    # fab_floor.vip_record(rr, rr_path, decl)
    R = exp["vip_record"]
    rp = os.path.join(work, "router", "ingest_report.json")
    wjson(rp, RR)
    rp2 = os.path.join(work, "router2", "ingest_report.json")
    wjson(rp2, RR_NOBLOCK)
    vr = getattr(FF, "vip_record", None)

    def rec(*a):
        try:
            return vr(*a) if vr else None
        except Exception as ex:  # noqa: BLE001
            return {"raised": repr(ex)}
    r1, r2, r3 = rec(RR, rp, DECL), rec(None, None, None), rec(RR_NOBLOCK, rp2, None)
    case("vip_record: all three", {"block": r1.get("via_in_pad_block") == RR["via_in_pad"],
                                   "report": r1.get("via_in_pad_report") == {"path": os.path.abspath(rp), "sha256": sha(rp)},
                                   "pin": r1.get("via_in_pad_pin")} if r1 else None,
         R["all three: the block as in the report, the report's path and sha256, the pin's fp_field and board_setup"])
    case("vip_record: nothing given", {k: r2.get(k) for k in ("via_in_pad_block", "via_in_pad_report", "via_in_pad_pin")}
         if r2 else None, R["nothing given"])
    case("vip_record: a report without the block", {"block": r3.get("via_in_pad_block"),
                                                    "report": r3.get("via_in_pad_report") == {"path": os.path.abspath(rp2), "sha256": sha(rp2)},
                                                    "pin": r3.get("via_in_pad_pin")} if r3 else None,
         R["a report without the block, no pin"])
    # fab_floor.read_vip_decl(path)
    D = exp["read_vip_decl"]
    dp = os.path.join(work, "pin", "via_in_pad_decl.json")
    wjson(dp, BLOCK)
    rd = getattr(FF, "read_vip_decl", None)
    try:
        got = rd(dp) if rd else None
    except Exception as ex:  # noqa: BLE001
        got = {"raised": repr(ex)}
    case("read_vip_decl: the pin's block", got, D["the pin's block"])
    b2 = os.path.join(work, "pin", "no_setup.json")
    wjson(b2, {"fp_field": ["U3"]})
    b3 = os.path.join(work, "pin", "fp_not_list.json")
    wjson(b3, {"fp_field": "U3", "board_setup": dict(BS0)})

    def value_error(p):
        if not rd:
            return None
        try:
            rd(p)
            return False
        except ValueError:
            return True
        except Exception as ex:  # noqa: BLE001
            return "raised %r" % (ex,)
    case("read_vip_decl: refusals", [value_error(os.path.join(work, "pin", "absent.json")), value_error(b2), value_error(b3)],
         D["a missing file, a block without board_setup, fp_field not a list: ValueError"])
    src = inspect.getsource(FF.main)
    case("fab_floor main: --vip-decl", '"--vip-decl"' in src and "read_vip_decl(" in src and "vip_state(rr, decl" in src
         and "vip_record(" in src,
         exp["fab_floor main: --vip-decl read with read_vip_decl, vip_state(rr, decl), vip_record's keys in the output"])
    # harness/evaluate.py fab_floor_check(..., vip_decl=)
    E = exp["evaluate.fab_floor_check"]
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    EV = load("evaluate_fx", os.path.join(ROOT, "harness", "evaluate.py"))
    seen = []

    class KS:
        class KicadStepError(Exception):
            pass

        @staticmethod
        def run(step, cmd, reports=(), **kw):
            seen.append(list(cmd))
            for r in reports:
                with open(r, "w", encoding="utf-8") as f:
                    f.write("{}")
            return "", ""
    EV._kstep = lambda: KS
    EV.kicad_env = lambda *a, **k: {}
    routed = os.path.join(work, "router", "out.kicad_pcb")
    with open(routed, "w", encoding="utf-8") as f:
        f.write("(kicad_pcb)\n")
    jr = os.path.join(work, "judge_report.json")
    wjson(jr, {"fab_rule": {}})
    try:
        EV.fab_floor_check(routed, jr, os.path.join(work, "ev1"), router_report=rp, vip_decl=dp)
    except Exception as ex:  # noqa: BLE001
        print("note: fab_floor_check(vip_decl=) raised %r" % (ex,))
    c1 = seen[-1] if seen else []
    case("evaluate: vip_decl given", "--vip-decl" in c1 and c1[c1.index("--vip-decl") + 1] == os.path.abspath(dp),
         E["vip_decl given: --vip-decl <its absolute path> on fab_floor's command"])
    seen.clear()
    try:
        EV.fab_floor_check(routed, jr, os.path.join(work, "ev2"), router_report=rp)
    except Exception as ex:  # noqa: BLE001
        print("note: fab_floor_check() raised %r" % (ex,))
    case("evaluate: none given", bool(seen) and "--vip-decl" not in seen[-1], E["none given: no --vip-decl"])
    # box/pinseed.py
    P = exp["pinseed"]
    sys.path.insert(0, os.path.join(ROOT, "box"))
    import pinseed
    prt = os.path.join(work, "pinroot")
    for bid in ("b1", "b2"):
        wjson(os.path.join(prt, "fx", bid, "ref_stats.json"), {"vias": 1, "b": bid})
    man = {"pin_id": "PV", "boards": {
        "b1": {"set": "fx", "files": {"ref_stats.json": sha(os.path.join(prt, "fx", "b1", "ref_stats.json"))},
               "report_blocks": {"via_in_pad_decl": BLOCK}},
        "b2": {"set": "fx", "files": {"ref_stats.json": sha(os.path.join(prt, "fx", "b2", "ref_stats.json"))},
               "report_blocks": {"fab_rule": {}}}}}
    jd1 = os.path.join(work, "seed", "b1")
    os.makedirs(jd1, exist_ok=True)
    s1 = pinseed.seed(man, "0" * 64, prt, "b1", jd1)
    vp = os.path.join(jd1, "via_in_pad_decl.json")
    seal = json.load(open(os.path.join(jd1, "PIN.json"), encoding="utf-8")) if os.path.exists(os.path.join(jd1, "PIN.json")) else {}
    case("pinseed: seed writes and seals via_in_pad_decl.json",
         s1.get("ok") is True and os.path.exists(vp) and json.load(open(vp, encoding="utf-8")) == BLOCK
         and (seal.get("files") or {}).get("via_in_pad_decl.json") == sha(vp),
         P["seed: via_in_pad_decl.json written, equal to the block, in the seal with its sha256"])
    jd2 = os.path.join(work, "seed", "b2")
    os.makedirs(jd2, exist_ok=True)
    s2 = pinseed.seed(man, "0" * 64, prt, "b2", jd2)
    case("pinseed: seed refuses a board without the block",
         s2.get("ok") is False and not os.path.exists(os.path.join(jd2, "PIN.json"))
         and any("via_in_pad_decl" in p for p in s2.get("problems") or []),
         P["seed: a board without the block is refused (no seal, a problem naming via_in_pad_decl)"])
    pf2 = pinseed.preflight(man, prt, [{"id": "b2"}])
    pf1 = pinseed.preflight(man, prt, [{"id": "b1"}])
    case("pinseed: preflight", [any("via_in_pad_decl" in p for p in pf2), pf1 == []],
         P["preflight: a board without the block is a problem naming via_in_pad_decl; with it, none"])
    # router bench.fab_floor with a stand-in evaluate
    B = exp["bench.fab_floor"]
    calls = []
    X = {"by_type": {}, "fab_floor_version": 7, "router_contract": {"via_below_class": 0, "via_in_pad": 0, "checked": True},
         "via_in_pad_block": RR["via_in_pad"], "via_in_pad_report": {"path": "P", "sha256": "S"},
         "via_in_pad_pin": {"fp_field": ["U3"], "board_setup": dict(BS0)}}

    def ffc(routed, judge_report, workdir, human=None, project=None, router_report=None, vip_decl=None, **kw):
        calls.append({"router_report": router_report, "vip_decl": vip_decl})
        return dict(X)
    ev = types.ModuleType("evaluate")
    ev.fab_floor_check = ffc
    saved_ev = sys.modules.get("evaluate")
    sys.modules["evaluate"] = ev
    sys.path.insert(0, router)
    try:
        import bench
        wd = os.path.join(work, "run", "boards", "b1")
        jd = bench.judge_dir(wd)
        os.makedirs(wd, exist_ok=True)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="utf-8") as f:
            f.write("(kicad_pcb)\n")
        wjson(os.path.join(wd, "ingest_report.json"), RR)
        wjson(os.path.join(jd, "ingest_report.json"), {"fab_rule": {}})
        wjson(os.path.join(jd, "PIN.json"), {"pin_id": "PV", "files": {}})
        wjson(os.path.join(jd, "via_in_pad_decl.json"), BLOCK)
        res = None
        try:
            res = bench.fab_floor({"orig": None}, wd, lock=False)
        except Exception as ex:  # noqa: BLE001
            print("note: bench.fab_floor (pinned) raised %r" % (ex,))
        c = calls[-1] if calls else {}
        case("bench: pinned, the inputs", bool(c) and norm(c.get("vip_decl")) == norm(os.path.join(jd, "via_in_pad_decl.json"))
             and norm(c.get("router_report")) == norm(os.path.join(wd, "ingest_report.json")),
             B["pinned: fab_floor_check gets vip_decl = <judge dir>/via_in_pad_decl.json and router_report = <work dir>/ingest_report.json"])
        det = (res or {}).get("fab_floor") or {}
        case("bench: pinned, the row keys", det.get("via_in_pad") == X["via_in_pad_block"]
             and det.get("via_in_pad_report") == X["via_in_pad_report"] and det.get("via_in_pad_pin") == X["via_in_pad_pin"],
             B["pinned: row['fab_floor'] has via_in_pad, via_in_pad_report, via_in_pad_pin from fab_floor's output"])
        os.remove(os.path.join(jd, "via_in_pad_decl.json"))
        n = len(calls)
        try:
            bench.fab_floor({"orig": None}, wd, lock=False)
            err = ""
        except Exception as ex:  # noqa: BLE001
            err = str(ex)
        case("bench: pinned without the file", "via_in_pad_decl" in err and len(calls) == n,
             B["pinned without via_in_pad_decl.json: an error naming it before fab_floor runs"])
        os.remove(os.path.join(jd, "PIN.json"))
        try:
            bench.fab_floor({"orig": None}, wd, lock=False)
        except Exception as ex:  # noqa: BLE001
            print("note: bench.fab_floor (unpinned) raised %r" % (ex,))
        case("bench: unpinned", len(calls) == n + 1 and calls[-1].get("vip_decl") is None, B["unpinned: vip_decl None"])
    finally:
        if saved_ev is not None:
            sys.modules["evaluate"] = saved_ev
        else:
            sys.modules.pop("evaluate", None)
    bad = [x for x in RESULTS if not x[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-VIPDECL %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-VIPDECL FAIL: %r" % (ex,))
        sys.exit(1)
