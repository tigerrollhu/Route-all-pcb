"""FX-CAPL: CAP-L's places on the judge side against J3's pin_tool (RULES_GAPS 11-18 01:28, the director's F7 reading of
JUDGE_MERGED X13.3; coordinator 11-18 01:3x-01:5x), against expected.json, written before the code. A judge-tree
fixture: it reads pins/pin_tool.py, which is in no pack. Light: no KiCad, no pcbr; the processes are pins/newpin.py
(python, the Line 47 cases) and git ls-tree (the Line 48 case).

  venv python -B -I tools/fixtures/capl/run_fx.py [--work DIR] --git PATH

- The form: tools/valid.py and box/pinseed.py compare DRC per-type counts in harness/evaluate.py's drc_compare_form
  (read by ast, valid.drc_compare_form / pinseed.drc_compare_form); on every value set it is J3's pins/pin_tool.py
  drc_compare_form (pin1 bc5523d): every count of a type capped under X13.2 is "capped", below its limit a number.
- The register: pinseed.register_sets and valid's Checker.register_sets keep, in order, the first raw set of each form,
  other than the two builds'; that is pin_tool._fold's values minus the builds' (an overshoot alone adds no set, a
  below-limit difference does).
- The moved values: pinseed.moved_values names the fields pin_tool.diff names (compare form), with the raw values.
- Moved here from FX-OWNPRO's light part (coordinator 11-18 02:0x, Line 46; FX-OWNPRO is a pack set and pins/ is in no
  pack): pin_tool.PackSteps.function on the function this repo's harness/ownpro.py states, names and wants unchanged.
- Moved here from FX-NEWPIN (coordinator 11-18 02:3x and 02:4x, Line 47; FX-NEWPIN is a pack set): its cli cases
  K23-K27 and K39, which run pins/newpin.py, names, wants and code unchanged.
- Moved here from FX-INSTALLGATE (coordinator 11-18 02:5x, Line 48; FX-INSTALLGATE is a pack set): its package case,
  which reads this repo's git HEAD (pin_tool runs a judge set in the judge repo). git only from --git (the catalog's
  {git}); without it that case fails. Name, want and code unchanged otherwise.
"""
import json
import os
import re
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
for _d in ("box", "tools", "pins"):
    sys.path.insert(0, os.path.join(ROOT, _d))
RESULTS = []
KEYS = ("vias_ref", "wl_ref_mm", "wl_ref_trim_mm", "wl_ref_trim_src", "ref_unconnected", "ref_drc_by_type",
        "ref_drc_route_by_type", "ref_drc_capped_types", "wl_ref_trim_kicad_mm")


def case(name, got, want):
    RESULTS.append((name, got == want, got, want))


def js(c, h, rc, rh, unc):
    """a pin's nine judged values: clearance c / hole_clearance h (route rc / rh), unconnected unc; capped types as
    run_drc lists them (hole_clearance at 199, unconnected items at 499)"""
    cap = (["error:hole_clearance"] if h >= 199 else []) + (["unconnected_items"] if unc >= 499 else [])
    return {"vias_ref": 12, "wl_ref_mm": 120.0, "wl_ref_trim_mm": 101.0, "wl_ref_trim_src": "pcbr-opt-human",
            "ref_unconnected": unc, "ref_drc_by_type": {"error:clearance": c, "error:hole_clearance": h},
            "ref_drc_route_by_type": {"error:clearance": rc, "error:hole_clearance": rh},
            "ref_drc_capped_types": cap, "wl_ref_trim_kicad_mm": 100.9}


NAMED = {
    "J0": js(35, 244, 35, 40, 500),     # the builder's
    "J249": js(35, 249, 35, 42, 520),   # J0 but for the overshoot (hole_clearance, unconnected): no set of its own
    "B34": js(34, 246, 34, 39, 510),    # clearance 34 against 35: a set
    "B34b": js(34, 250, 34, 41, 500),   # B34 but for the overshoot: folds into it
    "B34c": js(34, 252, 34, 39, 530),   # the same, in a later entry
    "U498": js(35, 244, 35, 40, 498),   # unconnected 498, below its limit: a set
    "J1": js(36, 248, 36, 40, 500),     # the checker's build of the unstable board
    "J1o": js(36, 250, 36, 44, 505),    # J1 but for the overshoot
    "C33": js(33, 244, 33, 40, 500),    # clearance 33: a set
    "X": js(1, 1, 1, 1, 0),             # added by an entry that is not confirmed
    "JU520": js(35, 244, 35, 40, 520),  # J0 but for the unconnected overshoot
}


