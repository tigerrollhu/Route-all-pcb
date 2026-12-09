"""FX-NEWPIN: a new pin's supersedes record (AUDIT_MERGED M47; final JM 1.9's closed list of causes with its third
cause, a default flip adopted through a Form 3 Go), against expected.json, written before the code. Manifests in pin1
f422b7b's form (pins/PIN_SCHEMA_AUDIT.md). Light: no KiCad, no pcbr.

  venv python -B -I tools/fixtures/newpin/run_fx.py [--main <tree with router\\py>] [--work DIR]

- box/pinseed.py: moved_values(prev, new) -> {board: {field: [old, new]}}; supersede_check(prev, new, rec, stamp=None,
  rec_sha256=None) -> {ok, problems, ...}; supersedes_path(manifest_path, pin_id).
- pins/newpin.py's cli cases (K23-K27, K39) are FX-CAPL's since Line 47 (coordinator 11-18 02:3x): pins/ is in no
  pack, and this is a pack set.
- box/run_set.py: pin_supersedes_problems(manifest_path, man) -> [problems]; scored_setup refuses on any.
"""
import copy
import hashlib
import inspect
import json
import os
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(ROOT, "box"))
RESULTS = []
KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
        "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")
REF_ENV_KEYS = ["PCBR_A16", "PCBR_S0_FILL1", "PCBR_KICAD_THREADS", "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS",
                "PCBR_VIP", "PCBR_GUIDE_NECK", "PCBR_PAIR_CLASSGAP", "PCBR_ROLES"]


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def judged(v=12):
    return {"vias_ref": v, "wl_ref_mm": 120.0, "wl_ref_trim_mm": 101.0, "wl_ref_trim_src": "pcbr-opt-human",
            "ref_unconnected": 0, "ref_drc_by_type": {}, "ref_drc_route_by_type": {}, "ref_drc_capped_types": [],
            "wl_ref_trim_kicad_mm": 101.0}


def blocks(r=1):
    return {"fab_bga_regions": [], "fab_rule": {"r": r}, "fab_via": {}, "impedance": {},
            "via_in_pad_decl": {"fp_field": [], "board_setup": {"filling": False, "capping": False,
                                                                "filled_capped": False}, "fab_bga_regions": []}}


def board(v=12, r=1, bf="aa", set_name="fx"):
    return {"set": set_name, "files": {"board.pcbr": "x" * 64}, "board_files": {"b.kicad_pcb": bf},
            "judged": judged(v), "report_blocks": blocks(r), "marks": []}


def man(pin_id, boards, env="E1", treatment="link 1: the bytes unchanged", switches=None, t="2026-11-17T10:00:00Z",
        set_name="fx"):
    return {"format": 2, "pin_id": pin_id, "set": set_name, "boards": boards, "header": {"boards": len(boards)},
            "built": {"pin_id": pin_id, "set": set_name, "builder": "builder", "environment_id": env,
                      "treatment": treatment, "pack": {"tag": "p1", "package_sha256": "p" * 64},
                      "switches": dict(switches or {}), "ref_env_keys": list(REF_ENV_KEYS), "time_utc": t}}


def mbytes(m):
    return (json.dumps(m, indent=1, sort_keys=True) + "\n").encode("utf-8")   # pin1's manifest_bytes


PA = man("PA", {"b1": board(), "b2": board(), "b3": board()})


def pb(moves=None, **kw):
    """the new pin: b2's vias_ref 13 (plus `moves` {board: vias_ref})"""
    bs = {"b1": board(), "b2": board(13), "b3": board()}
    for b, v in (moves or {}).items():
        bs[b] = board(v)
    return man(kw.pop("pin_id", "PB"), bs, **kw)


MOVED_B2 = {"b2": {"vias_ref": [12, 13]}}
G3 = {"b2": {"vias_ref": [12, 13]}}
STAMP = {}   # a good stamp: stamp_for(record) with no override (the 5th item of a CHECKS entry: overrides, or None)


