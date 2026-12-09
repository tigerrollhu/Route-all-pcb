"""PLANEFIRST fixtures (PCBR_S1P=1, off by default; design\\NEXT_DIRECTION_MERGED_FABLE.md §3.2, build log
design\\PLANEFIRST_BUILD_LOG.md). Pure Python: no KiCad, no pcbr, no box. subprocess.run and signoff.signoff are replaced by
fakes, so run_board runs end to end (S0, S0j, S0h, S1p, S3, S5, S6) on stored S0 outputs without starting a process.

  venv python -I test_planefirst.py [py dir] [--old <pipeline.py at the switch-off base, 1b94070>] [--tmp <dir>] [--quick]
                                    [--out <json>] [--m3 <runs\\pcbr_m3\\run20>] [--planner <S0 board dir>]
                                    [--s1-old <s1_chain.py at bd60443>; default: s1_chain_bd60443.py next to --old]
                                    [--src-base <pipeline.py of hardtier 5770828 on that base>]   (ladder: section 7's base)
  venv python -I test_planefirst.py --pre-check <work dir> [<work dir> ...]       (box, after a real PLANEFIRST run)

Look tag (looktag_1118, director 11-18 21:1x): the ladder is merged onto router 1b94070, so --old (the switch-off base,
"the base" below) is 1b94070's pipeline.py (before: 83cada5's) and --src-base is hardtier's pipeline.py moved onto it
(`git merge-file <hardtier's> <83cada5's> <1b94070's>`, clean). The fakes follow 1b94070: fake_signoff takes
signoff.signoff's parameters (where=, no ref_cache / ref_from) and returns its verdict names (c2_drc_clean_pipeline,
all4_pipeline); the fake S0 writes its reports with a fixed mtime after every attempt's start, so kicad_step reads them
as written by the attempt (no rerun, no 10 s wait); each run's call_ids (kicad_step: a uuid4 per KiCad step, on its
record and as PCBR_KICAD_STEP_CHILD in its program's env) are named CID1, CID2, ... before two runs are compared.

1. Switch and trigger: PCBR_S1P values; is_hard_tier (the merge point with HARDTIER); kind-Z nets; synthetic boards.
2. ONLY writer: a fixture board with one zone net and two signal nets (and a second fixture with the edge cases);
   s3.only.txt line by line against §3.2's rules (1)-(3); pcbr's own rules for PCBR_ONLY files (detail.rs read_only).
3. Leak: the planner's argv and environment (no PCBR_HUMAN_REF, no PCBR_ESC_A17, no --judge-dir), through run_board;
   planes.json `human` not None -> the board falls back; the planner's source opens a human file only through
   --judge-dir / PCBR_HUMAN_REF; with --planner: the real planner on one stored S0 board (its `pcbr check` faked by a
   script that reports no violation): planes.json `human` is None and the writer's file passes pcbr's rules.
4. Pre copper: every F item of planes.routes is in S3's output and in S5's (pre_check). On the PC: the S3 half on the
   stored M3 runs (--m3: planes.routes -> final.routes -> sign\\apply.json). The S5 half needs a real run: --pre-check on
   the box.
5. Off identity, static (--old): run_board of the base and of this file with the switch unset (and "0", "true"), on stored
   S0 outputs of HT and PW boards: the same subprocess calls (argv, timeouts, env), stages.json, pipeline.json, row.json
   (wall timings aside), the same files. With the switch on and the trigger false: the same, env and meta["s1p"] aside.
6. On: S1p runs once before S3; every `pcbr detail` run (strict, vcap rerun, adaptive) gets --pre planes.routes and
   PCBR_ONLY=s3.only.txt, S5 / S6 get neither; the stage is in stages.json and the row; its seconds are in the board's
   time; fallbacks (planner rc, timeout, leak, writer error, missing outputs, leak guard) give the switch-off calls;
   resume and switch flips.
7. Source (--old): pipeline.py differs from the base (ladder: --src-base) only in the guarded block, the three detail
   calls and sig3;
   s1_chain.py imports nothing from groups_first.py."""
import difflib
import glob
import inspect
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time

ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]


def _opt(name):
    if name in sys.argv:
        v = sys.argv[sys.argv.index(name) + 1]
        if v in ARGS:
            ARGS.remove(v)
        return v
    return None


PRECHECK = "--pre-check" in sys.argv
OLD = _opt("--old")
SRC_BASE = _opt("--src-base")   # ladder: section 7's base file (pipeline.py of hardtier 5770828); default --old
TMPBASE = _opt("--tmp")
OUT = _opt("--out")
M3 = _opt("--m3")
PLANNER_BOARD = _opt("--planner")
S1_OLD = _opt("--s1-old")
QUICK = "--quick" in sys.argv
if PRECHECK:
    PRE_DIRS = [a for a in sys.argv[sys.argv.index("--pre-check") + 1:] if not a.startswith("--")]
    ARGS = []
PY = ARGS[0] if ARGS else os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
import pcbr_io  # noqa: E402

FAIL, NOTES = [], []
T0 = time.time()


def check(name, cond):
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
    return cond


def note(msg):
    print("note " + msg, flush=True)
    NOTES.append(msg)


# ================================================================ 4. pre copper (also the box's --pre-check mode)
def _tkey(t):
    a, b = tuple(t["a"]), tuple(t["b"])
    return (t["net"], t["layer"], t["width"]) + (a + b if a <= b else b + a)


def _vkey(v):
    return (v["net"], v["sid"], v["x"], v["y"], v["dia"], v["drill"])


def _covered(t, segs):
    """track t covered by collinear same-net / layer / width pieces of `segs` (S5 splits a trunk at a T-junction)."""
    (ax, ay), (bx, by) = t["a"], t["b"]
    dx, dy = bx - ax, by - ay
    L2 = float(dx * dx + dy * dy)
    iv = []
    for s in segs:
        if (s["net"], s["layer"], s["width"]) != (t["net"], t["layer"], t["width"]):
            continue
        ps = []
        for (px, py) in (s["a"], s["b"]):
            if (px - ax) * dy - (py - ay) * dx != 0:
                break
            ps.append(((px - ax) * dx + (py - ay) * dy) / L2)
        else:
            iv.append((min(ps), max(ps)))
    iv.sort()
    reach = 0.0
    for lo, hi in iv:
        if lo > reach + 1e-9:
            return False
        reach = max(reach, hi)
        if reach >= 1.0 - 1e-9:
            return True
    return False


def pre_in(pre, out):
    """F items of routes `pre` (dicts of pcbr_io.read_routes) missing from routes `out`; flag F lost on found ones."""
    tk = {_tkey(t): t for t in out["tracks"]}
    vk = {_vkey(v): v for v in out["vias"]}
    miss_t, miss_v, lost_f = [], [], 0
    by = {}
    for t in out["tracks"]:
        by.setdefault((t["net"], t["layer"], t["width"]), []).append(t)
    for t in pre["tracks"]:
        if "F" not in (t.get("flags") or ""):
            continue
        o = tk.get(_tkey(t))
        if o is None:
            if not _covered(t, by.get((t["net"], t["layer"], t["width"]), [])):
                miss_t.append(t)
        elif "F" not in (o.get("flags") or ""):
            lost_f += 1
    for v in pre["vias"]:
        if "F" not in (v.get("flags") or ""):
            continue
        o = vk.get(_vkey(v))
        if o is None:
            miss_v.append(v)
        elif "F" not in (o.get("flags") or ""):
            lost_f += 1
    n_f = sum(1 for t in pre["tracks"] if "F" in (t.get("flags") or "")) + sum(1 for v in pre["vias"] if "F" in (v.get("flags") or ""))
    return {"f_items": n_f, "missing_tracks": len(miss_t), "missing_vias": len(miss_v), "f_flag_lost": lost_f,
            "examples": [("T", t["net"], t["a"], t["b"]) for t in miss_t[:3]] + [("V", v["net"], v["x"], v["y"]) for v in miss_v[:3]]}


def pre_in_apply(pre, apply_json):
    """F vias / tracks of `pre` in a sign-off apply JSON (pcbr_io.routes_to_apply_json: names, not ids; matched by
    geometry: via x, y, dia, drill; track width and end points)."""
    vs = {(v["x"], v["y"], v["dia"], v["drill"]) for v in apply_json.get("vias", [])}
    ts = set()
    for t in apply_json.get("tracks", []):
        pts = [tuple(p) for p in t["pts"]]
        for a, b in zip(pts, pts[1:]):
            ts.add((t["width"],) + (a + b if a <= b else b + a))
    mv = sum(1 for v in pre["vias"] if "F" in (v.get("flags") or "") and (v["x"], v["y"], v["dia"], v["drill"]) not in vs)
    mt = 0
    for t in pre["tracks"]:
        if "F" in (t.get("flags") or ""):
            a, b = tuple(t["a"]), tuple(t["b"])
            if (t["width"],) + (a + b if a <= b else b + a) not in ts:
                mt += 1
    return {"missing_vias": mv, "missing_tracks": mt}


def pre_check(wd):
    """The box test of §2d on a PLANEFIRST work dir: every F item of planes.routes is in detail.routes (S3) and in S5's
    output (opt_s5.routes when the repair loop replaced opt.routes, else opt.routes); reported: the signed-off
    opt.routes and apply.json (the S6 repair loop may change F copper of the nets it hands back, FORMAT.md §2)."""
    p = lambda n: os.path.join(wd, n)  # noqa: E731
    res = {"wd": wd}
    if not os.path.exists(p("planes.routes")):
        res["error"] = "no planes.routes (the stage did not run or fell back)"
        return res
    pre = pcbr_io.read_routes(p("planes.routes"))
    res["S3"] = pre_in(pre, pcbr_io.read_routes(p("detail.routes")))
    s5 = p("opt_s5.routes") if os.path.exists(p("opt_s5.routes")) else p("opt.routes")
    res["S5"] = pre_in(pre, pcbr_io.read_routes(s5))
    res["S5_file"] = os.path.basename(s5)
    if s5 != p("opt.routes"):
        res["signed_opt"] = pre_in(pre, pcbr_io.read_routes(p("opt.routes")))
    if os.path.exists(p("apply.json")):
        with open(p("apply.json"), encoding="utf-8") as f:
            res["apply"] = pre_in_apply(pre, json.load(f))
    res["ok"] = all(res[k]["missing_tracks"] == 0 and res[k]["missing_vias"] == 0 for k in ("S3", "S5"))
    return res


if PRECHECK:
    allok = True
    for d in PRE_DIRS:
        r = pre_check(os.path.abspath(d))
        print(json.dumps(r), flush=True)
        allok &= bool(r.get("ok"))
    print("PRE-CHECK %s (%d work dirs)" % ("ALL OK" if allok else "FAILED", len(PRE_DIRS)))
    sys.exit(0 if allok else 1)

# ================================================================ set-up for sections 1-3, 5-7
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_planefirst", TMPBASE)
TMP = tempfile.mkdtemp(prefix="pf_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests (test_pass1_retry, test_signoff_kicad): the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests; never the user's own
if not os.path.isdir(P.HARNESS):   # a worktree outside the campaign tree: the campaign's harness (kicad_env: paths only)
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))
BASE = "1b94070"   # the switch-off base --old names (look tag 11-18; before: 83cada5)
try:
    import s1_chain as S1  # noqa: E402
except ImportError as e:
    S1 = None
    print("     (s1_chain not importable: %s)" % e)
SW, TH = "PCBR_S1P", "PCBR_TIER_HARD"


class _env:
    def __init__(self, **kv):
        self.kv = kv

    def __enter__(self):
        self.old = {k: os.environ.get(k) for k in self.kv}
        for k, v in self.kv.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def __exit__(self, *a):
        for k, v in self.old.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        return False


def _w(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)


# ---------------------------------------------------------------- 1. switch and trigger
SYN = os.path.join(TMP, "synth")


