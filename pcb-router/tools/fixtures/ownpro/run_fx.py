"""FX-OWNPRO, light part, link 2 form: the board's own project file of a board with no .kicad_pro (RULES_GAPS.md 11-16
16:5x, reading (iii); the director's ruling of 11-16, coordinator's message 21: link 1 copies it byte for byte, only on
the seven boards, only with an empty drc_exclusions list; link 2's MERGED.md Q1 routes it through harness/kpro.py, with
link 1's checks still in force) against expected.json["light"] (written before the code). No KiCad, no pcbr.

  venv python -B -I tools/fixtures/ownpro/run_fx.py [--work DIR] [--router DIR]

harness/ownpro.py and harness/kpro.py from this repo (imported first, so the router modules' imports get them); the
router's signoff.py, bench.py and ingest.py from --router (default D:\\fuether\\pcb-route\\router_link2\\py), read only,
with `evaluate` stubbed; box/pinseed.py. pins/pin_tool.py's cases are elsewhere: build and confirm FX-PINAUDIT's since
11-18 (Line 44), PackSteps.function and F17 FX-CAPL's (Line 46; pins/ is in no pack). The fixture's fake boards join
ownpro.SEVEN in this process only.
Everything is written under --work (default a new temp folder); nothing is deleted.
"""
import ast
import hashlib
import json
import os
import re
import sys
import tempfile
import types

HERE = os.path.dirname(os.path.abspath(__file__))
R = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.join(R, "harness"))
try:
    import ownpro  # noqa: E402
except ImportError as e:
    ownpro = None
    OWNPRO_ERR = repr(e)
try:
    import kpro  # noqa: E402
except ImportError as e:
    kpro = None
    SEEN_KPRO_ERR = repr(e)

EXP_ALL = json.load(open(os.path.join(HERE, "expected.json"), encoding="utf-8"))
EXP = EXP_ALL["light"]
ARGV = sys.argv[1:]
WORK = ARGV[ARGV.index("--work") + 1] if "--work" in ARGV else tempfile.mkdtemp(prefix="fx_ownpro_")
ROUTER = ARGV[ARGV.index("--router") + 1] if "--router" in ARGV else r"D:\fuether\pcb-route\router_link2\py"
RES = []
SEEN = {}


def case(name, got, want):
    RES.append((name, got == want, got, want))


def wtext(p, s):
    os.makedirs(os.path.dirname(p), exist_ok=True)
    with open(p, "w", encoding="utf-8", newline="\n") as f:
        f.write(s)


def rb(p):
    with open(p, "rb") as f:
        return f.read()


def sha(p):
    return hashlib.sha256(rb(p)).hexdigest() if os.path.exists(p) else None


def raises(fn, exc):
    """True when fn() raises `exc` (None: the class does not exist), else what happened."""
    if exc is None:
        return "no such error class"
    try:
        fn()
    except exc:
        return True
    except Exception as e:  # noqa: BLE001
        return "raised %r" % (e,)
    return False


def attr(name):
    return getattr(ownpro, name, None) if ownpro is not None else None


OWN_C = json.dumps({"board": {"design_settings": {"drc_exclusions": [], "rules": {"min_clearance": 0.0}}},
                    "net_settings": {"classes": [{"name": "Default", "clearance": 0.102, "track_width": 0.102},
                                                 {"name": "Power", "clearance": 0.102, "track_width": 0.3}]}},
                   indent=2) + "\n"
OWN_X = json.dumps({"board": {"design_settings": {"drc_exclusions": ["x1", "x2"]}},
                    "net_settings": {"classes": [{"name": "Default", "clearance": 0.127}]}}, indent=2) + "\n"
OWN_NOKEY = json.dumps({"board": {"design_settings": {"rules": {}}}, "net_settings": {"classes": []}}, indent=2) + "\n"
PRO_A = json.dumps({"board": {"design_settings": {"drc_exclusions": []}}, "net_settings": {"classes": [{"name": "Default"}]}},
                   indent=2) + "\n"

