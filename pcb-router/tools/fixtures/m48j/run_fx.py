"""FX-M48J: the judge side of AUDIT_MERGED M48 / M53 (final JUDGE_MERGED 1.4, 1.5, 1.8, 1.11, 2.4), against
expected.json, written before the code. Interface: JUDGE_FIX_BUILD_LOG.md "M48/M53 interface for K" (master d1abaf1).
Light: no KiCad, no pcbr, no pipeline process.

  venv python -B -I tools/fixtures/m48j/run_fx.py [--main <tree with router\\py>] [--work DIR]

- box/pinseed.py seed(man, msha, root, bid, jd, register=None, seq=None): the seal PIN.json also holds judged (the
  manifest board's), ref2 (the checker's judged values as ref2_<key> on a board marked "reference unstable"), marks,
  register_sets (the register state's value sets of the board at seq, other than the two builds') and pin_confirm_seq;
  the build2 report is copied and sealed like every pinned file.
- harness/evaluate.py fab_floor_check(..., step="fab_floor"): the KiCad step's name (fab_floor.build2 for build 2).
- box/run_set.py pin_register(manifest, pin_id) -> {path, sha256, confirm_seq}; scored_setup records it; start_job
  hands the register and its seq to pinseed.seed.
"""
import hashlib
import inspect
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
RESULTS = []
KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
        "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def wjson(p, o):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(o, f)


def sha(p):
    with open(p, "rb") as f:
        return hashlib.sha256(f.read()).hexdigest()


S1 = {"vias_ref": 12, "wl_ref_mm": 120.0, "wl_ref_trim_mm": 101.0, "wl_ref_trim_src": "pcbr-opt-human",
      "ref_unconnected": 0, "ref_drc_by_type": {"error:clearance": 2}, "ref_drc_route_by_type": {"error:clearance": 2},
      "ref_drc_capped_types": [], "wl_ref_trim_kicad_mm": 100.9}
S2 = dict(S1, wl_ref_trim_mm=99.0, wl_ref_trim_kicad_mm=99.1, ref_drc_by_type={"error:clearance": 1},
          ref_drc_route_by_type={"error:clearance": 1})
S3 = dict(S1, vias_ref=9)
S4 = dict(S1, vias_ref=1)
S5 = dict(S1, wl_ref_trim_mm=50.0)
NAMED = {"S1": S1, "S2": S2, "S3": S3, "S4": S4, "S5": S5}


def val(j):
    return {"judged": j, "report_blocks": {}, "sources": ["fx"]}


REGISTER = {"format": 1, "pin_id": "PX", "manifest": "REF_PIN_PX.json", "manifest_sha256": "0" * 64, "entries": [
    {"seq": 1, "pin_id": "PX", "result": "confirmed", "set": "fx", "pack": {"package_sha256": "a" * 64},
     "register_add": {"bu": [val(S1), val(S2), val(S3)]}},
    {"seq": 2, "pin_id": "PX", "result": "differs", "set": "fx", "pack": {"package_sha256": "b" * 64},
     "register_add": {"bu": [val(S4)], "bs": [val(S4)]}},
    {"seq": 3, "pin_id": "PX", "result": "confirmed", "set": "fx", "pack": {"package_sha256": "c" * 64},
     "register_add": {"bs": [val(S1), val(S5)]}}]}


def expand(w):
    """expected.json names the sets S1..S5; ref2(S2) is the checker's values under ref2_<key>."""
    out = dict(w)
    if isinstance(out.get("judged"), str):
        out["judged"] = NAMED[out["judged"]]
    if out.get("ref2") == "ref2(S2)":
        out["ref2"] = {"ref2_" + k: S2[k] for k in KEYS}
    if "register_sets" in out:
        out["register_sets"] = [NAMED[x] for x in out["register_sets"]]
    return out