def hole(n, route, clearance=1, unc=0):
    return {"ref_unconnected": unc, "ref_drc_by_type": {"error:clearance": clearance, "error:hole_clearance": n},
            "ref_drc_route_by_type": {"error:clearance": 0, "error:hole_clearance": route}}


FORMS = {
    "F1 H24 hole_clearance 244": hole(244, 40),
    "F2 H24 hole_clearance 249": hole(249, 42),
    "F3 H24 hole_clearance 246": hole(246, 41),
    "F4 H24 hole_clearance 250": hole(250, 44),
    "F5 H24 hole_clearance 248": hole(248, 39),
    "F6 H24 hole_clearance 250, route 43": hole(250, 43),
    "F7 CAP-2 clearance 250 beside a capped hole_clearance": hole(244, 40, clearance=250),
    "F8 CAP-2 clearance 251 beside a capped hole_clearance": hole(244, 40, clearance=251),
    "F9 CAP-2 unconnected 498 beside a capped type": hole(244, 40, unc=498),
    "F10 CAP-2 unconnected 499": hole(244, 40, unc=499),
    "F11 unconnected 520": hole(10, 4, unc=520),
    "F12 CAP-3 hole_clearance 198": hole(198, 40),
    "F13 CAP-3 hole_clearance 199": hole(199, 40),
    "F14 CAP-3 hole_clearance 230": hole(230, 41),
    "F15 severity total 150 + 49": {"ref_drc_by_type": {"error:track_width": 150, "warning:track_width": 49},
                                    "ref_drc_route_by_type": {"error:track_width": 20}},
    "F16 severity total 150 + 48": {"ref_drc_by_type": {"error:track_width": 150, "warning:track_width": 48},
                                    "ref_drc_route_by_type": {"error:track_width": 20}},
    "F17 a value that is not a number": {"ref_drc_by_type": {"error:hole_clearance": 244, "warning:hole_clearance": None,
                                                             "error:clearance": "n/a"},
                                         "ref_drc_route_by_type": {"error:hole_clearance": "x", "error:clearance": 2}},
    "F18 a route count above the limit of a type below it": {"ref_drc_by_type": {"error:hole_clearance": 150},
                                                             "ref_drc_route_by_type": {"error:hole_clearance": 250}},
    "F19 clearance 499 (extended limit)": {"ref_drc_by_type": {"error:clearance": 499},
                                           "ref_drc_route_by_type": {"error:clearance": 300}},
    "F20 no DRC list, no unconnected number": {"vias_ref": 3, "ref_drc_by_type": None, "ref_unconnected": None},
    "F21 not a dict": None,
}


# FX-OWNPRO's projects without and with exclusions (tools/fixtures/ownpro/run_fx.py OWN_C, OWN_X), for the cases moved
# from it (Line 46)
OWN_C = json.dumps({"board": {"design_settings": {"drc_exclusions": [], "rules": {"min_clearance": 0.0}}},
                    "net_settings": {"classes": [{"name": "Default", "clearance": 0.102, "track_width": 0.102},
                                                 {"name": "Power", "clearance": 0.102, "track_width": 0.3}]}},
                   indent=2) + "\n"
OWN_X = json.dumps({"board": {"design_settings": {"drc_exclusions": ["x1", "x2"]}},
                    "net_settings": {"classes": [{"name": "Default", "clearance": 0.127}]}}, indent=2) + "\n"


def val(name, src):
    return {"judged": NAMED[name], "report_blocks": {}, "sources": [src]}


def entry(seq, result, add):
    return {"seq": seq, "pin_id": "PX", "result": result, "set": "fx",
            "pack": {"package_sha256": "%064x" % seq, "tag": "p%d" % seq},
            "register_add": {b: [val(n, s) for n, s in vs] for b, vs in add.items()}}