A = os.path.join(WORK, "boards", "a", "a.kicad_pcb")      # its own .kicad_pro and .kicad_dru
C = os.path.join(WORK, "boards", "c", "c.kicad_pcb")      # one of the seven here (FXC): no .kicad_pro, no .kicad_dru
D = os.path.join(WORK, "boards", "d", "d.kicad_pcb")      # no .kicad_pro, not one of the seven
wtext(A, "(kicad_pcb (version 20171130) (a))\n")
wtext(C, "(kicad_pcb (version 20171130) (c))\n")
wtext(D, "(kicad_pcb (version 20171130) (d))\n")
wtext(A[:-10] + ".kicad_pro", PRO_A)
wtext(A[:-10] + ".kicad_dru", "(version 1)\n(rule a (constraint clearance (min 0.1mm)))\n")
JC = os.path.join(WORK, "jd_c")        # a good own.kicad_pro
JX = os.path.join(WORK, "jd_x")        # own.kicad_pro with 2 exclusions
JN = os.path.join(WORK, "jd_nokey")    # own.kicad_pro with no drc_exclusions list
JE = os.path.join(WORK, "jd_empty")    # no own.kicad_pro
wtext(os.path.join(JC, "own.kicad_pro"), OWN_C)
wtext(os.path.join(JX, "own.kicad_pro"), OWN_X)
wtext(os.path.join(JN, "own.kicad_pro"), OWN_NOKEY)
os.makedirs(JE, exist_ok=True)
OWNC_BYTES = rb(os.path.join(JC, "own.kicad_pro"))

# ---- ownpro
case("ownpro is this repo's", ownpro is not None and os.path.normcase(os.path.dirname(os.path.abspath(ownpro.__file__)))
     == os.path.normcase(os.path.join(R, "harness")), EXP["ownpro is this repo's"])
k = [x for x in EXP if x.startswith("ownpro.SEVEN")][0]
case(k, attr("SEVEN") == EXP_ALL["seven"], EXP[k])
if ownpro is not None and isinstance(attr("SEVEN"), dict):
    ownpro.SEVEN["FXC"] = sha(C)   # this process only: the fixture's board C is "one of the seven"

own_project = attr("own_project")
NoOwn, NotSeven, Excl, Refused = attr("NoOwnProject"), attr("NotSevenBoard"), attr("OwnProjectExclusions"), attr("OwnProjectRefused")
if own_project is None:
    for k in [x for x in EXP if x.startswith("ownpro.own_project")]:
        case(k, "ownpro has no own_project", EXP[k])
else:
    k = "ownpro.own_project: a board with its own .kicad_pro -> that file, even when the judge dir holds own.kicad_pro"
    case(k, os.path.normcase(own_project(A, JC)) == os.path.normcase(A[:-10] + ".kicad_pro"), EXP[k])
    k = "ownpro.own_project: one of the seven without -> <judge dir>/own.kicad_pro"
    case(k, os.path.normcase(own_project(C, JC)) == os.path.normcase(os.path.join(JC, "own.kicad_pro")), EXP[k])
    k = "ownpro.own_project: a board with no .kicad_pro that is not one of the seven -> NotSevenBoard, even with a good own.kicad_pro in its judge dir"
    case(k, raises(lambda: own_project(D, JC), NotSeven), EXP[k])
    k = "ownpro.own_project: one of the seven with no own.kicad_pro in its judge dir, or no judge dir -> NoOwnProject"
    case(k, raises(lambda: own_project(C, JE), NoOwn) is True and raises(lambda: own_project(C, None), NoOwn) is True, EXP[k])
    k = "ownpro.own_project: own.kicad_pro with exclusions, or with no drc_exclusions list -> OwnProjectExclusions"
    case(k, raises(lambda: own_project(C, JX), Excl) is True and raises(lambda: own_project(C, JN), Excl) is True, EXP[k])
k = "the three refusals are OwnProjectRefused, a RuntimeError"
case(k, all(isinstance(c, type) for c in (NoOwn, NotSeven, Excl, Refused)) and Refused is not None
     and issubclass(Refused, RuntimeError) and all(issubclass(c, Refused) for c in (NoOwn, NotSeven, Excl)), EXP[k])

k = [x for x in EXP if x.startswith("ownpro.copy_own")][0]
copy_own = attr("copy_own")
ok = False
if copy_own is not None and own_project is not None:
    dco = os.path.join(WORK, "copy_own", "x.kicad_pro")
    wtext(dco, "stale\n")
    try:
        copy_own(own_project(C, JC), dco)
        ok = rb(dco) == OWNC_BYTES and raises(lambda: copy_own(own_project(C, JX), dco), Excl) is True and rb(dco) == OWNC_BYTES
    except Exception as e:  # noqa: BLE001
        SEEN["copy_own_error"] = repr(e)