def synth(name, layers, pads, regions=(), kinds=("S",)):
    p = os.path.join(SYN, name + ".pcbr")
    lines = (["PCBR 1"] + ["LAYER %d %d L%d signal S" % (i, i, i) for i in range(layers)] + ["REGION 0 I * board"]
             + ["REGION %d E * %s" % (i + 1, r) for i, r in enumerate(regions)] + ["NET 0 % 0 0 X"]
             + ["NET %d N%d 0 -1 %s" % (i + 1, i + 1, k) for i, k in enumerate(kinds)] + ["PAD %d" % i for i in range(pads)]
             + ["END"])
    _w(p, "\n".join(lines) + "\n")
    return p


have = S1 is not None
check("1. s1_chain imports", have)
if have:
    for nm in ("switch_on", "is_hard_tier", "triggers", "zone_net_count", "array_region_count", "build_only", "write_only",
               "run_stage", "s3_args", "planner_env", "planner_cmd", "read_only_file", "S1P_LIMIT_S"):
        if not check("1. s1_chain.%s exists" % nm, hasattr(S1, nm)):
            have = False
if have:
    check("1. the stage limit is one named constant, 600 s wall (S1P_LIMIT_S)", S1.S1P_LIMIT_S == 600.0)
    bad = []
    for v in (None, "", "0", "2", "true", "TRUE", "yes", "on", "01", "1.0"):
        with _env(PCBR_S1P=v):
            if S1.switch_on():
                bad.append(v)
    for v in ("1", " 1 "):
        with _env(PCBR_S1P=v):
            if not S1.switch_on():
                bad.append(v)
    check("1. switch: on exactly for '1' (stripped, as PCBR_HUMAN_REF)", not bad)
    CASES = [  # name, layers, pads, regions, kinds, today's tier, hard with PCBR_TIER_HARD=1
        ("m4_arr_z", 4, 900, ("courtyard", "array:U1"), ("S", "Z"), "medium", True),
        ("m8_1657", 8, 1657, (), ("S", "Z", "Z"), "medium", True),
        ("m8_1656", 8, 1656, (), ("Z",), "medium", False),
        ("m6_noarr", 6, 1000, ("courtyard", "arrayU1", "xarray:U2"), ("Z",), "medium", False),
        ("s2_arr", 2, 100, ("array:U1",), ("Z",), "small", False),
        ("m4_arr_noz", 4, 900, ("array:U1",), ("S", "S"), "medium", True),
    ]
    # ladder (MERGE POINT resolved): is_hard_tier reads the tier HARDTIER computed (pipeline._board_tier); the stand-in's
    # cases are kept, the tier now comes from _board_tier with PCBR_TIER_HARD as HARDTIER's switch
    bad1, bad2, bad3 = [], [], []
    for name, nl, n, regs, kinds, tier, hard in CASES:
        p = synth(name, nl, n, regs, kinds)
        if S1.zone_net_count(p) != kinds.count("Z") or S1.array_region_count(p) != sum(r.startswith("array:") for r in regs):
            bad3.append(name)
        for v in (None, "0", "true"):
            with _env(PCBR_TIER_HARD=v):
                t = P._board_tier(p, n, nl)
                if t != tier or S1.is_hard_tier(p, n, nl, t):
                    bad1.append((name, v, t))
        with _env(PCBR_TIER_HARD="1"):
            t = P._board_tier(p, n, nl)
            if (t == "hard") != hard or S1.is_hard_tier(p, n, nl, t) != hard:
                bad2.append((name, "hard", t))
            go, info = S1.triggers(p, n, nl, t)
            if go != (hard and "Z" in kinds) or info.get("hard") != hard:
                bad2.append((name, "trigger", go, info))
        for t in ("small", "medium", "hard"):
            if S1.is_hard_tier(p, n, nl, t) != (t == "hard"):
                bad2.append((name, "tier", t))
    check("1. kind-Z nets and array: REGIONs counted from board.pcbr", not bad3)
    check("1. is_hard_tier (ladder: reads HARDTIER's tier): PCBR_TIER_HARD unset / '0' / 'true' -> today's tier, not hard", not bad1)
    check("1. is_hard_tier (ladder): '1' -> _board_tier 'hard' exactly on medium boards with an array: REGION or > 1656 pads, "
          "and is_hard_tier = (tier == 'hard') for every tier; trigger = hard and >= 1 kind-Z net", not bad2)
    if bad2:
        print("     ", bad2[:4])

# ---------------------------------------------------------------- 2. the ONLY writer on fixture boards
MM = 1000000