REGISTER = {"format": 1, "pin_id": "PX", "entries": [
    entry(1, "confirmed", {"bc": [("J0", "builder"), ("J249", "run 1"), ("B34", "run 2"), ("B34b", "run 3"),
                                  ("U498", "run 4")]}),
    entry(2, "differs", {"bc": [("X", "run 1")], "bu": [("X", "run 1")]}),
    entry(3, "confirmed", {"bc": [("B34c", "run 1")],
                           "bu": [("J0", "builder"), ("J1o", "run 1"), ("C33", "run 2"), ("J1", "checker")]})]}
BOARDS = {"bc": {"judged": NAMED["J0"], "marks": [], "checker": {"judged": NAMED["J0"]}},
          "bu": {"judged": NAMED["J0"], "marks": ["reference unstable"], "checker": {"judged": NAMED["J1"]}}}


def names(sets):
    """raw sets -> their NAMED names (a set that is not one of them: its JSON)"""
    out = []
    for s in sets:
        hit = [n for n, v in NAMED.items() if {k: v.get(k) for k in KEYS} == s]
        out.append(hit[0] if hit else json.dumps(s, sort_keys=True))
    return out


def attempt(fn):
    try:
        return fn()
    except Exception as ex:  # noqa: BLE001  (before the code)
        return "error %r" % (ex,)


# check 3 [H1] (coordinator 02:1x): the ast read of evaluate.py's table checks the values as pin_tool.drc_limits does
H1_EDITS = {
    "H1-1 ERROR_LIMIT = 0": (r"^ERROR_LIMIT = 199$", "ERROR_LIMIT = 0"),
    "H1-2 ERROR_LIMIT = False": (r"^ERROR_LIMIT = 199$", "ERROR_LIMIT = False"),
    "H1-3 EXTENDED_ERROR_LIMIT = -1": (r"^EXTENDED_ERROR_LIMIT = 499$", "EXTENDED_ERROR_LIMIT = -1"),
    "H1-4 ERROR_LIMIT = 199.0 (not an int)": (r"^ERROR_LIMIT = 199$", "ERROR_LIMIT = 199.0"),
    "H1-5 EXTENDED_TYPES = 'clearance' (a string, not a list of names)": (r"^EXTENDED_TYPES = .*$",
                                                                          'EXTENDED_TYPES = "clearance"'),
    "H1-6 EXTENDED_TYPES = ('clearance', 3)": (r"^EXTENDED_TYPES = .*$", 'EXTENDED_TYPES = ("clearance", 3)'),
    "H1-7 the table as it is: read, not refused": None,
}


def h1_cases(exp, work, mods):
    """each table: [valid refused, pinseed refused]; a module's EVALUATE_PY points at the edited copy, its cache
    cleared before and after (both are put back)"""
    sec = exp[[x for x in exp if x.startswith("h1 ")][0]]
    with open(os.path.join(ROOT, "harness", "evaluate.py"), encoding="utf-8") as f:
        text = f.read()
    for name, want in sec.items():
        ed = H1_EDITS[name]
        t = text if ed is None else re.sub(ed[0], ed[1], text, count=1, flags=re.M)
        p = os.path.join(work, "h1", "%s.py" % name.split()[0])
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(t)
        got = []
        for m in mods:
            had, saved = hasattr(m, "EVALUATE_PY"), getattr(m, "EVALUATE_PY", None)
            m._CAP.clear()
            m.EVALUATE_PY = p
            try:
                m.drc_compare_form({"ref_unconnected": 0, "ref_drc_by_type": {"error:clearance": 1}})
                got.append(False)
            except ValueError:
                got.append(True)
            except Exception as ex:  # noqa: BLE001
                got.append("error %r" % (ex,))
            finally:
                m._CAP.clear()
                if had:
                    m.EVALUATE_PY = saved
                else:
                    del m.EVALUATE_PY
        case(name, got, want)