case(k, ok, EXP[k])

# ---- kpro (link 2: MERGED.md Q1's function over the own file; link 1's checks still run)
KP = lambda n: getattr(kpro, n, None) if kpro is not None else None  # noqa: E731
k = "kpro.own_project and kpro.NoOwnProject are harness/ownpro.py's (link 1's checks run in link 2)"
case(k, ownpro is not None and KP("own_project") is attr("own_project") and KP("NoOwnProject") is NoOwn and NoOwn is not None,
     EXP[k])


def wbf(*a, **kw):
    try:
        return kpro.write_board_files(*a, **kw)
    except TypeError as e:
        return "TypeError %s" % e
    except Exception as e:  # noqa: BLE001
        return "error %r" % (e,)


k = "kpro.write_board_files, board with its own .kicad_pro: a byte copy, the same bytes with or without a judge dir, exclusions_emptied 0"
ok = False
if kpro is not None:
    d1, d2 = os.path.join(WORK, "wbf", "a1"), os.path.join(WORK, "wbf", "a2")
    os.makedirs(d1, exist_ok=True)
    os.makedirs(d2, exist_ok=True)
    r1 = wbf(A[:-10], d1, "x")
    r2 = wbf(A[:-10], d2, "x", judge_dir=JC)
    ok = (isinstance(r1, dict) and isinstance(r2, dict) and rb(os.path.join(d1, "x.kicad_pro")) == rb(A[:-10] + ".kicad_pro")
          == rb(os.path.join(d2, "x.kicad_pro")) and r1.get("exclusions_emptied") == 0 and r2.get("exclusions_emptied") == 0
          and rb(os.path.join(d1, "x.kicad_dru")) == rb(A[:-10] + ".kicad_dru"))
case(k, ok, EXP[k])

k = "kpro.write_board_files, one of the seven without: the function's file of own.kicad_pro, equal to its bytes (an empty list), exclusions_emptied 0"
ok = False
if kpro is not None:
    d3 = os.path.join(WORK, "wbf", "c")
    os.makedirs(d3, exist_ok=True)
    r3 = wbf(C[:-10], d3, "x", judge_dir=JC)
    ok = (isinstance(r3, dict) and r3.get("exclusions_emptied") == 0 and rb(os.path.join(d3, "x.kicad_pro")) == OWNC_BYTES
          == kpro.project_text(OWNC_BYTES)[0])
case(k, ok, EXP[k])

k = ("kpro.write_board_files, one of the seven whose own.kicad_pro has exclusions, or not one of the seven: the named error "
     "(OwnProjectExclusions, NotSevenBoard), and no .kicad_pro left at the destination")
ok = False
if kpro is not None:
    d4 = os.path.join(WORK, "wbf", "c_excl")
    d5 = os.path.join(WORK, "wbf", "d")
    wtext(os.path.join(d4, "x.kicad_pro"), "stale\n")
    wtext(os.path.join(d5, "x.kicad_pro"), "stale\n")
    ok = (raises(lambda: kpro.write_board_files(C[:-10], d4, "x", judge_dir=JX), Excl) is True
          and not os.path.exists(os.path.join(d4, "x.kicad_pro"))
          and raises(lambda: kpro.write_board_files(D[:-10], d5, "x", judge_dir=JC), NotSeven) is True
          and not os.path.exists(os.path.join(d5, "x.kicad_pro")))
case(k, ok, EXP[k])

k = "kpro.write_board_files, one of the seven without and no own.kicad_pro: NoOwnProject, and no .kicad_pro left at the destination"
ok = False
if kpro is not None:
    d6 = os.path.join(WORK, "wbf", "c_none")
    wtext(os.path.join(d6, "x.kicad_pro"), "stale\n")
    ok = raises(lambda: kpro.write_board_files(C[:-10], d6, "x", judge_dir=JE), NoOwn) is True and not os.path.exists(
        os.path.join(d6, "x.kicad_pro"))
case(k, ok, EXP[k])

k = "kpro.write_board_files keeps Q1 1.5's rule file: none -> a stale one removed"
ok = False
if kpro is not None:
    d7 = os.path.join(WORK, "wbf", "c_dru")
    wtext(os.path.join(d7, "x.kicad_dru"), "stale\n")
    r7 = wbf(C[:-10], d7, "x", judge_dir=JC)
    ok = isinstance(r7, dict) and not os.path.exists(os.path.join(d7, "x.kicad_dru"))