def fixture(path, edge=False, hole=False):
    """A 4-layer board (F.Cu S, In1 P, In2 P, B.Cu S) with one zone net GND and two signal nets SIG_A, SIG_B; U1 is a
    ball array inside REGION `array:U1`. edge=True adds the edge cases (see section 2's checks); hole=True adds U9, a
    4x4 ball array of the planner's own with no S0 REGION and three GND balls (the 9-board hole of 11-18). Returns pid
    by name."""
    L = ["PCBR 1", "BOARD fixture%s" % ("_edge" if edge else ""), "SOURCE hand-written",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 4 In1.Cu power P", "LAYER 2 6 In2.Cu power P", "LAYER 3 2 B.Cu signal S",
         "SPAN 0 0 3 through", "REGION 0 I * board", "REGION 1 E * array:U1",
         "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (18500000, 18500000, 21500000, 18500000, 21500000, 21500000, 18500000, 21500000)]
    if edge:
        L += ["REGION 2 E * array:U2", "RPOLY 2 1 4 %d %d %d %d %d %d %d %d" % (50 * MM, 50 * MM, 52 * MM, 50 * MM, 52 * MM, 52 * MM, 50 * MM, 52 * MM),
              "REGION 3 E * array:U3", "RPOLY 3 1 4 %d %d %d %d %d %d %d %d" % (70 * MM, 10 * MM, 72 * MM, 10 * MM, 72 * MM, 12 * MM, 70 * MM, 12 * MM)]
    nets = [("%", "X"), ("SIG_A", "S"), ("SIG_B", "S"), ("GND", "Z")]
    if edge:
        nets += [("VCC", "Z"), ("NC1", "S")]
    for i, (nm, k) in enumerate(nets):
        L.append("NET %d %s 0 %d %s" % (i, nm, 0 if i == 0 else -1, k))
    fps = ["U1", "R1", "J1", "C1", "C2", "C3"] + (["U2", "U3", "H1", "C4", "C5", "C6", "C7"] if edge else []) + (["U9"] if hole else [])
    for i, r in enumerate(fps):
        L.append("FP %d %s 0 0 0 F 0" % (i, r))
    fid = {r: i for i, r in enumerate(fps)}
    pads = [  # name, net, x mm, y mm, attr, layerset
        ("U1.A1", 3, 19, 19, "smd", "0"), ("U1.A2", 1, 20, 19, "smd", "0"), ("U1.A3", 0, 21, 19, "smd", "0"),
        ("U1.B1", 3, 19, 20, "smd", "0"), ("U1.B2", 2, 20, 20, "smd", "0"), ("U1.C3", 3, 21, 21, "smd", "0"),
        ("R1.1", 1, 14, 25, "smd", "0"), ("R1.2", 2, 15, 25, "smd", "0"), ("J1.1", 1, 40, 7, "pth", "*"),
        ("J1.3", 3, 40, 5, "pth", "*"), ("C1.2", 3, 24.5, 20, "smd", "0"), ("C2.2", 3, 30, 30, "smd", "3"),
        ("C3.2", 3, 10, 20, "smd", "0")]
    if edge:
        pads += [("U2.A1", 3, 51, 51, "smd", "0"), ("U3.A1", 4, 71, 11, "smd", "0"), ("H1.1", 3, 22, 20, "smd", "1"),
                 ("C4.2", 3, 23, 20, "smd", "0"), ("C5.1", 3, 21.5, 19.5, "smd", "3"), ("C6.1", 5, 60, 60, "smd", "0"),
                 ("C6.2", 4, 61, 60, "smd", "0"), ("C7.1", 3, 22.5, 20, "smd", "0")]
    if hole:
        for r_, row in enumerate("ABCD"):
            for c_ in range(4):
                nm = "U9.%s%d" % (row, c_ + 1)
                pads.append((nm, 3 if nm in ("U9.A1", "U9.B2", "U9.D4") else 0, 60 + c_, 20 + r_, "smd", "0"))
    pid = {}
    for i, (nm, net, x, y, attr, ls) in enumerate(pads):
        r, num = nm.split(".")
        L.append("PAD %d %d %s %d %d %d %s %s" % (i, fid[r], num, net, int(x * MM), int(y * MM), attr, ls))
        pid[nm] = i
    L.append("ZONE 0 3 1 0 200000 200000 solid 0 0 0")
    if edge:
        L.append("ZONE 1 4 2 0 200000 200000 solid 0 0 0")
    L += ["OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (100 * MM, 100 * MM, 100 * MM, 100 * MM), "END"]
    _w(path, "\n".join(L) + "\n")
    return pid


def planner_files(wd, pid, edge=False, hole=False):
    """The planner's outputs for the fixture: planes.only.txt (J1.3 far, anchor C2.2), planes.json (pad_status, residual
    list, human None; with hole: U9 in `arrays` and its 16 pads in `balls`, as plan_planes writes them), planes.routes
    (one F via + stub)."""
    lines = ["ONLY 3 %d %d" % (pid["J1.3"], pid["C2.2"])]
    if edge:
        lines = ["ONLY 3 %s" % " ".join(str(i) for i in sorted([pid["J1.3"], pid["C4.2"], pid["C2.2"]]))]
    st = {"U1.A1": "ball", "U1.B1": "ball", "U1.C3": "ball", "J1.3": "miss", "C1.2": "milp_site", "C2.2": "root",
          "C3.2": "maze"}
    res = [{"net": "GND", "pads": ["J1.3"], "root_mm_outside_arrays": [3.0], "anchors": ["C2.2"]}]
    if edge:
        lines.append("ONLY 1 %d %d" % (pid["R1.1"], pid["J1.1"]))   # a planner line of a non-zone net: dropped
        st.update({"U2.A1": "ball", "U3.A1": "ball", "H1.1": "root", "C4.2": "root", "C5.1": "milp_site", "C6.2": "no_root_net",
                   "C7.1": "?"})
        res.append({"net": "GND", "pads": ["C4.2"], "root_mm_outside_arrays": [0.5], "anchors": ["C2.2"]})
        res.append({"net": "VCC", "pads": ["C6.2"], "root_mm_outside_arrays": None, "anchors": [], "no_root_net": True})
    _w(os.path.join(wd, "planes.only.txt"), "".join(s + "\n" for s in lines))
    pj = {"board": "fixture", "human": None, "pad_status": st, "residual": {"nets": len(lines), "pads": 1, "list": res},
          "ours": {"via_objects": 1, "misses": 1}, "units": 3, "need_total": 3}
    if hole:
        u9 = [n for n in pid if n.startswith("U9.")]
        pj["arrays"] = [{"ref": "U9", "pads": 16, "grid": [4, 4], "module": False,
                         "bbox": [int(59.5 * MM), int(19.5 * MM), int(63.5 * MM), int(23.5 * MM)]}]
        pj["balls"] = sorted(n.replace(".", "\t") for n in u9)
        st.update({n: "ball" for n in ("U9.A1", "U9.B2", "U9.D4")})
    _w(os.path.join(wd, "planes.json"), json.dumps(pj))
    _w(os.path.join(wd, "planes.routes"), "PCBR-ROUTES 1\nSOURCE 0000000000000000\nSTAGE planes\n"
       "V 3 0 25000000 21000000 600000 300000 F\nT 3 0 -1 200000 F 24500000 20000000 25000000 20500000\n"
       "T 3 0 -1 200000 F 25000000 20500000 25000000 21000000\nEND\n")


def sections(path):
    """s3.only.txt -> {"1": [(net, [pid])], "2": ..., "3": ..., "4": ...} by its comment headers."""
    out, cur = {"1": [], "2": [], "3": [], "4": []}, None
    with open(path, encoding="ascii") as f:
        for ln in f:
            t = ln.split()
            if not t:
                continue
            if t[0] == "#":
                m = re.match(r"^\((\d)\)", t[1]) if len(t) > 1 else None
                cur = m.group(1) if m else cur
                continue
            out[cur].append((int(t[1]), [int(x) for x in t[2:]]))
    return out


if have:
    FX = os.path.join(TMP, "fx")
    pid = fixture(os.path.join(FX, "board.pcbr"))
    planner_files(FX, pid)
    st = S1.write_only(FX)
    got = sections(os.path.join(FX, "s3.only.txt"))
    b = pcbr_io.read_board(os.path.join(FX, "board.pcbr"))
    want1 = [(1, sorted([pid["U1.A2"], pid["R1.1"], pid["J1.1"]])), (2, sorted([pid["U1.B2"], pid["R1.2"]]))]
    check("2. fixture: (1) one line per non-zone net with >= 2 pads, all its pads, in pid order: %s" % got["1"], got["1"] == want1)
    check("2. fixture: (2) the planner's planes.only.txt line of GND as written: %s" % got["2"],
          got["2"] == [(3, [pid["J1.3"], pid["C2.2"]])])
    want3 = [(3, sorted([pid["U1.A1"], pid["U1.B1"], pid["U1.C3"], pid["C1.2"]]))]
    check("2. fixture: (3) GND's balls inside array:U1 + the planner-connected pad nearest to it (C1.2, milp, 3.0 mm; "
          "not C2.2 root 12.0 mm, C3.2 maze 8.5 mm, J1.3 miss): %s" % got["3"], got["3"] == want3)
    m = S1.read_only_file(os.path.join(FX, "s3.only.txt"), b)
    check("2. fixture: pcbr's reading (read_only): 3 nets; GND = the union of its (2) and (3) lines",
          sorted(m) == [1, 2, 3] and set(m[3]) == {pid[n] for n in ("J1.3", "C2.2", "U1.A1", "U1.B1", "U1.C3", "C1.2")})
    check("2. fixture: stats: zone pads 7 (U1.A1/B1/C3, J1.3, C1.2, C2.2, C3.2 on signal layers), joined outside arrays "
          "3, to S3 6, orphans 0, lines 2/1/1/0: %s" % {k: st[k] for k in ("zone_pads", "zone_pads_joined_outside_arrays",
                                                                           "zone_pads_to_s3", "orphans", "lines")},
          st["zone_pads"] == 7 and st["zone_pads_joined_outside_arrays"] == 3 and st["zone_pads_to_s3"] == 6
          and st["orphans"] == 0 and st["lines"] == {"1": 2, "2": 1, "3": 1, "4": 0} and got["4"] == [])
    fo = os.path.join(FX, "full.only.txt")
    S1.main(["full-only", os.path.join(FX, "board.pcbr"), fo])
    mf = S1.read_only_file(fo, b)
    allp = {}
    for j, p_ in enumerate(b["pads"]):
        if p_["net"] > 0:
            allp.setdefault(p_["net"], []).append(j)
    check("2. `s1_chain.py full-only` (§2e's identity run on the box): every net with >= 2 pads, all its pads",
          mf == {n: ps for n, ps in allp.items() if len(ps) >= 2})
    # the edge fixture
    FE = os.path.join(TMP, "fe")
    pe = fixture(os.path.join(FE, "board.pcbr"), edge=True)
    planner_files(FE, pe, edge=True)
    se = S1.write_only(FE)
    ge = sections(os.path.join(FE, "s3.only.txt"))
    check("2. edge: (1) a one-pad net (NC1) gets no line; the zone nets none: %s" % [n for n, _ in ge["1"]],
          [n for n, _ in ge["1"]] == [1, 2])
    check("2. edge: (2) a planner line of a non-zone net (SIG_A) is dropped, counted: %s" % ge["2"],
          ge["2"] == [(3, sorted([pe["J1.3"], pe["C4.2"], pe["C2.2"]]))] and se["planner_lines_not_zone"] == 1)
    g3 = {(n, tuple(ps)) for n, ps in ge["3"]}
    w_u1 = (3, tuple(sorted([pe["U1.A1"], pe["U1.B1"], pe["U1.C3"], pe["C5.1"], pe["C1.2"]])))
    w_u2 = (3, tuple(sorted([pe["U2.A1"], pe["C2.2"]])))
    check("2. edge: (3) array:U1: a pad on the REGION's edge (C5.1, B.Cu) is inside; the anchor is C1.2, not H1.1 "
          "(root but on a plane layer only, nearer), not C4.2 (root but in the planner's residual list, nearer): %s" % ge["3"],
          w_u1 in g3)
    check("2. edge: (3) array:U2 (one GND ball): ball + the planner-connected pad nearest to U2 (C2.2, not C1.2)", w_u2 in g3)
    check("2. edge: (3) array:U3 (one VCC ball; VCC has no planner-connected pad): the whole net VCC goes to S3 "
          "(U3.A1 and the no-plane pad C6.2), once: %s" % ge["3"],
          (4, tuple(sorted([pe["U3.A1"], pe["C6.2"]]))) in g3 and len(ge["3"]) == 3 and se["arrays_no_anchor"] == 1
          and se["whole_nets"] == 1 and se["whole_net_names"] == ["VCC"])
    check("2. edge: no orphan: every zone pad is joined or listed; (4) has nothing left: %s" % se["orphan_pads"],
          se["orphans"] == 0 and ge["4"] == [])
    check("2. edge: C7.1 (status '?', not in the residual list: joined by the planner's verification) and H1.1 (root, "
          "plane layer only) count as joined, not listed; neither is an anchor though nearer to U1: joined outside "
          "arrays %s, anchor candidates %s" % (se["zone_pads_joined_outside_arrays"], se["anchor_candidates"]),
          se["zone_pads_joined_outside_arrays"] == 5 and se["anchor_candidates"] == 3 and w_u1 in g3
          and not any(pe["C7.1"] in ps or pe["H1.1"] in ps for _, ps in ge["3"] + ge["4"]))
    # rule (4) alone: a GND pad inside one of the planner's array boxes (where it lists no unconnected pad) whose status
    # does not say it was joined ("?")
    FM = os.path.join(TMP, "fm")
    pm = fixture(os.path.join(FM, "board.pcbr"))
    planner_files(FM, pm)
    pjm = json.load(open(os.path.join(FM, "planes.json"), encoding="utf-8"))
    pjm["pad_status"]["C3.2"] = "?"
    pjm["arrays"] = [{"ref": "Q1", "pads": 16, "grid": [4, 4], "module": False, "bbox": [9 * MM, 19 * MM, 11 * MM, 21 * MM]}]
    pjm["balls"] = []
    _w(os.path.join(FM, "planes.json"), json.dumps(pjm))
    sm = S1.write_only(FM)
    gm = sections(os.path.join(FM, "s3.only.txt"))
    check("2. rule (4): a zone pad the planner neither joined nor listed (C3.2, '?' inside a planner array box) goes to "
          "S3 with its net's nearest anchor (C1.2, 14.5 mm; not C2.2 22.4 mm): %s" % gm["4"],
          gm["4"] == [(3, sorted([pm["C3.2"], pm["C1.2"]]))] and sm["zone_pads_rule4"] == 1 and sm["orphans"] == 0)
    # code check 甲-1 (director 11-18 14:1x): inside the planner's boxes pad_status is not its verification. C3.2 reads
    # "maze" but the planner's best round left it unconnected (integrity: 1 unconnected pad, 0 outside the arrays; the
    # planner lists no per-pad result inside its boxes)
    pjm["pad_status"]["C3.2"] = "maze"
    pjm["integrity"] = [{"unconnected_pads": 1, "unconnected_pads_outside_arrays": 0}]
    pjm["integrity_best_round"] = 0
    _w(os.path.join(FM, "planes.json"), json.dumps(pjm))
    sm2 = S1.write_only(FM)
    gm2 = sections(os.path.join(FM, "s3.only.txt"))
    check("2. verified only (甲-1): a pad inside a planner box whose status reads maze but which the best round left "
          "unconnected (C3.2) is listed for S3 under (4) with its nearest verified anchor (C1.2): %s" % gm2["4"],
          gm2["4"] == [(3, sorted([pm["C3.2"], pm["C1.2"]]))] and sm2["zone_pads_rule4"] == 1 and sm2["orphans"] == 0
          and sm2["zone_pads_in_planner_boxes"] == 1)
    # anchors come only from the verified set: C1.2 (milp, 3.0 mm from array:U1, the nearest) inside a planner box Q2
    pjm["arrays"] = [{"ref": "Q2", "pads": 16, "grid": [4, 4], "module": False, "bbox": [24 * MM, 19 * MM, 25 * MM, 21 * MM]}]
    _w(os.path.join(FM, "planes.json"), json.dumps(pjm))
    sm3 = S1.write_only(FM)
    gm3 = sections(os.path.join(FM, "s3.only.txt"))
    check("2. verified only (甲-1): a pad inside a planner box (C1.2, milp, 3.0 mm) is no anchor: array:U1's anchor is "
          "C3.2 (maze, 8.5 mm), and C1.2 goes to S3 under (4) with C2.2 (11.4 mm; C3.2 14.5 mm): %s / %s" % (gm3["3"], gm3["4"]),
          gm3["3"] == [(3, sorted([pm["U1.A1"], pm["U1.B1"], pm["U1.C3"], pm["C3.2"]]))]
          and gm3["4"] == [(3, sorted([pm["C1.2"], pm["C2.2"]]))] and sm3["orphans"] == 0)
    # the module flag: plan_planes' verification covers module boxes (in_array skips them), so the residual check decides
    pjm["arrays"][0]["module"] = True
    _w(os.path.join(FM, "planes.json"), json.dumps(pjm))
    S1.write_only(FM)
    gm4 = sections(os.path.join(FM, "s3.only.txt"))
    check("2. a module box (plan_planes.py:434-441 skips it in in_array, so its pads are in the residual check): C1.2 "
          "inside it is joined and the anchor again: %s" % gm4["3"],
          gm4["3"] == [(3, sorted([pm["U1.A1"], pm["U1.B1"], pm["U1.C3"], pm["C1.2"]]))] and gm4["4"] == [])
    # the independent invariant (cover_check: planes.json and the file as written) against the bd60443 rule (inside a
    # box: joined on pad_status alone), the real code of bd60443 (fix check 丙-6), loaded as survey_fix.py loads it
    BD60443_BLOB = "7c99429552e9656cbb793bae79b9c18bf1d30143"   # git rev-parse bd60443:py/s1_chain.py

    def load_bd60443():
        path = S1_OLD or (os.path.join(os.path.dirname(os.path.abspath(OLD)), "s1_chain_bd60443.py") if OLD else None)
        if not path or not os.path.isfile(path):
            return None, path
        import hashlib
        import importlib.util
        data = open(path, "rb").read()
        if hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest() != BD60443_BLOB:
            return None, path
        spec = importlib.util.spec_from_file_location("s1_chain_bd60443", path)
        mod = importlib.util.module_from_spec(spec)
        keep = list(sys.path)
        try:
            spec.loader.exec_module(mod)
        finally:
            sys.path[:] = keep   # its module code puts its own dir first
        return mod, path
    OLD_S1, old_s1_path = load_bd60443()
    check("2. the old rule is the real code: s1_chain.py at bd60443 (git blob %s) from %s" % (BD60443_BLOB[:7], old_s1_path),
          OLD_S1 is not None)
    bm = pcbr_io.read_board(os.path.join(FM, "board.pcbr"))
    FM_ONLY, FM_TMP = os.path.join(FM, "s3.only.txt"), os.path.join(FM, "s3.only.txt.tmp")
    Q1 = {"ref": "Q1", "pads": 16, "grid": [4, 4], "module": False, "bbox": [9 * MM, 19 * MM, 11 * MM, 21 * MM]}
    Q2 = {"ref": "Q2", "pads": 16, "grid": [4, 4], "module": False, "bbox": [24 * MM, 19 * MM, 25 * MM, 21 * MM]}

    def put(pj_, only=None):
        """the planner's outputs in FM: the fixture's (planes.only.txt: J1.3 with C2.2), planes.json = pj_, and
        planes.only.txt = `only` when given"""
        planner_files(FM, pm)
        _w(os.path.join(FM, "planes.json"), json.dumps(pj_))
        if only is not None:
            _w(os.path.join(FM, "planes.only.txt"), only)

    def stage_fm(pj_, only=None):
        return S1.run_stage(FM, os.path.join(FM, "board.pcbr"), "pcbr", {}, lambda c, t, e: (put(pj_, only), (0, "", "", 1.0))[1])

    def old_rule(pj_, only=None):
        """joined_pads as at bd60443: build_only's lines (by part, and merged by net as pcbr reads them), write_only's
        ValueError (None if it wrote the file), the stage record, and whether an s3.only.txt or .tmp is left"""
        put(pj_, only)
        if os.path.exists(FM_ONLY):
            testkeep.remove(FM_ONLY)
        S1.joined_pads = OLD_S1.joined_pads
        try:
            parts, _ = S1.build_only(bm, S1.read_planner_lines(os.path.join(FM, "planes.only.txt")), pj_)
            try:
                S1.write_only(FM)
                err = None
            except ValueError as e:
                err = str(e)
            rec = stage_fm(pj_, only)
        finally:
            S1.joined_pads = real_jp
        lines = [ln for k in ("1", "2", "3", "4") for ln in parts[k]]
        merged = {}
        for n_, ps_ in lines:
            e_ = merged.setdefault(n_, [])
            e_ += [i for i in ps_ if i not in e_]
        return parts, merged, err, rec, os.path.exists(FM_ONLY) or os.path.exists(FM_TMP)
    real_jp = S1.joined_pads
    if OLD_S1 is not None:
        # C3.2 ('maze') inside box Q1: bd60443 joins it, so nothing lists it
        pjm["arrays"] = [Q1]
        _, _, r, recm, left = old_rule(pjm)
        check("2. the invariant is not tautological: with joined_pads as at bd60443 (C3.2 joined on 'maze' inside the "
              "box), cover_check refuses the file ('invariant: 1 zone pads ... (C3.2)'), no s3.only.txt / .tmp, the stage "
              "falls back with that reason: %s" % (recm.get("fallback") or "")[:120],
              r is not None and r.startswith("invariant: 1 zone pads") and "C3.2" in r and not recm["ok"]
              and "invariant" in (recm.get("fallback") or "") and not left)
        # fix check 乙-1: C1.2 (milp) inside box Q2. bd60443 joins it and makes it array:U1's anchor, so every in-box pad
        # is listed and every pad is listed or verified joined; U1's line ends on a pad the planner never verified.
        # The anchor test is per net, as pcbr merges the lines of a net: with the planner's line (J1.3 + C2.2) GND holds
        # a verified pad (C2.2), and S3 routes U1's balls in one net with it
        pjm["arrays"] = [Q2]
        parts, merged, r, recm, left = old_rule(pjm)
        u1 = [pm[n] for n in ("U1.A1", "U1.B1", "U1.C3", "C1.2")]
        check("2. anchors, per net (fix check 乙-1): with joined_pads as at bd60443 and box Q2 around C1.2, bd60443 "
              "writes (2) J1.3 + C2.2, (3) U1's balls + C1.2 (its anchor, in the box), (4) none; GND as pcbr merges it "
              "holds a verified pad (C2.2, on the planner's line), so cover_check passes it: %s" % parts["3"],
              parts["2"] == [(3, sorted([pm["J1.3"], pm["C2.2"]]))] and parts["3"] == [(3, u1)] and parts["4"] == []
              and S1.cover_check(bm, pjm, merged) == [] and r is None and recm["ok"])
        # the refusal: the same without the planner's line. GND's listed pads (U1's balls + C1.2 under (3), J1.3 + C1.2
        # under (4)) hold no verified pad: an island, which every pad being listed does not catch
        parts, merged, r, recm, left = old_rule(pjm, only="")
        isl = u1 + [pm["J1.3"]]
        check("2. anchors verified (fix check 乙-1): with joined_pads as at bd60443, box Q2 around C1.2 (array:U1's anchor, "
              "every in-box pad listed) and no planner line, GND's listed pads (U1's balls, C1.2, J1.3) hold no verified "
              "pad; cover_check refuses the file ('invariant: 5 zone pads ... (U1.A1, U1.B1, U1.C3, C1.2, J1.3)'), no "
              "s3.only.txt / .tmp, the stage falls back with that reason: %s" % (recm.get("fallback") or "")[:160],
              parts["2"] == [] and parts["3"] == [(3, u1)] and parts["4"] == [(3, sorted([pm["J1.3"], pm["C1.2"]]))]
              and S1.cover_check(bm, pjm, merged) == isl
              and r is not None and r.startswith("invariant: 5 zone pads") and r.endswith("(U1.A1, U1.B1, U1.C3, C1.2, J1.3)")
              and not recm["ok"] and "invariant" in (recm.get("fallback") or "") and not left)
    # fix check 丙-1: an exception other than ValueError in write_only's checks leaves no .tmp either
    real_cc = S1.cover_check

    def cc_raises(*a, **k):
        raise RuntimeError("cover_check crashed")
    pjm["arrays"] = [Q2]
    put(pjm)
    if os.path.exists(FM_ONLY):
        testkeep.remove(FM_ONLY)
    S1.cover_check = cc_raises
    try:
        try:
            S1.write_only(FM)
            r = None
        except RuntimeError as e:
            r = str(e)
        recm = stage_fm(pjm)
    finally:
        S1.cover_check = real_cc
    check("2. a non-ValueError in write_only's checks (fix check 丙-1: cover_check raising RuntimeError): write_only "
          "raises it, no s3.only.txt / .tmp left, the stage falls back with that reason: %s" % (recm.get("fallback") or "")[:120],
          r == "cover_check crashed" and not recm["ok"] and "RuntimeError" in (recm.get("fallback") or "")
          and not os.path.exists(FM_ONLY) and not os.path.exists(FM_TMP))
    sm5 = S1.write_only(FM)
    check("2. the current rule on the same planes.json (box Q2): the file is written, orphans 0", sm5["orphans"] == 0
          and os.path.exists(FM_ONLY) and not os.path.exists(FM_TMP))
    # LADDER diff check 丙-D5: the anchor rule asks for a signal-role layer too, as rule (3) / (4) anchors do. GND as pcbr
    # merges it (U1's balls, C1.2 inside box Q2, J1.3, C2.2) holds one verified pad, C2.2 (B.Cu, role S)
    import copy
    gl = {3: sorted([pm[n] for n in ("U1.A1", "U1.B1", "U1.C3", "C1.2", "J1.3", "C2.2")])}
    bm_p = copy.deepcopy(bm)
    bm_p["pads"][pm["C2.2"]]["layers"] = [1]   # In1.Cu, role P: pcbr drops the pad as a pin (detail.rs:1878)
    check("2. anchors on a signal layer (LADDER 丙-D5): GND's only verified listed pad C2.2 on B.Cu (role S) passes; the "
          "same pad on In1.Cu only (role P) is no anchor and cover_check refuses GND's listed pads",
          bm["layers"][3]["role"] == "S" and bm["layers"][1]["role"] == "P" and bm["pads"][pm["C2.2"]]["layers"] == [3]
          and S1.cover_check(bm, pjm, gl) == [] and S1.cover_check(bm_p, pjm, gl) == gl[3])
    # the hole of 11-18 (director's ruling): balls of the planner's own array outside every S0 REGION
    FH = os.path.join(TMP, "fh")
    ph = fixture(os.path.join(FH, "board.pcbr"), hole=True)
    planner_files(FH, ph, hole=True)
    sh = S1.write_only(FH)
    gh = sections(os.path.join(FH, "s3.only.txt"))
    bh = pcbr_io.read_board(os.path.join(FH, "board.pcbr"))
    u9 = sorted(ph[n] for n in ("U9.A1", "U9.B2", "U9.D4"))
    check("2. hole: the planner's own array U9 (4x4, no S0 REGION): its GND balls go to S3 under (3) with the anchor "
          "nearest to U9's box (C2.2, 30.2 mm; not C1.2 35 mm): %s" % gh["3"],
          (3, sorted(u9 + [ph["C2.2"]])) in gh["3"] and sh["planner_array_lines"] == 1 and sh["orphans"] == 0)
    pjh = json.load(open(os.path.join(FH, "planes.json"), encoding="utf-8"))
    old_rules = gh["1"] + gh["2"] + [ln for ln in gh["3"] if ph["U9.A1"] not in ln[1]]
    old_listed = {}
    for n_, ps_ in old_rules:
        old_listed.setdefault(n_, []).extend(ps_)
    miss = S1.cover_check(bh, pjh, old_listed)
    check("2. hole: the invariant catches the 9-board hole: with the lines of §3.2 as first built (S0 REGIONs only, no "
          "rule (4)), cover_check returns exactly U9's three GND balls: %s" % [S1._pad_key(bh, i) for i in miss], miss == u9)
    check("2. hole: cover_check on the file as written: nothing", S1.cover_check(bh, pjh, S1.read_only_file(
          os.path.join(FH, "s3.only.txt"), bh)) == [])
    # pcbr's rules for ONLY files (detail.rs read_only)
    bad = []
    for text, ok in (("# c\n\nONLY 1 %d %d\n" % (pid["R1.1"], pid["J1.1"]), True),
                     ("ONLY 1 %d\n" % pid["R1.1"], False), ("ONLY 0 1 2\n", False), ("ONLY 9 1 2\n", False),
                     ("ONLY 1 %d %d\n" % (pid["R1.1"], pid["R1.2"]), False), ("ONLX 1 %d %d\n" % (pid["R1.1"], pid["J1.1"]), False),
                     ("ONLY 1 %d %d\nONLY 1 %d %d\n" % (pid["R1.1"], pid["J1.1"], pid["U1.A2"], pid["R1.1"]), True)):
        fp = os.path.join(TMP, "only_case.txt")
        _w(fp, text)
        try:
            mm = S1.read_only_file(fp, b)
            r = True
        except ValueError:
            r, mm = False, None
        if r != ok:
            bad.append(text)
        if ok and text.count("ONLY 1") == 2 and mm[1] != [pid["R1.1"], pid["J1.1"], pid["U1.A2"]]:
            bad.append("merge " + text)
    check("2. read_only_file = detail.rs read_only: comments / blanks skipped, < 2 pads, net 0, unknown net, a pad of "
          "another net, a bad keyword rejected; lines of one net merged in first-seen order", not bad)
    # a planner line pcbr would reject: the writer raises and leaves no s3.only.txt
    FB = os.path.join(TMP, "fb")
    pb = fixture(os.path.join(FB, "board.pcbr"))
    planner_files(FB, pb)
    _w(os.path.join(FB, "planes.only.txt"), "ONLY 3 %d %d\n" % (pb["J1.3"], pb["R1.1"]))
    try:
        S1.write_only(FB)
        r = False
    except ValueError:
        r = True
    check("2. a planner line with a pad of another net: write_only raises, no s3.only.txt (nor its .tmp) left",
          r and not os.path.exists(os.path.join(FB, "s3.only.txt")) and not os.path.exists(os.path.join(FB, "s3.only.txt.tmp")))

# ---------------------------------------------------------------- 3. leak: the planner's argv and env (run_stage)
if have:
    LK = os.path.join(TMP, "lk")
    pl = fixture(os.path.join(LK, "board.pcbr"))
    seen = {}

    def fake_run(mode):
        def run(cmd, timeout, env):
            seen.update(cmd=list(cmd), timeout=timeout, env=dict(env))
            wd = cmd[2]
            if mode == "timeout":
                return -9, "", "timeout", float(timeout)
            if mode == "rc":
                return 1, "", "Traceback ...", 2.0
            if mode != "missing":
                planner_files(wd, pl)
            if mode == "human":
                pj = json.load(open(os.path.join(wd, "planes.json"), encoding="utf-8"))
                pj["human"] = {"vias": 10}
                _w(os.path.join(wd, "planes.json"), json.dumps(pj))
            if mode == "badline":
                _w(os.path.join(wd, "planes.only.txt"), "ONLY 3 %d %d\n" % (pl["J1.3"], pl["R1.1"]))
            if mode == "guard":
                raise RuntimeError("LeakError: argv names a judge file")
            return 0, "", "", 3.0
        return run

    base_env = dict(os.environ, PCBR_HUMAN_REF="1", PCBR_ESC_A17="1", Pcbr_Esc_A17="1", PCBR_PP_FAR_MM="2",
                    Pcbr_Pp_Resid_D0="0", PCBR_PP_MILP_NODES="2000", OTHER="x")
    rec = S1.run_stage(LK, os.path.join(LK, "board.pcbr"), r"C:\x\pcbr.exe", base_env, fake_run("ok"))
    keys = {k.upper() for k in seen["env"]}
    check("3. the planner's env has no PCBR_HUMAN_REF / PCBR_ESC_A17 (any case); other variables kept",
          "PCBR_HUMAN_REF" not in keys and "PCBR_ESC_A17" not in keys and seen["env"].get("OTHER") == "x")
    check("3. the planner runs on its residual defaults (乙-2): PCBR_PP_FAR_MM and PCBR_PP_RESID_D0 removed (any case); "
          "other PCBR_PP_* kept", "PCBR_PP_FAR_MM" not in keys and "PCBR_PP_RESID_D0" not in keys
          and seen["env"].get("PCBR_PP_MILP_NODES") == "2000")
    c = seen["cmd"]
    check("3. the planner's argv: <python> plan_planes.py <wd> --out <wd>\\planes.routes --json <wd>\\planes.json --pcbr "
          "<pcbr>; no --judge-dir; wall limit 600 s",
          os.path.basename(c[1]) == "plan_planes.py" and c[2] == LK and c[3:] == ["--out", os.path.join(LK, "planes.routes"),
                                                                                 "--json", os.path.join(LK, "planes.json"),
                                                                                 "--pcbr", r"C:\x\pcbr.exe"]
          and not any("judge" in str(a).lower() for a in c) and seen["timeout"] == 600.0)
    check("3. a good stage: ok, human_none, s3.only.txt in place, pre counts (1 via, 2 tracks, all F)",
          rec["ok"] and rec["fallback"] is None and rec["human_none"] is True and os.path.exists(os.path.join(LK, "s3.only.txt"))
          and rec["pre"] == {"tracks": 2, "vias": 1, "not_fixed": 0})
    exp = {"timeout": "timeout", "rc": "planner rc=1", "human": "leak: planes.json human", "badline": "s3.only.txt not written",
           "missing": "planner outputs missing", "guard": "planner not run"}
    badf = []
    for mode, want in exp.items():
        r = S1.run_stage(LK, os.path.join(LK, "board.pcbr"), r"C:\x\pcbr.exe", base_env, fake_run(mode))
        if r["ok"] or not str(r.get("fallback") or "").startswith(want) or os.path.exists(os.path.join(LK, "s3.only.txt")):
            badf.append((mode, r))
        if mode == "human" and r.get("human_none") is not False:
            badf.append((mode, "human_none"))
    check("3. fallbacks (timeout, planner rc, human not None, writer error, missing outputs, guard error): not ok, the "
          "reason recorded, no s3.only.txt left for S3", not badf)
    if badf:
        print("     ", badf[:3])
    # the planner's source: a human file only through --judge-dir or PCBR_HUMAN_REF=1
    src = open(os.path.join(PY, "plan_planes.py"), encoding="utf-8").read()
    check("3. plan_planes.py: `hd = judge_dir if judge_dir else (wd if HUMAN_REF else None)`, HUMAN_REF from "
          "PCBR_HUMAN_REF, human.routes / human_stats.json read only under `if hd`, `human` None when not hd",
          "hd = judge_dir if judge_dir else (wd if HUMAN_REF else None)" in src
          and 'HUMAN_REF = os.environ.get("PCBR_HUMAN_REF", "").strip() == "1"' in src
          and src.count('"human.routes"') == 1 and src.count('"human_stats.json"') == 1
          and 'out["human"] = None' in src and "if not hd:" in src)

# 3b. the real planner on one stored S0 board, its `pcbr check` faked (no violation): planes.json human None
if have and PLANNER_BOARD:
    PB = os.path.join(TMP, "pb")
    os.makedirs(PB)
    shutil.copyfile(os.path.join(PLANNER_BOARD, "board.pcbr"), os.path.join(PB, "board.pcbr"))
    fake_pcbr = os.path.join(TMP, "pcbr_check_fake.cmd")
    _w(fake_pcbr, "@echo off\r\nif \"%1\"==\"check\" type nul > \"%5\"\r\nexit /b 0\r\n")

    def real_run(cmd, timeout, env):
        t = time.time()
        try:
            p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, env=env,
                               creationflags=getattr(subprocess, "BELOW_NORMAL_PRIORITY_CLASS", 0))
            return p.returncode, p.stdout, p.stderr, time.time() - t
        except subprocess.TimeoutExpired:
            return -9, "", "timeout", time.time() - t

    env0 = dict(os.environ, PCBR_HUMAN_REF="1", PCBR_ESC_A17="1", OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
    rec = S1.run_stage(PB, os.path.join(PB, "board.pcbr"), fake_pcbr, env0, real_run)
    pj = json.load(open(os.path.join(PB, "planes.json"), encoding="utf-8")) if os.path.exists(os.path.join(PB, "planes.json")) else {}
    print("     3b. %s: %s" % (os.path.basename(PLANNER_BOARD), json.dumps({k: rec.get(k) for k in ("ok", "fallback", "rc", "planner_s", "writer_s", "human_none", "pre")})))
    if rec.get("only"):
        print("     3b. only: %s" % json.dumps({k: v for k, v in rec["only"].items() if k not in ("orphan_pads", "arrays_no_anchor_list", "short_lines_list")}))
        print("     3b. orphan pads: %s" % rec["only"]["orphan_pads"][:30])
    check("3b. the real planner (PCBR_HUMAN_REF=1 and PCBR_ESC_A17=1 in the parent env): planes.json human is None and "
          "human_ref false; s3.only.txt passes pcbr's rules", rec.get("ok") and pj.get("human", 1) is None
          and pj.get("human_ref") is False)
    if rec.get("only"):
        NOTES.append("3b planner run: %s" % json.dumps({k: rec["only"][k] for k in ("lines", "zone_pads", "zone_pads_in_arrays",
                                                                                   "zone_pads_joined_outside_arrays", "zone_pads_to_s3", "zone_pads_rule4",
                                                                                   "zone_pads_in_planner_boxes", "whole_nets", "orphans", "only_nets", "only_pads")}))

# ---------------------------------------------------------------- 4. pre copper (PC: the S3 half, stored M3 runs)
pc = {"planes": 0, "missing": 0}
if M3:
    tot = []
    for d in sorted(glob.glob(os.path.join(M3, "*"))):
        if not (os.path.exists(os.path.join(d, "planes.routes")) and os.path.exists(os.path.join(d, "final.routes"))):
            continue
        pre = pcbr_io.read_routes(os.path.join(d, "planes.routes"))
        r = {"board": os.path.basename(d), "S3": pre_in(pre, pcbr_io.read_routes(os.path.join(d, "final.routes")))}
        ap = os.path.join(d, "sign", "apply.json")
        if os.path.exists(ap):
            r["apply"] = pre_in_apply(pre, json.load(open(ap, encoding="utf-8")))
        tot.append(r)
        print("     4. %s" % json.dumps(r))
    check("4. S3 half on %d stored M3 runs (%s): every F item of planes.routes is in S3's output (`pcbr detail --pre`, "
          "final.routes; D:4846) and in the sign-off's apply.json" % (len(tot), M3),
          tot and all(r["S3"]["missing_tracks"] == 0 and r["S3"]["missing_vias"] == 0 and r["S3"]["f_flag_lost"] == 0
                      and r.get("apply", {}).get("missing_vias", 0) == 0 and r.get("apply", {}).get("missing_tracks", 0) == 0
                      for r in tot))
    note("4. the S5 half (F copper of planes.routes in opt.routes) needs a real run: on the box, `test_planefirst.py "
         "--pre-check <wd> ...` on PLANEFIRST work dirs")
# the check itself on synthetic routes: a split track still counts, a moved via does not
pre_ = {"tracks": [{"net": 3, "layer": 0, "width": 2, "flags": "F", "a": (0, 0), "b": (10, 0)}],
        "vias": [{"net": 3, "sid": 0, "x": 10, "y": 0, "dia": 6, "drill": 3, "flags": "F"}]}
out_ok = {"tracks": [{"net": 3, "layer": 0, "width": 2, "flags": "F", "a": (4, 0), "b": (10, 0)},
                     {"net": 3, "layer": 0, "width": 2, "flags": "F", "a": (0, 0), "b": (4, 0)}],
          "vias": [{"net": 3, "sid": 0, "x": 10, "y": 0, "dia": 6, "drill": 3, "flags": "F"}]}
out_bad = {"tracks": [{"net": 3, "layer": 0, "width": 2, "flags": "F", "a": (0, 0), "b": (6, 0)}],
           "vias": [{"net": 3, "sid": 0, "x": 11, "y": 0, "dia": 6, "drill": 3, "flags": "F"}]}
r1, r2 = pre_in(pre_, out_ok), pre_in(pre_, out_bad)
check("4. pre_in: a fixed track split at a T-junction is found; a shortened track and a moved via are missing",
      r1["missing_tracks"] == 0 and r1["missing_vias"] == 0 and r2["missing_tracks"] == 1 and r2["missing_vias"] == 1)

# ---------------------------------------------------------------- 5 / 6. run_board end to end with fakes
DATA = r"C:\Users\notin\pcb-route-data\runs"
SETS = {
    "HT35": os.path.join(DATA, "ht35_s0_e8afcb3", "boards", "*", "board.pcbr"),
    "HT35b": os.path.join(DATA, "roles_r", "run3", "one_base", "H*", "board.pcbr"),
    "PWM36": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pwm36_9c73490_T2R_off", "boards", "*", "board.pcbr"),
    "PW679": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr"),
}
samples = [{"set": s, "id": os.path.basename(os.path.dirname(p)), "path": p} for s, pat in SETS.items()
           for p in sorted(glob.glob(pat))]
PCBR_FAKE = os.path.join(TMP, "pcbr_fake")
ORIG = os.path.join(TMP, "orig.kicad_pcb")
with open(ORIG, "w") as f:
    f.write("(kicad_pcb)")


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    if len(cmd) > 1 and os.path.basename(str(cmd[1])) == "plan_planes.py":
        return "planner"
    return "pcbr " + str(cmd[1])


FIXED_MT = 4.1e9   # 2099: the fakes' outputs' mtime, as test_pass1_retry / test_signoff_kicad (router 1b94070)


def _fix(path):
    # one fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat; after every attempt's start, so 1b94070's
    # S0 / S0j step records read a report as written by its attempt (kicad_step._written; before, 1.7e9: every S0 step
    # read "no_report" and ran 3 times with RETRY_WAIT_S = 10 s waits)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    _fix(path)


def planner_balls(b):
    """the planner's own array balls (plan_planes.py:303-326): pads of footprints with >= 16 smd / conn pads on a grid"""
    import math
    by_fp, ball = {}, set()
    for i, p in enumerate(b["pads"]):
        if p["attr"] in ("smd", "conn"):
            by_fp.setdefault(p["fp"], []).append(i)
    for fid, ids in by_fp.items():
        if len(ids) < 16:
            continue
        rot = -math.radians(b["fps"][fid]["rot_mdeg"] / 1000.0)
        cx, cy = b["fps"][fid]["x"], b["fps"][fid]["y"]
        xs, ys = [], []
        for i in ids:
            dx, dy = b["pads"][i]["x"] - cx, b["pads"][i]["y"] - cy
            xs.append(round((dx * math.cos(rot) - dy * math.sin(rot)) / 10000.0))
            ys.append(round((dx * math.sin(rot) + dy * math.cos(rot)) / 10000.0))
        if len(set(xs)) >= 4 and len(set(ys)) >= 4 and len(ids) >= 0.5 * len(set(xs)) * len(set(ys)):
            ball.update(ids)
    return ball


FAKE_TRUTH = {}   # wd -> pad ids the fake planner's copper truly joins (its own truth; s1_chain never sees it)


def fake_planner(wd, mode):
    """planes.routes / planes.only.txt / planes.json for a stored board: every zone pad outside the array: REGIONs is
    'root' (a ball of the planner's own arrays: 'ball', as the planner never joins one) except the first one of the
    first zone net, which is far (a residual line to the second). Code check 甲-1's worst case: a non-ball pad inside
    one of the planner's own (non-module) array boxes reads 'maze' but the best round left it unconnected, and, as
    plan_planes does, no residual entry says so. FAKE_TRUTH[wd] holds the pads truly joined."""
    b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    zone = [n for n in range(1, len(b["nets"])) if b["nets"][n]["kind"] == "Z"]
    arrays = [rg["polys"] for rg in b["regions"] if rg["name"].startswith("array:")]
    balls = planner_balls(b)
    # the planner's `arrays` / `balls` (bbox: ball centres +- 0.5 mm here; module: bbox over a quarter of the board)
    by_fp = {}
    for i in balls:
        by_fp.setdefault(b["pads"][i]["fp"], []).append(i)
    ox = [x for poly in b["outline"] for ring in poly for x, _ in ring] or [0]
    oy = [y for poly in b["outline"] for ring in poly for _, y in ring] or [0]
    area = (max(ox) - min(ox)) * (max(oy) - min(oy))
    arrs = []
    for fid, ids in sorted(by_fp.items()):
        xs, ys = [b["pads"][i]["x"] for i in ids], [b["pads"][i]["y"] for i in ids]
        bb = [min(xs) - 500000, min(ys) - 500000, max(xs) + 500000, max(ys) + 500000]
        arrs.append({"ref": b["fps"][fid]["ref"], "pads": len(ids), "module": (bb[2] - bb[0]) * (bb[3] - bb[1]) > 0.25 * area,
                     "bbox": bb})
    boxes = [a["bbox"] for a in arrs if not a["module"]]
    st, lines, res, truth = {}, [], [], set()
    for n in zone:
        ps = [i for i, p in enumerate(b["pads"]) if p["net"] == n and not any(S1.in_poly(p["x"], p["y"], r) for polys in arrays for r in polys)]
        for i in ps:
            p = b["pads"][i]
            inbox = any(x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1 for x0, y0, x1, y1 in boxes)
            st["%s.%s" % (b["fps"][p["fp"]]["ref"], p["num"])] = "ball" if i in balls else ("maze" if inbox else "root")
            if i not in balls and not inbox:
                truth.add(i)
        ps = [i for i in ps if i not in balls]
        if n == zone[0] and len(ps) >= 2:
            k0 = "%s.%s" % (b["fps"][b["pads"][ps[0]]["fp"]]["ref"], b["pads"][ps[0]]["num"])
            st[k0] = "miss"
            truth.discard(ps[0])
            lines.append("ONLY %d %d %d" % (n, ps[0], ps[1]))
            res.append({"net": b["nets"][n]["name"], "pads": [k0], "anchors": []})
    FAKE_TRUTH[os.path.normcase(os.path.abspath(wd))] = truth
    if mode == "badline":
        lines = ["ONLY %d 0 1" % zone[0]]
    _write(os.path.join(wd, "planes.only.txt"), "".join(s + "\n" for s in lines))
    pj = {"board": b["name"], "human": {"vias": 1} if mode == "human" else None, "pad_status": st,
          "residual": {"nets": len(lines), "list": res}, "ours": {"via_objects": 0}, "arrays": arrs,
          "balls": sorted("%s\t%s" % (b["fps"][b["pads"][i]["fp"]]["ref"], b["pads"][i]["num"]) for i in balls)}
    if mode != "missing":
        _write(os.path.join(wd, "planes.json"), json.dumps(pj))
    _write(os.path.join(wd, "planes.routes"), "PCBR-ROUTES 1\nSOURCE %s\nSTAGE planes\nEND\n" % b["hash"])


class Fake:
    """subprocess.run stand-in. S0 `one` / `ref` copy the sample's stored board.pcbr; the planner writes fake_planner's
    files (mode: ok, rc, timeout, human, badline, missing); `pcbr detail` writes STAT seconds_work = 0.9 x its
    --time-limit and OPEN records (`open_nets`, time-labelled); `pcbr opt` the same at 0.9 x with one OPEN."""

    def __init__(self, sample, planner="ok", open_nets=(1, 2)):
        self.sample, self.planner, self.open_nets, self.calls = sample, planner, open_nets, []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):   # codecopy.info's git queries: not a stage
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        if s == "strip":
            os.makedirs(cmd[4], exist_ok=True)
            _write(os.path.join(cmd[4], "input.kicad_pcb"), "(kicad_pcb)")
        elif s in ("one", "ref"):
            d = cmd[4]
            os.makedirs(d, exist_ok=True)
            shutil.copyfile(self.sample, os.path.join(d, "board.pcbr"))
            _fix(os.path.join(d, "board.pcbr"))
            if s == "one":
                _write(os.path.join(d, "bare.kicad_pcb"), "(kicad_pcb)")
                _write(os.path.join(d, "s0_stats.json"), json.dumps({"pads": 1}))
            else:
                _write(os.path.join(d, "human.routes"), "PCBR-ROUTES 1\n")
                _write(os.path.join(d, "human_stats.json"), json.dumps({"vias": 1}))
        elif s == "planner":
            if self.planner == "timeout":
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
            if self.planner == "rc":
                return subprocess.CompletedProcess(cmd, 1, stdout="", stderr="Traceback: planner failed\n")
            fake_planner(cmd[2], self.planner)
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            _write(cmd[3], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\nSTAT open_connections %d\n%s" % (
                0.9 * tl, max(1, 60 - int(tl // 10)), "".join("OPEN %d time\n" % n for n in self.open_nets)))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSTAT seconds_work %.3f\nOPEN 1 open\n" % (0.9 * tl))
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, 0, stdout="RESULT ok\n", stderr="")


SIGN = {"n": 0, "unc": 499}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters as at router 1b94070 (where=, no ref_cache / ref_from; checked in 6) and its own
    verdict names (X15.2: c2_drc_clean_pipeline, all4_pipeline, which repair_loop reads; the row's c2_drc_clean / all4
    are bench's)"""
    k = SIGN["n"]
    SIGN["n"] += 1
    SIGN.setdefault("where", []).append(where)
    unc = max(0, SIGN["unc"] - 5 * k)
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": unc, "c1_complete": unc == 0,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": unc == 0,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(routes_path or os.path.join(wd, "opt.routes"))}


def run(mod, name, sample, env=None, unc=499, adapt=False, planner="ok", open_nets=(1, 2), wd_reuse=None, cap=None):
    root = wd_reuse or os.path.join(TMP, name)
    wd = os.path.join(root, "boards", "b")
    fake = Fake(sample, planner, open_nets)
    saved_env = dict(os.environ)
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, dict(mod.S3_CAP_REF))
    for k in (SW, TH):
        os.environ.pop(k, None)
    os.environ.update(env or {})
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, adapt
    if cap is not None:   # ladder: the hard tier is real now (S3_CAP_REF["hard"] = 0), so both tiers are patched
        mod.S3_CAP_REF["medium"] = cap
        mod.S3_CAP_REF["hard"] = cap
    SIGN.update(n=0, unc=unc, where=[])
    err, row = None, None
    try:
        row = mod.run_board(ORIG, wd, board_id="b", pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err = repr(e)
    finally:
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = real[:4]
        mod.S3_CAP_REF.clear()
        mod.S3_CAP_REF.update(real[4])
        os.environ.clear()
        os.environ.update(saved_env)
    jd = os.path.join(root, "judge", "b")
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    return {"row": row, "err": err, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd), "ls_jd": ls(jd),
            "sign_where": list(SIGN["where"])}


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(R):
    """Router 1b94070: every S0 / S0j KiCad step has a fresh call_id (kicad_step.new_call_id, a uuid4: 32 hex digits) on
    its record (pipeline.json / row kicad_steps) and, as kicad_step's mark PCBR_KICAD_STEP_CHILD, in its program's env.
    A run's ids are named CID1, CID2, ... in order of first appearance (the calls' env, then stages.json, pipeline.json,
    row.json, the row), so two runs compare equal only when the same calls and records share an id; a value that is not
    32 hex digits keeps its own text."""
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, (list, tuple)):
            for v in x:
                walk(v)
    walk([kw.get("env") or {} for _, kw in R["calls"]])
    for k in ("stages", "pipe", "rowfile", "row"):
        walk(R.get(k))
    return [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]


def norm(x, tags):
    """wall timings dropped ("s", "t", "seconds", *_s), run dirs replaced by a tag; a stage signature keeps its suffix"""
    if isinstance(x, dict):
        return {k: (("|" + v.split("|", 1)[1]) if "|" in v else "") if (k == "sig" and isinstance(v, str)) else norm(v, tags)
                for k, v in x.items() if not (k in ("s", "t", "seconds") or k.endswith("_s"))}
    if isinstance(x, (list, tuple)):
        return [norm(v, tags) for v in x]
    if isinstance(x, str):
        for a, b in tags:
            x = x.replace(a, b)
    return x


def first_diff(a, b, path=""):
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b)):
            if k not in a or k not in b:
                return "%s/%s: only in %s" % (path, k, "b" if k not in a else "a")
            d = first_diff(a[k], b[k], "%s/%s" % (path, k))
            if d:
                return d
        return None
    if isinstance(a, list) and isinstance(b, list):
        for i, (x, y) in enumerate(zip(a, b)):
            d = first_diff(x, y, "%s[%d]" % (path, i))
            if d:
                return d
        return None if len(a) == len(b) else "%s: lengths %d / %d" % (path, len(a), len(b))
    return None if a == b else "%s: %r / %r" % (path, a, b)