def h2_cases(exp, pinseed):
    """check 3 [H2]: supersede_check's default flip against G3's list, b2 moved from J0 (clearance 35) to B34 (34)"""
    sec = exp[[x for x in exp if x.startswith("h2 ")][0]]

    def man(pid, b2, switches):
        return {"format": 2, "pin_id": pid, "set": "fx",
                "boards": {b: {"set": "fx", "judged": NAMED[n], "report_blocks": {}, "board_files": {"b.kicad_pcb": "aa"}}
                           for b, n in (("b1", "J0"), ("b2", b2))},
                "built": {"environment_id": "E1", "treatment": "t", "switches": dict(switches),
                          "ref_env_keys": ["PCBR_ROLES"]}}

    def g3(old, new):
        return {"b2": {f: [NAMED[old][f], NAMED[new][f]] for f in ("ref_drc_by_type", "ref_drc_route_by_type")}}

    def run(second, g3l):
        prev, new = man("PA", "J0", {}), man("PB", "B34", {"PCBR_ROLES": "merged"} if second else {})
        rec = {"format": 1, "pin_id": "PB", "set": "fx", "prev": {"pin_id": "PA"},
               "moved": json.loads(json.dumps(pinseed.moved_values(prev, new))),
               "causes": [{"cause": "default_flip", "key": "PCBR_ROLES", "value": "merged", "gate": "G3 (fx)",
                           "g3_passed": True, "owner_yes": "owner (fx)", "g3_list": g3l,
                           "second_pin": "PB" if second else None}]}
        return pinseed.supersede_check(prev, new, rec)

    for name, want in sec.items():
        second = "no second pin" not in name
        g3l = g3("J0", "C33") if "clearance 33" in name else g3("J249", "B34b")

        def one():
            r = run(second, g3l)
            if not second:
                return sorted(r.get("to_director") or {})
            probs = list(r.get("problems") or [])
            got = {"ok": bool(r.get("ok")) and not probs}
            if not want["ok"]:
                got["has"] = want["has"] if any(want["has"] in p for p in probs) else probs
            return got
        case(name, attempt(one), want)


# Line 47 (coordinator 11-18 02:3x): FX-NEWPIN's cli cases run pins/newpin.py (pins/ is in no pack); their helpers and
# code as tools/fixtures/newpin/run_fx.py has them, names and wants unchanged
NP_REF_ENV_KEYS = ["PCBR_A16", "PCBR_S0_FILL1", "PCBR_KICAD_THREADS", "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN", "PCBR_NECKS",
                   "PCBR_VIP", "PCBR_GUIDE_NECK", "PCBR_PAIR_CLASSGAP", "PCBR_ROLES"]