case(k, ok, EXP[k])

k = "kpro.kicad_write_own (`python kpro.py own`) is harness/ownpro.py's: link 2's own wrapper runs AUDIT_MERGED 5.4's recipe too"
case(k, ownpro is not None and KP("kicad_write_own") is not None and KP("kicad_write_own") is attr("kicad_write_own"), EXP[k])

# ---- AUDIT_MERGED 5.4's recipe (coordinator 22:52): kicad_write_own with a stand-in pcbnew that records its calls and,
# like KiCad, writes <stem>.kicad_pro beside the board it saves
REC_CALLS = []


def _fake_pcbnew():
    m = types.ModuleType("pcbnew")

    def load(p):
        REC_CALLS.append(("load", p, rb(p)))
        return object()

    def save(p, b):
        REC_CALLS.append(("save", p))
        with open(p, "wb") as f:
            f.write(b"(kicad_pcb (version 20241229) (generator \"pcbnew\"))\n")
        stem = os.path.splitext(p)[0]
        with open(stem + ".kicad_pro", "w", encoding="utf-8", newline="\n") as f:
            json.dump({"meta": {"filename": os.path.basename(stem) + ".kicad_pro", "version": 3}}, f, indent=2)
        return True
    m.LoadBoard, m.SaveBoard, m.GetBuildVersion = load, save, (lambda: "9.0.8 (stand-in)")
    return m


kw = attr("kicad_write_own")
saved_mods = {n: sys.modules.get(n) for n in ("pcbnew", "kquiet")}
sys.modules["pcbnew"], sys.modules["kquiet"] = _fake_pcbnew(), types.ModuleType("kquiet")
k = [x for x in EXP if x.startswith("ownpro.kicad_write_own, AUDIT_MERGED 5.4")][0]
got = None
try:
    if kw is not None:
        fresh = os.path.join(WORK, "recipe", "fresh")
        os.makedirs(fresh)
        rw = kw(C, fresh)
        ld = [c for c in REC_CALLS if c[0] == "load"]
        sv = [c for c in REC_CALLS if c[0] == "save"]
        refp = os.path.join(fresh, "ref.kicad_pcb")
        got = (len(ld) == 1 and len(sv) == 1 and os.path.normcase(ld[0][1]) == os.path.normcase(refp) and ld[0][2] == rb(C)
               and os.path.normcase(sv[0][1]) == os.path.normcase(refp)
               and os.path.normcase(rw.get("ref_kicad_pro") or "") == os.path.normcase(os.path.join(fresh, "ref.kicad_pro"))
               and os.path.exists(os.path.join(fresh, "ref.kicad_pro")) and rw.get("kicad_version") == "9.0.8 (stand-in)"
               and sorted(os.listdir(fresh)) == ["ref.kicad_pcb", "ref.kicad_pro"])
        SEEN["recipe"] = {"calls": [c[:2] for c in REC_CALLS], "result": rw, "files": sorted(os.listdir(fresh))}
except Exception as e:  # noqa: BLE001
    SEEN["recipe_error"] = repr(e)
case(k, got, EXP[k])
k = [x for x in EXP if x.startswith("ownpro.kicad_write_own: a folder that does not exist")][0]
got = None
try:
    if kw is not None:
        new = os.path.join(WORK, "recipe", "new")
        kw(C, new)
        made = os.path.exists(os.path.join(new, "ref.kicad_pro"))
        used = os.path.join(WORK, "recipe", "used")
        wtext(os.path.join(used, "stale.txt"), "x\n")
        n0 = len(REC_CALLS)
        try:
            kw(C, used)
            refused = False
        except Exception:  # noqa: BLE001
            refused = len(REC_CALLS) == n0 and sorted(os.listdir(used)) == ["stale.txt"]
        got = [made, refused]
except Exception as e:  # noqa: BLE001
    SEEN["recipe2_error"] = repr(e)
case(k, got, EXP[k])
for n_, m_ in saved_mods.items():
    if m_ is None:
        sys.modules.pop(n_, None)
    else:
        sys.modules[n_] = m_

# ---- the router's sign-off and bench (read only from --router; evaluate stubbed)
sys.path.insert(0, ROUTER)