def diffs(Ra, Rb, drop_env=(), drop_meta=(), drop_calls=(), drop_stages=(), drop_files=()):
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    out = []
    Ra, Rb = dict(Ra), dict(Rb)
    for R in (Ra, Rb):
        R["pipe"] = {k: v for k, v in (R["pipe"] or {}).items() if k not in drop_meta}
        if R["pipe"].get("stages"):
            R["pipe"]["stages"] = {k: v for k, v in R["pipe"]["stages"].items() if k not in drop_stages}
        if R["pipe"].get("log"):
            R["pipe"]["log"] = [e for e in R["pipe"]["log"] if not (isinstance(e, dict) and step(e.get("cmd") or ["", ""]) in drop_calls)]
        R["stages"] = {k: v for k, v in (R["stages"] or {}).items() if k not in drop_stages}
        for key in ("rowfile", "row"):
            if R[key]:
                R[key] = dict(R[key])
                for f in ("pipeline", "stage_s"):
                    if isinstance(R[key].get(f), dict):
                        R[key][f] = {k: v for k, v in R[key][f].items() if k not in drop_stages}
        R["calls"] = [(c, kw) for c, kw in R["calls"] if step(c) not in drop_calls]
        R["ls_wd"] = [f for f in (R["ls_wd"] or []) if f not in drop_files]
    tags += cid_tags(Ra) + cid_tags(Rb)   # router 1b94070's call_ids, named per run (uuid4s: no clash between runs)
    ca = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Ra["calls"]], tags)
    cb = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Rb["calls"]], tags)
    if ca != cb:
        out.append("calls %s" % first_diff(ca, cb))
    ea = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Ra["calls"]], tags)
    eb = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Rb["calls"]], tags)
    if ea != eb:
        out.append("env %s" % first_diff(ea, eb))
    for k in ("err", "stages", "pipe", "rowfile", "row", "ls_wd", "ls_jd"):
        a_, b_ = json.loads(json.dumps(norm(Ra[k], tags))), json.loads(json.dumps(norm(Rb[k], tags)))
        if json.dumps(a_, sort_keys=True) != json.dumps(b_, sort_keys=True):
            out.append("%s %s" % (k, first_diff(a_, b_)))
    for k in ("t_det_s", "t_repair_det_s"):
        if (Ra["rowfile"] or {}).get(k) != (Rb["rowfile"] or {}).get(k):
            out.append("row." + k)
    return out