def newpin_cli_cases(exp, work):
    import hashlib
    import subprocess
    w = exp[[x for x in exp if x.startswith("newpin cli")][0]]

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
                          "switches": dict(switches or {}), "ref_env_keys": list(NP_REF_ENV_KEYS), "time_utc": t}}

    def mbytes(m):
        return (json.dumps(m, indent=1, sort_keys=True) + "\n").encode("utf-8")   # pin1's manifest_bytes

    PA = man("PA", {"b1": board(), "b2": board(), "b3": board()})

    def pb(moves=None, **kw):
        bs = {"b1": board(), "b2": board(13), "b3": board()}
        for b, v in (moves or {}).items():
            bs[b] = board(v)
        return man(kw.pop("pin_id", "PB"), bs, **kw)

    def write(d, m):
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "REF_PIN_%s.json" % m["pin_id"])
        with open(p, "wb") as f:
            f.write(mbytes(m))
        return p

    def cli(*args):
        p = subprocess.run([sys.executable, "-B", "-I", os.path.join(ROOT, "pins", "newpin.py")] + list(args),
                           stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        return p.returncode
    d = os.path.join(work, "cli")
    pa, pbp = write(d, PA), write(d, pb(env="E2"))
    cpath = os.path.join(work, "causes_env.json")
    with open(cpath, "w", encoding="utf-8") as f:
        json.dump([{"cause": "environment"}], f)
    before = open(pbp, "rb").read()
    out = os.path.join(d, "REF_PIN_PB.supersedes.json")
    rc = cli("record", "--prev", pa, "--new", pbp, "--causes", cpath)
    n = "K23 record writes REF_PIN_<new id>.supersedes.json beside the new manifest; the manifest is not rewritten"
    case(n, {"rc": rc, "written": os.path.isfile(out), "manifest_same": open(pbp, "rb").read() == before}, w[n])
    d2 = os.path.join(work, "cli_bad")
    pa2, pb2 = write(d2, PA), write(d2, pb(env="E2"))
    bad = os.path.join(work, "causes_bad.json")
    with open(bad, "w", encoding="utf-8") as f:
        json.dump([{"cause": "tuning", "boards": ["b2"]}], f)
    rc = cli("record", "--prev", pa2, "--new", pb2, "--causes", bad)
    n = "K24 record refuses a failing check and writes nothing"
    case(n, {"rc": rc, "written": os.path.isfile(os.path.join(d2, "REF_PIN_PB.supersedes.json"))}, w[n])
    n = "K25 record refuses an existing record (read-only once written)"
    case(n, {"rc": cli("record", "--prev", pa, "--new", pbp, "--causes", cpath)}, w[n])
    rb = open(out, "rb").read() if os.path.isfile(out) else None
    sp = os.path.join(d, "REF_PIN_PB.supersedes.stamp.json")
    rc = cli("stamp", "--record", out, "--reported-utc", "2026-11-20T18:00:00Z", "--to", "director", "--to", "owner",
             "--note", "fx")
    st = json.load(open(sp, encoding="utf-8")) if os.path.isfile(sp) else {}
    n = "K26 stamp writes REF_PIN_<new id>.supersedes.stamp.json naming the record's sha256; the record is not changed"
    case(n, {"rc": rc, "record_same": rb is not None and os.path.isfile(out) and open(out, "rb").read() == rb,
             "stamp_to": st.get("to"), "reported_utc": st.get("reported_utc"),
             "record_sha256_is_the_record's": rb is not None and st.get("record_sha256") == hashlib.sha256(rb).hexdigest()},
         w[n])
    sb = open(sp, "rb").read() if os.path.isfile(sp) else None
    n = "K27 a second stamp is refused; the first stamp and the record are not changed"
    rc = cli("stamp", "--record", out, "--reported-utc", "2026-11-21T18:00:00Z", "--to", "director", "--to", "owner",
             "--note", "fx")
    case(n, {"rc": rc, "stamp_same": sb is not None and open(sp, "rb").read() == sb,
             "record_same": rb is not None and open(out, "rb").read() == rb}, w[n])
    d3 = os.path.join(work, "cli_stamp_one")
    pa3, pb3 = write(d3, PA), write(d3, pb(env="E2"))
    rc0 = cli("record", "--prev", pa3, "--new", pb3, "--causes", cpath)
    n = "K39 a stamp that does not name both the director and the owner is refused; nothing is written"
    rc = cli("stamp", "--record", os.path.join(d3, "REF_PIN_PB.supersedes.json"), "--reported-utc",
             "2026-11-20T18:00:00Z", "--to", "director", "--note", "fx")
    case(n, {"rc_record": rc0, "rc": rc, "written": os.path.isfile(os.path.join(d3, "REF_PIN_PB.supersedes.stamp.json"))},
         w[n])


def installgate_package_case(exp, argv):
    """Line 48 (coordinator 11-18 02:5x): FX-INSTALLGATE's package case reads the judge repo's git HEAD (a pack is no
    repository; pin_tool runs a judge set in the judge repo itself). Its code as tools/fixtures/installgate/run_fx.py
    had it, name and want unchanged; git comes only from --git (the catalog's {git}): without it the case fails."""
    import ast
    import subprocess
    sec = exp[[x for x in exp if x.startswith("installgate package")][0]]
    name = "package: pack.py packs the pinned box template, its listing hash the pinned one"

    def one():
        if "--git" not in argv:
            raise RuntimeError("no --git given (the catalog's {git}); the case does not run without it")
        git = argv[argv.index("--git") + 1]
        for d in ("harness", "box"):
            if os.path.join(ROOT, d) not in sys.path:
                sys.path.insert(0, os.path.join(ROOT, d))
        import kcfg
        import kicad_env
        tpl, pinned = kicad_env.BOX_TEMPLATE
        rel = os.path.relpath(tpl, ROOT).replace("\\", "/")
        consts = {}
        for s in ast.parse(open(os.path.join(ROOT, "box", "pack.py"), encoding="utf-8").read()).body:
            if isinstance(s, ast.Assign) and len(s.targets) == 1 and getattr(s.targets[0], "id", "") in (
                    "JUDGE_TREES", "SKIP_DIRS", "SKIP_EXT"):
                consts[s.targets[0].id] = ast.literal_eval(s.value)
        head = subprocess.run([git, "-C", ROOT, "ls-tree", "-r", "--name-only", "HEAD", "--", rel], capture_output=True,
                              text=True).stdout.split()
        packed = [x for x in head if x.split("/")[0] in consts.get("JUDGE_TREES", ())
                  and not set(x.split("/")[:-1]) & consts.get("SKIP_DIRS", set())
                  and os.path.splitext(x)[1].lower() not in consts.get("SKIP_EXT", set())]
        return {"template": rel, "files_packed": len(packed) > 0,
                "hash_is_pinned": kcfg.listing(tpl)["listing_sha256"] == pinned}
    case(name, attempt(one), sec[name])


def main(argv):
    exp = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
    work = argv[argv.index("--work") + 1] if "--work" in argv else tempfile.mkdtemp(prefix="fx_capl_")
    import pinseed
    import valid
    import pin_tool
    pt = pin_tool.drc_compare_form
    vf = getattr(valid, "drc_compare_form", None)
    pf = getattr(pinseed, "drc_compare_form", None)
    dump = lambda x: json.dumps(x, sort_keys=True)  # noqa: E731
    # ---- (1) the form, against J3's
    for name, want in exp["forms"].items():
        s = FORMS[name]
        case("form " + name, [attempt(lambda: dump(vf(s)) == dump(pt(s))), attempt(lambda: dump(pf(s)) == dump(pt(s)))],
             want)
    E = exp["forms_equal"]
    h24 = [FORMS[k] for k in FORMS if k.split()[1] == "H24"]
    case("E1 the six H24 sets compare equal (valid's form)", attempt(lambda: len({dump(vf(s)) for s in h24}) == 1),
         E["E1 the six H24 sets compare equal (valid's form)"])
    k = "E2 clearance 250 and 251 beside a capped type differ (valid's form)"
    case(k, attempt(lambda: vf(FORMS["F7 CAP-2 clearance 250 beside a capped hole_clearance"]) == vf(
        FORMS["F8 CAP-2 clearance 251 beside a capped hole_clearance"])), E[k])
    k = "E3 hole_clearance 198 and 199 differ (pinseed's form)"
    case(k, attempt(lambda: pf(FORMS["F12 CAP-3 hole_clearance 198"]) == pf(FORMS["F13 CAP-3 hole_clearance 199"])), E[k])
    k = "E4 hole_clearance 199 and 230 compare equal (pinseed's form)"
    case(k, attempt(lambda: pf(FORMS["F13 CAP-3 hole_clearance 199"]) == pf(FORMS["F14 CAP-3 hole_clearance 230"])), E[k])
    # ---- (2) the register's sets, folded in the form
    R = exp["register"]
    ents = REGISTER["entries"]

    def from_pin_tool(bid, seq):
        """pin_tool._fold's values of the board up to seq, minus the two builds' (compare form), as raw judged sets"""
        pb = BOARDS[bid]
        builds = [pt(pb["judged"])] + ([pt(pb["checker"]["judged"])] if "reference unstable" in pb["marks"] else [])
        vals = (pin_tool._fold(ents[:seq])[0].get(bid) or {}).get("values") or []
        return [{k: v["judged"].get(k) for k in KEYS} for v in vals
                if pt({k: v["judged"].get(k) for k in KEYS}) not in builds]
    runs = (("R1 pinseed.register_sets, stable board, seq 3", lambda: pinseed.register_sets(REGISTER, 3, "bc", BOARDS["bc"])),
            ("R2 pinseed.register_sets, stable board, seq 1", lambda: pinseed.register_sets(REGISTER, 1, "bc", BOARDS["bc"])),
            ("R3 pinseed.register_sets, unstable board, seq 3", lambda: pinseed.register_sets(REGISTER, 3, "bu", BOARDS["bu"])),
            ("R4 valid Checker.register_sets, stable board, seq 3",
             lambda: valid.Checker.register_sets(ents, 3, "bc", BOARDS["bc"], False)),
            ("R5 valid Checker.register_sets, unstable board, seq 3",
             lambda: valid.Checker.register_sets(ents, 3, "bu", BOARDS["bu"], True)))
    for name, fn in runs:
        got = attempt(fn)
        case(name, names(got) if isinstance(got, list) else got, R[name])
    for name, bid in (("R6 pin_tool: pinseed.register_sets = pin_tool._fold minus the two builds', stable board, seq 3", "bc"),
                      ("R7 pin_tool: pinseed.register_sets = pin_tool._fold minus the two builds', unstable board, seq 3",
                       "bu")):
        case(name, attempt(lambda: pinseed.register_sets(REGISTER, 3, bid, BOARDS[bid]) == from_pin_tool(bid, 3)), R[name])
    # ---- check 3 [H1] and [H2] (coordinator 02:1x)
    h1_cases(exp, work, (valid, pinseed))
    h2_cases(exp, pinseed)
    # ---- moved from FX-NEWPIN (Line 47) and FX-INSTALLGATE (Line 48)
    newpin_cli_cases(exp, os.path.join(work, "newpin"))
    installgate_package_case(exp, argv)
    # ---- (3) the moved values
    M = exp["moved"]

    def man(pid, b1, b2, b3):
        return {"pin_id": pid, "boards": {b: {"judged": NAMED[n], "report_blocks": {}}
                                          for b, n in (("b1", b1), ("b2", b2), ("b3", b3))}}
    PA, PB = man("PA", "J0", "J0", "J0"), man("PB", "J249", "B34", "JU520")
    k = [x for x in M if x.startswith("M1 ")][0]
    want = {b: {f: [NAMED[p[0]][f], NAMED[p[1]][f]] for f, p in fs.items()} for b, fs in M[k].items()}
    got = attempt(lambda: pinseed.moved_values(PA, PB))
    case(k, json.loads(json.dumps(got)), want)
    k = "M2 pin_tool: the fields moved_values names are pin_tool.diff's"
    case(k, attempt(lambda: {b: sorted(v) for b, v in pinseed.moved_values(PA, PB).items()} == {
        b: sorted(v) for b, v in pin_tool.diff(PA, PB).items()}), M[k])
    # ---- (4) moved from FX-OWNPRO (Line 46): pin_tool's PackSteps.function on this repo's pack statement (link 2: kpro)
    O = exp[[x for x in exp if x.startswith("ownpro")][0]]
    sys.path.insert(0, os.path.join(ROOT, "harness"))
    try:
        import kpro
    except ImportError:
        kpro = None   # the cases below then record the error
    ex, no = OWN_X.encode("utf-8"), OWN_C.encode("utf-8")

    def stand_in():   # pin1's form (check 2ed9f9f F17): the function this repo's pack states, a stand-in instance
        return types.SimpleNamespace(function_name=pin_tool.pack_function(os.path.join(ROOT, "harness", "ownpro.py")),
                                     harness=os.path.join(ROOT, "harness"), _fn=None)
    k = "pin_tool.PackSteps.function (link 2): MERGED.md Q1's function, kpro.project_text"
    case(k, attempt(lambda: pin_tool.PackSteps.function(stand_in(), ex) == kpro.project_text(ex)[0] != ex), O[k])
    k = ("F17 (link 2; coordinator 11-18, Line 43): pin_tool.pack_function on this repo's harness/ownpro.py gives "
         "kpro.project_bytes, and PackSteps.function in that form returns exactly kpro.project_text's bytes on a project "
         "with exclusions and on one without")

    def f17():
        st = stand_in()
        return {"pack_function": st.function_name,
                "with exclusions": pin_tool.PackSteps.function(st, ex) == kpro.project_text(ex)[0] != ex,
                "without exclusions": pin_tool.PackSteps.function(st, no) == kpro.project_text(no)[0] == no}
    case(k, attempt(f17), O[k])
    bad = [r for r in RESULTS if not r[1]]
    for name, ok, got, want in RESULTS:
        print("%s %s%s" % ("PASS" if ok else "FAIL", name, "" if ok else " (got %r, want %r)" % (got, want)))
    print("FX-CAPL %s: %d cases, %d failed" % ("PASS" if not bad else "FAIL", len(RESULTS), len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except Exception as ex:  # noqa: BLE001
        import traceback
        traceback.print_exc()
        print("FX-CAPL FAIL: %r" % (ex,))
        sys.exit(1)