def _stub_evaluate():
    m = types.ModuleType("evaluate")

    def look(board, tag):
        p = os.path.join(os.path.dirname(os.path.abspath(board)), os.path.splitext(os.path.basename(board))[0] + ".kicad_pro")
        SEEN[tag] = rb(p) if os.path.exists(p) else None

    def board_stats(board, workdir=None, step="stats"):
        look(board, "stats")
        return {"vias": 0, "wirelength_mm": 0.0}

    def run_drc(board, refill=True, workdir=None, step="drc"):
        look(board, "drc")
        return {"drc_errors": 0, "unconnected": 0, "by_type": {}, "route_by_type": {}, "capped_types": []}

    def fab_floor_check(routed, judge_report, workdir, human=None, project=None, **kw):
        SEEN.setdefault("fab_projects", []).append(project)
        return {}

    m.board_stats, m.run_drc, m.fab_floor_check = board_stats, run_drc, fab_floor_check
    return m


sys.modules["evaluate"] = _stub_evaluate()
signoff = None
try:
    import signoff  # noqa: E402
except Exception as e:  # noqa: BLE001
    SEEN["signoff_import_error"] = repr(e)

RUN = os.path.join(WORK, "run")
WD = os.path.join(RUN, "boards", "c")
JD = os.path.join(RUN, "judge", "c")
CD = os.path.join(WD, "cand", "g1")
wtext(os.path.join(WD, "bare.kicad_pro"), "{\"S0\": \"KiCad-written, other bytes\"}\n")
wtext(os.path.join(JD, "own.kicad_pro"), OWN_C)
os.makedirs(CD, exist_ok=True)


def cp(*a, **kw):
    try:
        return signoff.copy_project(*a, **kw)
    except TypeError as e:
        return "TypeError %s" % e
    except Exception as e:  # noqa: BLE001
        return "error %r" % (e,)


def _src_fn(path, name, cls=None):
    text = open(path, encoding="utf-8").read()
    tree = ast.parse(text)
    return text, next(n for n in ast.walk(tree) if isinstance(n, ast.FunctionDef) and n.name == name)


k = ("signoff.copy_project: a base work dir (S0's bare.kicad_pro there) and a candidate dir (none) get the same bare.kicad_pro "
     "bytes, those of own.kicad_pro; _signoff passes its judge dir to both of its copy_project calls (source)")
ok = False
if signoff is not None:
    cp(C, WD, "bare", judge_dir=JD)
    cp(C, CD, "bare", judge_dir=JD)
    src_ok = False
    try:
        _, fn = _src_fn(os.path.join(ROUTER, "signoff.py"), "_signoff")
        calls = [c for c in ast.walk(fn) if isinstance(c, ast.Call) and getattr(c.func, "id", None) == "copy_project"]
        src_ok = len(calls) == 2 and all(any(kw.arg == "judge_dir" and getattr(kw.value, "id", None) == "jd" for kw in c.keywords)
                                         for c in calls)
    except (OSError, StopIteration, SyntaxError):
        pass
    ok = (os.path.exists(os.path.join(WD, "bare.kicad_pro")) and os.path.exists(os.path.join(CD, "bare.kicad_pro"))
          and rb(os.path.join(WD, "bare.kicad_pro")) == rb(os.path.join(CD, "bare.kicad_pro")) == OWNC_BYTES and src_ok)
case(k, ok, EXP[k])

k = "signoff.copy_project: out.kicad_pro = own.kicad_pro's bytes; a board with its own .kicad_pro: a byte copy of it, as before"
WA = os.path.join(WORK, "run_a", "boards", "a")
os.makedirs(WA, exist_ok=True)
ok = False
if signoff is not None:
    cp(C, WD, "out", judge_dir=JD)
    cp(A, WA, "out")
    ok = (os.path.exists(os.path.join(WD, "out.kicad_pro")) and rb(os.path.join(WD, "out.kicad_pro")) == OWNC_BYTES
          and rb(os.path.join(WA, "out.kicad_pro")) == rb(A[:-10] + ".kicad_pro"))
case(k, ok, EXP[k])

k = [x for x in EXP if x.startswith("signoff.copy_project: a board with no .kicad_pro that is not one of the seven")][0]
ok = False
if signoff is not None:
    WDD, WDX = os.path.join(WORK, "run_d", "boards", "d"), os.path.join(WORK, "run_x", "boards", "c")
    os.makedirs(WDD, exist_ok=True)
    os.makedirs(WDX, exist_ok=True)
    ok = (raises(lambda: signoff.copy_project(D, WDD, "out", judge_dir=JC), NotSeven) is True
          and not os.path.exists(os.path.join(WDD, "out.kicad_pro"))
          and raises(lambda: signoff.copy_project(C, WDX, "out", judge_dir=JX), Excl) is True
          and not os.path.exists(os.path.join(WDX, "out.kicad_pro")))