def drop(*Rs):
    for R in Rs:
        testkeep.rmtree(R["root"], ignore_errors=True)


def pick(set_name, ids=None, every=None):
    rs = [r for r in samples if r["set"] == set_name]
    if ids is not None:
        rs = [r for r in rs if any(r["id"].startswith(i) for i in ids)]
    if every:
        rs = rs[::every]
    return rs


calls_of = lambda R, verb: [(c, kw) for c, kw in R["calls"] if step(c) == verb]  # noqa: E731


def vcap0_nets(path):
    out = []
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            if ln.startswith("NET "):
                t = ln.split()
                if len(t) >= 6 and t[4] == "0" and t[1] != "0":
                    out.append(int(t[1]))
    return out


old = None
if OLD:
    import importlib.util
    spec = importlib.util.spec_from_file_location("pipeline_old", OLD)
    old = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(old)
    old.HERE, old.INGEST, old.HARNESS = P.HERE, P.INGEST, P.HARNESS   # same signatures and code info as the new file

# 5. off identity
if old is not None and samples:
    sel = pick("HT35") + pick("HT35b", every=7) + pick("PWM36", every=3) + pick("PW679", every=40)
    if QUICK:
        sel = pick("HT35", ids=("H24", "H37", "H40")) + pick("PWM36")[:2] + pick("PW679")[:2]
    print("     5. run_board %s vs this file on %d boards (%s)" % (BASE, len(sel), {s: sum(r["set"] == s for r in sel) for s in SETS}), flush=True)
    bad5, bad5b, bad5c, n5, imp = [], [], [], 0, []
    for i, r in enumerate(sel):
        sys.modules.pop("s1_chain", None)
        Ro = run(old, "o%03d" % i, r["path"])
        Rn = run(P, "n%03d" % i, r["path"])
        d = diffs(Ro, Rn)
        if d or Ro["err"]:
            bad5.append((r["set"], r["id"], d, Ro["err"]))
        if i % 3 == 0:
            # ladder: PCBR_TIER_HARD=1 is HARDTIER's real switch now, so the reference is this file with it alone
            Rh = run(P, "vh%03d" % i, r["path"], env={TH: "1"})
            for v in ("0", "true"):
                Rv = run(P, "v%03d" % i, r["path"], env={SW: v, TH: "1"})
                d = diffs(Rh, Rv, drop_env=(SW,))
                if d:
                    bad5b.append((r["set"], r["id"], v, d))
                drop(Rv)
            drop(Rh)
        if "s1_chain" in sys.modules:
            imp.append(r["id"])
        # switch on, trigger false (PCBR_TIER_HARD unset): as the base but env and meta["s1p"]
        R1 = run(P, "w%03d" % i, r["path"], env={SW: "1"})
        d = diffs(Ro, R1, drop_env=(SW,), drop_meta=("s1p",))
        if (R1["pipe"] or {}).get("s1p", {}).get("run") is not False:
            d.append("meta s1p %s" % (R1["pipe"] or {}).get("s1p"))
        if d:
            bad5c.append((r["set"], r["id"], d))
        drop(R1)
        n5 += 1
        drop(Ro, Rn)
        if (i + 1) % 20 == 0:
            print("     ... %d boards, %.0f s" % (i + 1, time.time() - T0), flush=True)
    check("5. off (unset): run_board of %s = this file on %d boards: argv, timeouts, env of every call (every pcbr "
          "detail included), stages.json, pipeline.json, row.json, files, t_det" % (BASE, n5), not bad5)
    if bad5:
        print("     ", bad5[:4])
    check("5. off ('0', 'true', with PCBR_TIER_HARD=1): as this file with PCBR_TIER_HARD=1 alone, env aside (ladder)", not bad5b)
    if bad5b:
        print("     ", bad5b[:4])
    check("5. on, trigger false (no hard tier): as %s, env and meta['s1p'] = {run: false} aside" % BASE, not bad5c)
    if bad5c:
        print("     ", bad5c[:4])
    check("5. off: run_board never imports s1_chain", not imp)
    # scenarios off: the repair loop and adaptive S3, and the vcap rerun (H37's vcap-0 nets)
    scen = pick("HT35", ids=("H24", "H37")) + pick("PW679")[:2]
    bad5d = []
    for i, r in enumerate(scen):
        v0 = vcap0_nets(r["path"])[:2] or [1, 2]
        for nm, kw in (("rep", {"unc": 12}), ("adapt", {"adapt": True}), ("vcap", {"open_nets": v0})):
            Ro = run(old, "so%d%s" % (i, nm), r["path"], **kw)
            Rn = run(P, "sn%d%s" % (i, nm), r["path"], **kw)
            d = diffs(Ro, Rn)
            if d or Ro["err"]:
                bad5d.append((r["set"], r["id"], nm, d, Ro["err"]))
            drop(Ro, Rn)
    check("5. off, repair loop / adaptive S3 / vcap rerun on %d boards: %s = this file" % (len(scen), BASE), not bad5d)
    if bad5d:
        print("     ", bad5d[:4])
    try:
        import s1_chain as S1  # noqa: E402,F811
    except ImportError:
        S1 = None