def main(argv):
    main_tree = argv[argv.index("--main") + 1] if "--main" in argv else r"D:\fuether\pcb-route"
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_m48j_")
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    sys.path.insert(0, os.path.join(ROOT, "box"))
    import pinseed
    # ---- the pin: three boards of one set
    prt = os.path.join(work, "pinroot")
    man = {"pin_id": "PX", "boards": {}}
    for bid, marks, judged, checker, build2 in (("bs", [], S1, S1, True), ("bu", ["reference unstable"], S1, S2, True),
                                                ("bo", ["reference unstable, one build"], S2, S2, False)):
        d = os.path.join(prt, "fx", bid)
        wjson(os.path.join(d, "ref_stats.json"), {"vias": judged["vias_ref"], "b": bid})
        wjson(os.path.join(d, "ingest_report.json"), {"b": bid, "build": 1})
        files = {"ref_stats.json": sha(os.path.join(d, "ref_stats.json")),
                 "ingest_report.json": sha(os.path.join(d, "ingest_report.json"))}
        if build2:
            wjson(os.path.join(d, "ingest_report.build2.json"), {"b": bid, "build": 2})
            files["ingest_report.build2.json"] = sha(os.path.join(d, "ingest_report.build2.json"))
        man["boards"][bid] = {"set": "fx", "files": files, "marks": marks, "judged": judged,
                              "checker": {"judged": checker}, "report_blocks": {"via_in_pad_decl": {"fp_field": [],
                                                                                                    "board_setup": False}}}
    W = exp["seed"]
    runs = (("stable board, register at seq 3: judged is the manifest's, no ref2, no marks, the register's other set",
             "bs", REGISTER, 3),
            ("stable board, register at seq 1: entry 3 not yet in the state", "bs", REGISTER, 1),
            ("unstable board, register at seq 3: ref2 = the checker's 9 values; register sets other than the two "
             "builds', unconfirmed entry 2 adds nothing", "bu", REGISTER, 3),
            ("one-build board: no ref2 (the mark is not 'reference unstable')", "bo", REGISTER, 3),
            ("no register (seq 0): no register sets", "bs", None, 0))
    seals = {}
    for i, (name, bid, reg, seq) in enumerate(runs):
        jd = os.path.join(work, "judge%d" % i, bid)
        os.makedirs(jd, exist_ok=True)
        try:
            rec = pinseed.seed(man, "0" * 64, prt, bid, jd, register=reg, seq=seq)
        except TypeError as e:   # before the code: seed takes no register / seq
            rec = {"ok": None, "error": repr(e)}
        sp = os.path.join(jd, "PIN.json")
        seal = json.load(open(sp, encoding="utf-8")) if os.path.exists(sp) else {}
        seals[name] = (seal, jd)
        got = {"ok": rec.get("ok")}
        got.update({k: seal.get(k, "<absent>") for k in ("judged", "ref2", "marks", "register_sets", "pin_confirm_seq")})
        case("seed: " + name, got, expand(W[name]))
        if i == 0:
            case("seed: the seal's keys", sorted(seal), exp["seal_keys"])
    seal, jd = seals[runs[2][0]]
    b2 = os.path.join(jd, "ingest_report.build2.json")
    case("seed: unstable board: ingest_report.build2.json copied and sealed with its sha256",
         os.path.exists(b2) and (seal.get("files") or {}).get("ingest_report.build2.json") == sha(b2),
         exp["seed_build2_file"]["unstable board: ingest_report.build2.json copied and sealed with its sha256"])
    seal, jd = seals[runs[0][0]]
    want_files = sorted(["ref/ref_stats.json", "ingest_report.json", "ingest_report.build2.json", "via_in_pad_decl.json"])
    case("seed: the seal's files map lists only the copied files and via_in_pad_decl.json",
         sorted(seal.get("files") or {}) == want_files and all(
             sha(os.path.join(jd, *k.split("/"))) == v for k, v in (seal.get("files") or {}).items()),
         exp["seal_files_unchanged"]["the seal's files map lists only the copied files and via_in_pad_decl.json "
                                     "(signoff.pin_check reads only files)"])
    # ---- evaluate.fab_floor_check's step name, with a stand-in KiCad step
    if os.name == "nt":   # the director's 11-16 17:2x PC rule: a private pair for the faked step
        p = tempfile.mkdtemp(prefix="fx_m48j_kcfg_")
        os.environ["KICAD_CONFIG_HOME"] = os.path.join(p, "config", "kicad")
        os.environ["KICAD_CACHE_HOME"] = os.path.join(p, "cache", "kicad")
        os.makedirs(os.path.join(p, "config", "kicad", "9.0"))
        with open(os.path.join(p, "config", "kicad", "9.0", "kicad_common.json"), "w", encoding="utf-8") as f:
            f.write(json.dumps({"system": {"language": "简体中文"}}) + "\n")
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    sys.path.append(os.path.join(main_tree, "router", "py"))
    import evaluate as E
    seen = []

    class FakeStep:
        class KicadStepError(Exception):
            pass

        @staticmethod
        def run(step, cmd, reports=(), **kw):
            seen.append(step)
            with open(reports[0], "w", encoding="utf-8") as f:
                json.dump({"by_type": {}, "fab_floor_version": 7}, f)
            return "", ""
    real = E._kstep
    E._kstep = lambda: FakeStep
    F = exp["fab_floor_check_step"]
    try:
        E.fab_floor_check("x.kicad_pcb", "r.json", os.path.join(work, "ff1"))
        case("fab_floor_check: default step name", seen[-1] if seen else None, F["default step name"])
        try:
            E.fab_floor_check("x.kicad_pcb", "r.json", os.path.join(work, "ff2"), step="fab_floor.build2")
            got = seen[-1] if len(seen) > 1 else None
        except TypeError as e:
            got = repr(e)
        case("fab_floor_check: step fab_floor.build2 passed through", got,
             F["step fab_floor.build2 passed through to the KiCad step"])
    finally:
        E._kstep = real
    # ---- run_set: the register state at the start, and the seed call
    sys.path.insert(0, os.path.join(main_tree, "router", "py"))
    import run_set as RS
    R = exp["run_set"]
    mdir = os.path.join(work, "pins")
    mp = os.path.join(mdir, "REF_PIN_PX.json")
    wjson(mp, man)
    fn = getattr(RS, "pin_register", None)

    def pr():
        if fn is None:
            return None
        g = fn(mp, "PX")
        return {"sha256": ("file" if g.get("sha256") and os.path.exists(g.get("path") or "") and g["sha256"] == sha(g["path"])
                           else g.get("sha256")), "confirm_seq": g.get("confirm_seq"),
                "name": os.path.basename(g.get("path") or "")}
    case("run_set: pin_register, no register file", pr(), R["pin_register, no register file"])
    wjson(os.path.join(mdir, "REF_PIN_PX.confirm.json"), REGISTER)
    case("run_set: pin_register, a register of 3 entries", pr(), R["pin_register, a register of 3 entries"])
    case("run_set: scored_setup records the register state", "pin_register(" in inspect.getsource(RS.scored_setup),
         R["scored_setup records the register state (pin_register)"])
    src = inspect.getsource(RS.Driver.start_job)
    case("run_set: start_job hands seed the register and the seq", "register=" in src and "seq=" in src,
         R["start_job hands seed the register and the seq"])
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-M48J %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-M48J FAIL: %r" % (ex,))
        sys.exit(1)