case(k, ok, EXP[k])

k = "signoff.ref_stats (evaluate stubbed): beside the human board copy, when its stats and DRC run, ref.kicad_pro = own.kicad_pro's bytes"
if signoff is not None:
    try:
        signoff.ref_stats(C, os.path.join(JD, "ref"))
    except Exception as e:  # noqa: BLE001
        SEEN["ref_stats_error"] = repr(e)
case(k, SEEN.get("stats") == OWNC_BYTES and SEEN.get("drc") == OWNC_BYTES, EXP[k])

k = "signoff.ref_stats with exclusions in own.kicad_pro: OwnProjectExclusions, and neither stats nor DRC ran"
ok = False
if signoff is not None:
    JDX = os.path.join(WORK, "run_x", "judge", "c")
    wtext(os.path.join(JDX, "own.kicad_pro"), OWN_X)
    SEEN.pop("stats", None)
    SEEN.pop("drc", None)
    ok = raises(lambda: signoff.ref_stats(C, os.path.join(JDX, "ref")), Excl) is True and "stats" not in SEEN and "drc" not in SEEN
case(k, ok, EXP[k])


def _first_line(fn, pred):
    ls = [n.lineno for n in ast.walk(fn) if isinstance(n, ast.Call) and pred(n)]
    return min(ls) if ls else None


def _is(name, attr_=None):
    def f(c):
        if attr_ is None:
            return getattr(c.func, "id", None) == name or getattr(c.func, "attr", None) == name
        return isinstance(c.func, ast.Attribute) and c.func.attr == attr_ and getattr(c.func.value, "id", None) == name
    return f


k = [x for x in EXP if x.startswith("no KiCad start before the check (source)")][0]
order = {}
try:
    _, fn = _src_fn(os.path.join(ROUTER, "signoff.py"), "_signoff")
    order["_signoff"] = (_first_line(fn, _is("copy_project")), _first_line(fn, _is("kicad_step", "run")))
    _, fn = _src_fn(os.path.join(ROUTER, "signoff.py"), "ref_stats")
    order["ref_stats"] = (_first_line(fn, _is("copy_project")), _first_line(fn, _is("evaluate", "board_stats")))
    _, fn = _src_fn(os.path.join(ROUTER, "bench.py"), "fab_floor")
    order["fab_floor"] = (_first_line(fn, _is("kpro", "write_board_files")), _first_line(fn, _is("fab_floor_check")))
    _, fn = _src_fn(os.path.join(ROUTER, "ingest.py"), "run_one")
    order["run_one"] = (_first_line(fn, _is("kpro", "own_project")), _first_line(fn, _is("pcbnew", "LoadBoard")))
except (OSError, StopIteration, SyntaxError) as e:
    SEEN["order_error"] = repr(e)
SEEN["order"] = order
case(k, len(order) == 4 and all(a is not None and b is not None and a < b for a, b in order.values()), EXP[k])

k = ("bench.fab_floor (evaluate stubbed): a board without .kicad_pro passes a project stem whose .kicad_pro = own.kicad_pro's "
     "bytes and which has no .kicad_dru; a board with one passes its own stem")
fab_ok = False
try:
    import bench  # noqa: E402
    wtext(os.path.join(JD, "ingest_report.json"), "{}\n")
    JA = os.path.join(WORK, "run_a", "judge", "a")
    wtext(os.path.join(JA, "ingest_report.json"), "{}\n")
    SEEN["fab_projects"] = []
    bench.fab_floor({"orig": C}, WD, lock=False)
    bench.fab_floor({"orig": A}, WA, lock=False)
    pc, pa = SEEN["fab_projects"]
    fab_ok = (pc is not None and os.path.exists(pc + ".kicad_pro") and rb(pc + ".kicad_pro") == OWNC_BYTES
              and not os.path.exists(pc + ".kicad_dru")
              and os.path.normcase(os.path.abspath(pa)) == os.path.normcase(os.path.abspath(A[:-10])))
except Exception as e:  # noqa: BLE001
    SEEN["fab_error"] = repr(e)