# 6. on
ON = {SW: "1", TH: "1"}
if have and samples:
    ht = pick("HT35") if not QUICK else pick("HT35", ids=("H24", "H37", "H40"))
    bad6, ok6, orph = [], 0, {}
    for i, r in enumerate(ht):
        R = run(P, "h%03d" % i, r["path"], env=ON)
        why = []
        wd = R["wd"]
        pl, d3, o5 = calls_of(R, "planner"), calls_of(R, "pcbr detail"), calls_of(R, "pcbr opt")
        order = [step(c) for c, _ in R["calls"]]
        if len(pl) != 1 or order.index("planner") > order.index("pcbr detail"):
            why.append("planner calls %d / order %s" % (len(pl), order))
        else:
            c, kw = pl[0]
            if kw.get("timeout") != S1.S1P_LIMIT_S or "--judge-dir" in c or {"PCBR_HUMAN_REF", "PCBR_ESC_A17"} & {k.upper() for k in kw["env"]}:
                why.append("planner call %s" % c)
        pre_a, pre_e = S1.s3_args(wd)
        for c, kw in d3:
            if c[-2:] != pre_a or kw["env"].get("PCBR_ONLY") != pre_e["PCBR_ONLY"]:
                why.append("detail call without --pre / PCBR_ONLY: %s" % c)
        for c, kw in o5:
            if "--pre" in c or "PCBR_ONLY" in kw["env"]:
                why.append("opt call with --pre / PCBR_ONLY")
        s1 = (R["stages"] or {}).get("S1p") or {}
        if not s1.get("ok") or s1.get("fallback") is not None or not str(s1.get("sig", "")).endswith("|s1p|L0"):
            why.append("stage S1p %s" % s1)
        if "|s1p=" not in str((R["stages"] or {}).get("S3", {}).get("sig")):
            why.append("sig3 %s" % (R["stages"] or {}).get("S3", {}).get("sig"))
        rf = R["rowfile"] or {}
        if "S1p" not in (rf.get("pipeline") or {}) or "S1p" not in (rf.get("stage_s") or {}):
            why.append("row has no S1p")
        tb = sum((R["stages"][k].get("s") or 0.0) for k in ("S0", "S1p", "S3", "S5"))
        if abs((rf.get("time_s") or 0) - round(tb + 1.0, 2)) > 0.02:
            why.append("time_s %s != stages %s + 1" % (rf.get("time_s"), tb))
        try:
            b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
            m = S1.read_only_file(os.path.join(wd, "s3.only.txt"), b)
            zone = {n for n in range(1, len(b["nets"])) if b["nets"][n]["kind"] == "Z"}
            by = {}
            for j, p in enumerate(b["pads"]):
                if p["net"] > 0:
                    by.setdefault(p["net"], []).append(j)
            sig_full = {n: ps for n, ps in by.items() if n not in zone and len(ps) >= 2}
            if any(m.get(n) != ps for n, ps in sig_full.items()) or any(n not in zone and n not in sig_full for n in m):
                why.append("s3.only.txt: the signal nets are not listed with all their pads")
            # the director's invariant, checked here against the fake planner's own truth (FAKE_TRUTH, never seen by
            # s1_chain; pads inside its array boxes read 'maze' but are not joined, code check 甲-1): every non-NPTH pad
            # of a zone net with two or more such pads is listed for S3 or truly joined
            truth = FAKE_TRUTH[os.path.normcase(os.path.abspath(wd))]
            listed = {j for ps in m.values() for j in ps}
            zp = {}
            for j, p in enumerate(b["pads"]):
                if p["net"] in zone and p["attr"] != "npth":
                    zp.setdefault(p["net"], []).append(j)
            unc = [j for n, ps in zp.items() if len(ps) >= 2 for j in ps if j not in listed and j not in truth]
            if unc or s1.get("only", {}).get("orphans") != 0:
                why.append("zone pads routed by nobody: %d (stage says %s)" % (len(unc), s1.get("only", {}).get("orphans")))
            orph[r["id"][:3]] = {k: s1["only"][k] for k in ("orphans", "only_nets", "only_pads", "planner_array_lines",
                                                              "zone_pads_rule4", "zone_pads_in_planner_boxes", "whole_nets")}
        except Exception as e:  # noqa: BLE001
            why.append("s3.only.txt %r" % e)
        if R["err"] or rf.get("error"):
            why.append("error %s %s" % (R["err"], rf.get("error")))
        if why:
            bad6.append((r["id"], why))
        else:
            ok6 += 1
        drop(R)
    check("6. on, %d HT boards: one planner call before S3 (600 s limit, no --judge-dir, no PCBR_HUMAN_REF / PCBR_ESC_A17); "
          "every pcbr detail gets --pre planes.routes and PCBR_ONLY; pcbr opt neither; S1p in stages.json (sig |s1p|L0) "
          "and the row; sig3 |s1p=...; time_s includes S1p; s3.only.txt lists every signal net with all its pads; "
          "no zone pad routed by nobody, against the fake planner's own truth (pads in its array boxes read 'maze' but are "
          "not joined, code check 甲-1)" % len(ht),
          not bad6)
    if bad6:
        print("     ", bad6[:3])
    for k, v in sorted(orph.items()):
        print("     6. %s %s" % (k, json.dumps(v)))
    h37 = pick("HT35", ids=("H37",))
    h24 = pick("HT35", ids=("H24",))
    if h37:
        s = h37[0]["path"]
        R = run(P, "hv", s, env=ON, open_nets=vcap0_nets(s)[:2])
        d3 = calls_of(R, "pcbr detail")
        check("6. on, vcap rerun (H37, two vcap-0 nets open): both pcbr detail runs (board.pcbr, board_v.pcbr) get --pre "
              "and PCBR_ONLY", len(d3) == 2 and os.path.basename(d3[1][0][2]) == "board_v.pcbr"
              and all(c[-2] == "--pre" and "PCBR_ONLY" in kw["env"] for c, kw in d3))
        drop(R)
    if h24:
        s = h24[0]["path"]
        # ladder (audit check 3, C3-4): ADAPT's guarded block is back to its 83cada5 text and gets nothing of S1p. On the
        # hard tier, where S1p triggers, it never runs (S3_CAP_REF["hard"] = 0); with the cap patched for the test, its
        # adaptive runs are ADAPT's own: no --pre, no PCBR_ONLY (the strict run still has both)
        R = run(P, "ha", s, env=ON, adapt=True)
        d3 = calls_of(R, "pcbr detail")
        check("6. on, PCBR_S3_ADAPT (ladder, C3-4): the hard tier's cap is 0, so no adaptive run; the S3 run gets --pre "
              "and PCBR_ONLY", len(d3) == 1 and d3[0][0][-2] == "--pre" and "PCBR_ONLY" in d3[0][1]["env"]
              and not any("detail_x" in os.path.basename(c[3]) for c, _ in d3))
        drop(R)
        # LADDER 乙-E1 (director 11-18 19:1x): the ADAPT pin, in a test and not in router code. ADAPT's adaptive runs get
        # nothing of S1p, so it must never run where S1p triggers: S3_CAP_REF is 0 on every such tier (read without
        # patching), and S1p's guarded block names neither ADAPT's switch nor its table (test_ladder 9 pins S1e too)
        pin_msg = "ADAPT could run on a tier where S1p/S1e trigger; do not cut the look tag"
        bh = pcbr_io.read_board(s)
        go_t = [t for t in sorted(set(P.S3_CAP_REF) | {"small", "medium", "hard"})
                if S1.triggers(s, len(bh["pads"]), len(bh["layers"]), t)[0]]
        lines = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read().splitlines()
        i_g = next(k for k, x in enumerate(lines) if x.strip() == 'if not bad and os.environ.get("PCBR_S1P", "").strip() == "1":')
        ind = len(lines[i_g]) - len(lines[i_g].lstrip())
        j_g = i_g + 1
        while j_g < len(lines) and (not lines[j_g].strip() or len(lines[j_g]) - len(lines[j_g].lstrip()) > ind):
            j_g += 1
        named = [x.strip() for x in lines[i_g:j_g] if "S3_ADAPT" in x or "S3_CAP_REF" in x]
        pin_ok = bool(go_t) and all(P.S3_CAP_REF.get(t, 0) == 0 for t in go_t) and j_g - i_g > 5 and not named
        if not pin_ok:
            print("     " + pin_msg, go_t, {t: P.S3_CAP_REF.get(t, 0) for t in go_t}, named)
        check("6. ADAPT pin (乙-E1): S3_CAP_REF.get(tier, 0) is 0 on every tier where s1_chain.triggers returns go on H24 (%s), "
              "read without patching; S1p's guarded block (%d lines) names neither S3_ADAPT nor S3_CAP_REF" % (go_t, j_g - i_g),
              pin_ok)
        # fallbacks: the board goes on as the switch-off arm (ladder: that arm keeps HARDTIER on, PCBR_TIER_HARD=1)
        Roff = run(P, "hoff", s, env={TH: "1"})
        ksf = (Roff["rowfile"] or {}).get("kicad_steps") or []
        check("6. fakes (router 1b94070): fake_signoff takes signoff.signoff's parameters (where=, no ref_cache / ref_from); "
              "every S0 / S0j KiCad step (strip, pass1 / S0, ref / S0j) ran once, ok, its report written by that attempt; no "
              "retry in the log; each step its own 32-hex call_id; the sign-off's where S6",
              inspect.signature(fake_signoff) == inspect.signature(SG.signoff)
              and [(x["step"], x["where"], len(x["tries"]), x["ok"], all(t["report"] for t in x["tries"])) for x in ksf]
              == [("strip", "S0", 1, True, True), ("pass1", "S0", 1, True, True), ("ref", "S0j", 1, True, True)]
              and not any("retry" in e for e in (Roff["pipe"] or {}).get("log") or [] if isinstance(e, dict))
              and all(_HEX32.fullmatch(str(x.get("call_id"))) for x in ksf) and len({x.get("call_id") for x in ksf}) == len(ksf)
              and Roff["sign_where"] == ["S6"])
        badf = []
        for mode, want in (("rc", "planner rc=1"), ("timeout", "timeout"), ("human", "leak"), ("badline", "s3.only.txt not written"),
                           ("missing", "planner outputs missing")):
            R = run(P, "hf_" + mode, s, env=ON, planner=mode)
            s1 = (R["stages"] or {}).get("S1p") or {}
            d = diffs(Roff, R, drop_env=(SW, TH), drop_meta=("s1p",), drop_calls=("planner",), drop_stages=("S1p",),
                      drop_files=("planes.routes", "planes.only.txt", "planes.json", "s3.only.txt"))
            if s1.get("ok") is not False or not str(s1.get("fallback") or "").startswith(want):
                d.append("stage %s" % s1)
            if "S1p" not in ((R["rowfile"] or {}).get("pipeline") or {}):
                d.append("row has no S1p")
            if os.path.exists(os.path.join(R["wd"], "s3.only.txt")):
                d.append("s3.only.txt left")
            if d:
                badf.append((mode, d))
            drop(R)
        check("6. fallbacks (planner rc 1, timeout, human not None, bad ONLY line, no planes.json): the stage records "
              "ok false and why; every other call, argv, env, stage and file as with the switch off", not badf)
        if badf:
            print("     ", badf[:3])
        # the leak guard refuses the planner call: fallback, not a crash
        real_guard = P._guard

        def guard_no(cmd, env, wd):
            if len(cmd) > 1 and os.path.basename(str(cmd[1])) == "plan_planes.py":
                raise RuntimeError("LeakError: test")
            return real_guard(cmd, env, wd)
        P._guard = guard_no
        try:
            R = run(P, "hg", s, env=ON)
        finally:
            P._guard = real_guard
        s1 = (R["stages"] or {}).get("S1p") or {}
        check("6. the leak guard refuses the planner call: stage fallback 'planner not run', no planner process, S3 as off",
              str(s1.get("fallback") or "").startswith("planner not run") and not calls_of(R, "planner")
              and all("--pre" not in c for c, _ in calls_of(R, "pcbr detail")))
        drop(R, Roff)
        # resume and switch flips in one work dir
        R1 = run(P, "hr", s, env=ON)
        R2 = run(P, "hr", s, env=ON, wd_reuse=R1["root"])
        tg = [(R1["root"], "ROOT")]
        check("6. resume (on, same work dir): no subprocess call at all, S1p and S3 fresh, the same stages and row",
              not R2["calls"] and R2["stages"] == R1["stages"]
              and json.dumps(norm(R2["rowfile"], tg), sort_keys=True) == json.dumps(norm(R1["rowfile"], tg), sort_keys=True))
        R3 = run(P, "hr", s, wd_reuse=R1["root"])
        d3 = calls_of(R3, "pcbr detail")
        check("6. switch flipped off in that work dir: S3 runs again (sig3 differs), without --pre / PCBR_ONLY; no planner",
              len(d3) >= 1 and all("--pre" not in c and "PCBR_ONLY" not in kw["env"] for c, kw in d3) and not calls_of(R3, "planner"))
        R4 = run(P, "hr", s, env=ON, wd_reuse=R1["root"])
        check("6. and on again: S1p fresh (no planner call), S3 runs again with --pre / PCBR_ONLY",
              not calls_of(R4, "planner") and calls_of(R4, "pcbr detail") and all(c[-2] == "--pre" for c, _ in calls_of(R4, "pcbr detail")))
        drop(R1)