def flip(second_pin="PB", **kw):
    c = {"cause": "default_flip", "key": "PCBR_ROLES", "value": "merged", "gate": "ROLES-G3 (fx)", "g3_passed": True,
         "owner_yes": "owner 11-20 (fx)", "g3_list": copy.deepcopy(G3), "second_pin": second_pin}
    c.update(kw)
    return c


def rec(prev, new, causes, moved=None):
    """the record: never changed once written; its stamp is its own file (coordinator after M47, K-L17)"""
    return {"format": 1, "pin_id": new["pin_id"], "manifest": "REF_PIN_%s.json" % new["pin_id"],
            "manifest_sha256": hashlib.sha256(mbytes(new)).hexdigest(), "set": new.get("set"),
            "prev": {"pin_id": prev["pin_id"], "manifest": "REF_PIN_%s.json" % prev["pin_id"],
                     "manifest_sha256": hashlib.sha256(mbytes(prev)).hexdigest()},
            "causes": causes, "moved": copy.deepcopy(MOVED_B2 if moved is None else moved),
            "time_utc": "2026-11-20T18:00:00Z"}


def rbytes(r):
    return (json.dumps(r, indent=1, sort_keys=True) + "\n").encode("utf-8")   # as newpin.py writes a record


def stamp_for(r, **kw):
    """REF_PIN_<new id>.supersedes.stamp.json: written once; names the director and the owner, the time, and the record
    it stamps by its sha256 (coordinator after M47)"""
    s = {"format": 1, "pin_id": r["pin_id"], "record": "REF_PIN_%s.supersedes.json" % r["pin_id"],
         "record_sha256": hashlib.sha256(rbytes(r)).hexdigest(), "to": ["director", "owner"],
         "reported_utc": "2026-11-20T18:00:00Z", "note": "fx: G3's list beside", "time_utc": "2026-11-20T18:05:00Z"}
    s.update(kw)
    return s


ROLES = {"PCBR_ROLES": "merged"}
CHECKS = {
    "K1 default flip, second pin: moved boards and values exactly G3's": (PA, pb(switches=ROLES), [flip()], None, None),
    "K2 default flip, second pin: a board moved that G3 did not list": (
        PA, pb({"b3": 14}, switches=ROLES), [flip()], {"b2": {"vias_ref": [12, 13]}, "b3": {"vias_ref": [12, 14]}}, None),
    "K3 default flip, second pin: G3's board moved to another value": (
        PA, pb(switches=ROLES), [flip(g3_list={"b2": {"vias_ref": [12, 15]}})], None, None),
    "K4 default flip, second pin: the new pin was not built with the flipped key set": (PA, pb(), [flip()], None, None),
    "K5 default flip, no second pin, no stamp": (PA, pb(), [flip(None)], None, None),
    "K6 default flip, no second pin, stamped": (PA, pb(), [flip(None)], None, STAMP),
    "K7 default flip, no second pin: a board moved outside G3's list": (
        PA, pb({"b3": 14}), [flip(None)], {"b2": {"vias_ref": [12, 13]}, "b3": {"vias_ref": [12, 14]}}, STAMP),
    "K8 default flip without G3 passed": (PA, pb(switches=ROLES), [flip(g3_passed=False)], None, None),
    "K9 default flip without the owner's yes": (PA, pb(switches=ROLES), [flip(owner_yes="")], None, None),
    "K10 default flip of a key that is not a 1.6 key": (
        PA, pb(switches={"PCBR_FOO": "1"}), [flip(key="PCBR_FOO", value="1")], None, None),
    "K11 a cause outside 1.9's closed list": (PA, pb(), [{"cause": "tuning", "boards": ["b2"]}], None, None),
    "K12 F7 fix naming its commit, frozen line and fresh check, covering its boards": (
        PA, pb(), [{"cause": "f7_fix", "commit": "abc1234", "line": "JM 1.4 (fx)", "fresh_check": "results/FX.md",
                    "boards": ["b2"]}], None, None),
    "K13 F7 fix without the fresh check": (
        PA, pb(), [{"cause": "f7_fix", "commit": "abc1234", "line": "JM 1.4 (fx)", "boards": ["b2"]}], None, None),
    "K14 a moved board that no cause covers": (
        PA, pb(), [{"cause": "f7_fix", "commit": "abc1234", "line": "JM 1.4 (fx)", "fresh_check": "results/FX.md",
                    "boards": ["b1"]}], None, None),
    "K15 environment change covers every board": (PA, pb(env="E2"), [{"cause": "environment"}], None, None),
    "K16 environment cause with the same environment id": (PA, pb(), [{"cause": "environment"}], None, None),
    "K17 the record's moved list leaves a moved board out": (
        PA, pb(env="E2"), [{"cause": "environment"}], {}, None),
    "K18 the new pin has the previous pin's id": (PA, pb(pin_id="PA", env="E2"), [{"cause": "environment"}], None, None),
    "K19 board file cause on a board whose files did not change": (
        PA, pb(), [{"cause": "board_file", "boards": ["b2"]}], None, None),
    "K20 trim rule cause naming its commit": (PA, pb(), [{"cause": "trim_rule", "commit": "def5678", "boards": ["b2"]}],
                                              None, None),
    "K21 the two pins are of different sets": (
        PA, man("PB", {"b1": board(set_name="other"), "b2": board(13, set_name="other"), "b3": board(set_name="other")},
                env="E2", set_name="other"), [{"cause": "environment"}], None, None),
    "K35 default flip, no second pin: the stamp's record_sha256 is not the record's": (
        PA, pb(), [flip(None)], None, {"record_sha256": "0" * 64}),
    "K36 default flip, no second pin: a stamp that names the director only": (
        PA, pb(), [flip(None)], None, {"to": ["director"]}),
    "K37 default flip, no second pin: a stamp without its time": (PA, pb(), [flip(None)], None, {"reported_utc": ""}),
    "K38 a record that carries a stamp inside it": (PA, pb(env="E2"), [{"cause": "environment"}], None, "inside"),
}