case(k, fab_ok, EXP[k])

k = ("ingest.run_one (source): judge mode takes the project file from kpro.own_project(pcb, outdir), router S0 mode keeps "
     "<stem>.kicad_pro, and no other .kicad_pro path is read in run_one")
ing_ok = False
try:
    text = open(os.path.join(ROUTER, "ingest.py"), encoding="utf-8").read()
    tree = ast.parse(text)
    fn = next(n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "run_one")
    src = ast.get_source_segment(text, fn)
    lines = [ln for ln in src.splitlines() if re.search(r'(?<![A-Za-z0-9_])stem \+ "\.kicad_pro"', ln)]   # not newstem
    ing_ok = (len(lines) == 1 and "kpro.own_project(pcb, outdir)" in lines[0] and "if judge else" in lines[0]
              and src.count("kpro.own_project(") == 1)
except (OSError, StopIteration, SyntaxError):
    pass
case(k, ing_ok, EXP[k])

# ---- the pin: pinseed (pins/pin_tool.py is in no pack: its PackSteps.function and F17 cases are FX-CAPL's since 11-18,
# Line 46)
sys.path.insert(0, os.path.join(R, "box"))
import pinseed  # noqa: E402

k = "pinseed.PIN_FILES holds own.kicad_pro; seed copies and seals it when the manifest lists it"
PR = os.path.join(WORK, "pinroot")
wtext(os.path.join(PR, "fx", "c", "ref_stats.json"), "{}\n")
wtext(os.path.join(PR, "fx", "c", "own.kicad_pro"), OWN_C)
man0 = {"pin_id": "P0", "boards": {"c": {"set": "fx", "files": {"ref_stats.json": sha(os.path.join(PR, "fx", "c", "ref_stats.json")),
                                                                 "own.kicad_pro": sha(os.path.join(PR, "fx", "c", "own.kicad_pro"))},
                                          # AUDIT_MERGED M44 D: every pinned board carries the board file's via-in-pad
                                          # declaration (seed refuses one without it; FX-VIPDECL)
                                          "report_blocks": {"via_in_pad_decl": {"fp_field": [], "board_setup": {
                                              "filling": False, "capping": False, "filled_capped": False},
                                              "fab_bga_regions": []}}}}}
SJ = os.path.join(WORK, "seeded", "c")
os.makedirs(SJ, exist_ok=True)
sr = pinseed.seed(man0, "0" * 64, PR, "c", SJ)
seal = json.load(open(os.path.join(SJ, "PIN.json"), encoding="utf-8")) if os.path.exists(os.path.join(SJ, "PIN.json")) else {}
case(k, "own.kicad_pro" in pinseed.PIN_FILES and sr.get("ok") is True and rb(os.path.join(SJ, "own.kicad_pro")) == OWNC_BYTES
     and "own.kicad_pro" in (seal.get("files") or {}), EXP[k])

# Retired 11-18 (coordinator 01:1x, Line 44): the three pin_tool cases written for the tool before pin1 (build with
# stand-in steps; two generations that differ stop the build, OwnProjectDiffers; confirm on a regenerated own.kicad_pro).
# pin1's AUDIT_MERGED 5.4 code replaced that interface and rule; FX-PINAUDIT M81-1, M81-2, M81-10 / 11 and F17-1 cover
# them on the same pins/ code.
# Moved 11-18 (coordinator 02:0x, Line 46): "pin_tool.PackSteps.function (link 2): ..." and "F17 (link 2; ...)" are
# FX-CAPL's (tools/fixtures/capl, a judge-tree set): this set runs in the pack, and pins/ is in no pack (box/pack.py
# JUDGE_TREES).
bad = [x for x in RES if not x[1]]
for name, ok_, got, want in RES:
    print("%s %s%s" % ("PASS" if ok_ else "FAIL", name, "" if ok_ else " (got %r, want %r)" % (got, want)))
errs = {k_: v for k_, v in SEEN.items() if k_.endswith("_error")}
if ownpro is None:
    errs["ownpro_import_error"] = OWNPRO_ERR
if kpro is None:
    errs["kpro_import_error"] = SEEN_KPRO_ERR
if errs:
    print("errors: %s" % errs)
print("FX-OWNPRO light (link 2) %s: %d cases, %d failed (work %s)" % ("PASS" if not bad else "FAIL", len(RES), len(bad), WORK))
sys.exit(1 if bad else 0)