# ---------------------------------------------------------------- 7. source
if old is not None:
    # ladder (--src-base <pipeline.py of hardtier 5770828 on the base 1b94070>): the source rule is checked against
    # HARDTIER's file, so the diff is PLANEFIRST's and ESCFIRST's (the S1e block sits inside the S1p..S3 span; ESCFIRST's
    # tokens are allowed on the S3 calls, and its two `bad` lines replace `if not ok:`)
    LADDER = bool(SRC_BASE) and os.path.abspath(SRC_BASE) != os.path.abspath(OLD)
    a = open(SRC_BASE or OLD, encoding="utf-8").read().splitlines()
    bn = open(os.path.join(PY, "pipeline.py"), encoding="utf-8").read().splitlines()
    removed, added, hunks = [], [], []
    for ln in difflib.unified_diff(a, bn, lineterm="", n=0):
        if ln.startswith("---") or ln.startswith("+++"):
            continue
        if ln.startswith("@@"):
            hunks.append([])
            continue
        (removed if ln.startswith("-") else added).append(ln[1:])
        if ln.startswith("+"):
            hunks[-1].append(ln[1:])
    tok = ("s1p", "S1p", "s1_chain", "PLANEFIRST", "PCBR_S1P")
    if LADDER:
        tok += ("s1e", "S1e", "s1_escape", "ESCFIRST", "PCBR_S1E", "s3_argv", "s3_env", "_s3_board", "_s3_source",
                '"detail", b3,', '"detail", bv3,')
    rem_ok = all(("pcbr, \"detail\"" in x or "_run_router(" in x or "sig3 =" in x or "\"--time-limit\", str(lim[\"S3\"] * 0.75)]" in x
                  or "_s3_kill(tlx), _env_rust(), log, wd)" in x
                  or (LADDER and x.strip() in ("if not ok:", "+ _arm_sig() + MODE_SIG)"))) for x in removed)
    # added lines: each carries a PLANEFIRST token, or sits inside the guarded block (between its header comment and S3's)
    i0 = next((k for k, x in enumerate(bn) if "# ---- S1p PLANEFIRST" in x), None)
    i1 = next((k for k, x in enumerate(bn) if "# ---- S3 detail" in x), None)
    block = set(bn[i0:i1]) if i0 is not None and i1 is not None else set()
    add_ok = all(any(t in x for t in tok) or x in block or (LADDER and x.strip() == "elif not ok:") for x in added
                 if not (LADDER and x.strip().startswith("#") and any(any(t in y for t in tok) for h in hunks if x in h for y in h)))
    check("7. pipeline.py vs %s: %d lines removed (only the detail calls, their _run_router lines and sig3%s), %d added "
          "(the guarded S1p%s block between S0h and S3, and s1p%s additions on those lines)"
          % ("hardtier 5770828 on %s (ladder)" % BASE if LADDER else BASE, len(removed), ", `if not ok:`" if LADDER else "",
             len(added), " / S1e" if LADDER else "", " / s1e" if LADDER else ""),
          rem_ok and add_ok and i0 is not None and len(removed) <= (10 if LADDER else 8))
    check("7. STAGES unchanged", P.STAGES == old.STAGES)
    s1src = open(os.path.join(PY, "s1_chain.py"), encoding="utf-8").read() if os.path.exists(os.path.join(PY, "s1_chain.py")) else ""
    check("7. s1_chain.py imports nothing from groups_first.py (ruling R4)",
          s1src and not re.search(r"^\s*(import|from)\s+groups_first", s1src, re.M) and "groups_first." not in s1src.replace("groups_first.py", ""))

# ---------------------------------------------------------------- summary
print("\n%s: %d failed; %.0f s" % ("ALL OK" if not FAIL else "FAILED", len(FAIL), time.time() - T0))
for n in NOTES:
    print("note: " + n)
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump({"failed": FAIL, "notes": NOTES, "seconds": round(time.time() - T0, 1)}, f, indent=1)
testkeep.rmtree(TMP, ignore_errors=True)
sys.exit(1 if FAIL else 0)