def run_checks(P, exp):
    for name, (prev, new, causes, moved, stamp) in CHECKS.items():
        w = exp["check"][name]
        try:
            r = rec(prev, new, causes, moved)
            kw = {}
            if stamp == "inside":
                r["stamp"] = stamp_for(r)
            elif stamp is not None:
                kw = {"stamp": stamp_for(r, **stamp), "rec_sha256": hashlib.sha256(rbytes(r)).hexdigest()}
            res = P.supersede_check(prev, new, r, **kw)
            probs = list(res.get("problems") or [])
            got = {"ok": bool(res.get("ok")) and not probs}
            if not w["ok"]:
                got["has"] = w["has"] if any(w["has"] in p for p in probs) else probs
        except Exception as ex:  # noqa: BLE001  (before the code)
            got = "error %r" % (ex,)
        case(name, got, w)
    for name, want in exp["moved"].items():
        new = pb()
        new["boards"]["b2"]["report_blocks"]["fab_rule"] = {"r": 2}
        new["boards"]["b4"] = board()
        try:
            got = P.moved_values(PA, new)
        except Exception as ex:  # noqa: BLE001
            got = "error %r" % (ex,)
        case(name, json.loads(json.dumps(got)) if not isinstance(got, str) else got, want)


def write(d, m):
    os.makedirs(d, exist_ok=True)
    p = os.path.join(d, "REF_PIN_%s.json" % m["pin_id"])
    with open(p, "wb") as f:
        f.write(mbytes(m))
    return p


def run_runset(work, exp):
    w = exp["run_set"]
    try:
        import run_set as RS
        fn = RS.pin_supersedes_problems
    except Exception as ex:  # noqa: BLE001
        for n in w:
            case(n, "error %r" % (ex,), w[n])
        return

    def probs(path):
        try:
            return fn(path, json.load(open(path, encoding="utf-8")))
        except Exception as ex:  # noqa: BLE001
            return ["error %r" % (ex,)]

    def want_has(n, ps):
        if w[n] == []:
            case(n, ps, [])
        else:
            case(n, any(w[n] in p for p in ps) or ps, True)
    d = os.path.join(work, "rs_good")
    write(d, PA)
    b = pb(env="E2", t="2026-11-17T11:00:00Z")
    p = write(d, b)
    with open(os.path.join(d, "REF_PIN_PB.supersedes.json"), "w", encoding="utf-8") as f:
        json.dump(rec(PA, b, [{"cause": "environment"}]), f)
    want_has("K28 a pin with a good supersedes record", probs(p))
    d = os.path.join(work, "rs_tamper")
    write(d, PA)
    p = write(d, b)
    r = rec(PA, b, [{"cause": "environment"}])
    r["manifest_sha256"] = "0" * 64
    with open(os.path.join(d, "REF_PIN_PB.supersedes.json"), "w", encoding="utf-8") as f:
        json.dump(r, f)
    want_has("K29 a supersedes record whose manifest sha256 is not the manifest's", probs(p))
    d = os.path.join(work, "rs_norec")
    pa = write(d, PA)
    pc = write(d, pb(pin_id="PC", env="E2", t="2026-11-17T12:00:00Z"))
    pg = write(d, pb(pin_id="PG", switches=ROLES, t="2026-11-17T13:00:00Z"))
    want_has("K30 a later switch-free pin of the same set with no supersedes record", probs(pc))
    want_has("K31 the first pin of its set, no record", probs(pa))
    want_has("K32 a gate's second pin (built with a switch), no record", probs(pg))
    d = os.path.join(work, "rs_flip")
    write(d, PA)
    b = pb(t="2026-11-17T11:00:00Z")
    p = write(d, b)
    with open(os.path.join(d, "REF_PIN_PB.supersedes.json"), "w", encoding="utf-8") as f:
        json.dump(rec(PA, b, [flip(None)]), f)
    want_has("K33 default flip without a second pin, record not stamped", probs(p))

    def flip_dir(name, edit_rec=None, **stamp_kw):
        """a default flip with no second pin, its record written as newpin.py writes it, and its stamp file"""
        dd = os.path.join(work, name)
        write(dd, PA)
        nb = pb(t="2026-11-17T11:00:00Z")
        pp = write(dd, nb)
        r = rec(PA, nb, [flip(None)])
        with open(os.path.join(dd, "REF_PIN_PB.supersedes.stamp.json"), "wb") as f:
            f.write(rbytes(stamp_for(r, **stamp_kw)))
        if edit_rec:
            edit_rec(r)
        with open(os.path.join(dd, "REF_PIN_PB.supersedes.json"), "wb") as f:
            f.write(rbytes(r))
        return pp
    want_has("K40 default flip without a second pin, stamped in its own file", probs(flip_dir("rs_flip_stamped")))

    def later(r):
        r["time_utc"] = "2026-11-21T09:00:00Z"   # the record changed after the stamp; still a good record otherwise
    want_has("K41 the record changed after it was stamped", probs(flip_dir("rs_flip_changed", later)))
    want_has("K42 a stamp whose record_sha256 is not the record's",
             probs(flip_dir("rs_flip_badsha", record_sha256="1" * 64)))
    n = "K34 scored_setup calls pin_supersedes_problems"
    case(n, "pin_supersedes_problems(" in inspect.getsource(RS.scored_setup), w[n])


def main(argv):
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_newpin_")
    # --main: a tree with router\py (run_set imports plat, bench and pipeline from there, as FX-RUNSET)
    main_tree = argv[argv.index("--main") + 1] if "--main" in argv else r"D:\fuether\pcb-route"
    sys.path.insert(1, os.path.join(main_tree, "router", "py"))
    os.makedirs(work, exist_ok=True)
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    try:
        import pinseed as P
        run_checks(P, exp)
    except Exception as ex:  # noqa: BLE001
        case("pinseed import", "error %r" % (ex,), "ok")
    run_runset(work, exp)
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-NEWPIN %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad), work))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
