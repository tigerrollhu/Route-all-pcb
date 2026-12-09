"""PAIRFIRST fixtures (PCBR_S1D=1, off by default; py\\s1_pairs.py; design\\NEXT_RUNGS_PAIRS_TUNE_FABLE.md §3 and the director's
rulings 11-18 14:3x / 14:4x; build log design\\PAIRFIRST_BUILD_LOG.md). Pure Python: no KiCad, no pcbr, no planner, no box.
subprocess.run, signoff.signoff and s1_escape.run_child are replaced by fakes that write one shared, ordered call log; no
real tool runs on any board (the director's hard rule until PAIRFIRST's IDEA_LOG entry is committed).

  venv python -I wrap.py <harness> test_pairfirst.py --tmp <dir> --old <dir: pipeline.py + s1_escape.py of the base>
        [--base <git tree or commit of the base, default 783b8df>] [--ht <ht35 S0 boards root>] [--quick] [--out <json>]

The base is ladder a1454a9 + tunelast 9ba301f: `git merge-tree --write-tree a1454a9 9ba301f` = tree 783b8df (clean),
the branch's head before PAIRFIRST's own lines (the branch merged afef47c + 3aa921b first, 4b4fc0f, then 837da53, then
519d40f, then a1454a9 + 9ba301f in one merge, ef6e33b). Earlier bases: 8e58820 (837da53 + 3aa921b), 63bc2fc (519d40f +
3aa921b).

Look tag 2 (looktag2_1120 = look tag c901d20 + this branch at 68fe02d): the base is look tag c901d20 + tunelast 9ba301f,
--old <783b8df's pipeline.py moved onto c901d20 + c901d20's s1_escape.py>, --base ca08c30 (that tree). The fakes follow
router 1b94070 as test_ladder's at c901d20: fake_signoff takes signoff.signoff's parameters (where=) and returns
c2_drc_clean_pipeline / all4_pipeline; the fakes' fixed mtime is 4.1e9 (S0's reports read as written by the attempt: no
rerun, no 10 s wait); call_ids are named CID1, CID2, ... before two runs are compared.

1. Trigger (no key, not hard, no spec file, no pair, refused key, run) and S0's spec file (spec_dru).
2. The keep rule on a synthetic board (fake pcbr pair / check): clean + open 0 + check -> kept; dirty, open, a check item,
   time, `nothing`; the check rounds; the router's failures (rc 3, killed); nothing kept. D-d (director 18:2x): the
   baseline check of the plane copper alone before pcbr pair; pair-plane and pair-pad items not kept; baseline-only
   items ignored; a new item naming a pair's pad only; a new item naming no pair; the baseline check failing.
3. Re-flag (F) and the pre file (plane copper first, kept pairs after; nothing of a dropped pair).
4. The ONLY edits: S1p's list and the full list; kept nets out; an unreached pad -> its line with one anchor; no anchor
   -> not kept; the file as pcbr reads it. s3_only (director 11-18 19:4x (o1)): S1d's edit after S1e's, on the list S3
   gets; the same list as S1d's edit before S1e's (commutation), edit_overlap.
5. The hand-over: the planner's copy (kept balls with net 0, keep-outs TV with new ids, nothing else changed; what the
   planner's reader sees); RF mode ("free"): array-end pairs not kept, no copy.
6. Env: PCBR_HUMAN_REF and the key removed, PCBR_PAIR_ESC=ball set, PCBR_PAIR_CLOSE / PCBR_PAIR_ESC_XSITE passed through.
7. Path guard (RA (c)): key, board, work dir, pre file under a constraints / judge folder or in the K9 pack -> refused,
   nothing opened under it, no process.
8. run_board with fakes: --dru on S0 only under the switch; all on (S0h -> S1p -> S1d -> S1e -> S3 -> S5 -> S5t) with the
   hand-over checked at each stage; records, seconds, signatures; resume, context flip, switch flip; no key; a refused
   key ends the board. (o1): S1e gets arm A's list and planes.json; S1p absent with a plane ball served (no invariant
   fallback); a zone net restored by S1e (a1454a9's per-net restore) with S1d's edit on top; S1e editing a kept net
   (edit_overlap).
9. Off identity against the base on the stored S0 outputs (as test_tunelast 1 / test_hardtier 5), PCBR_S1D unset / '0' /
   'true' / '' / '2'; s1_pairs never imported; arm A's context (ladder switches, key, pair context switches) with
   PCBR_S1D unset = the base.
10. Source: pipeline.py = the base's plus exactly S1d's lines; s1_escape.py = the base's plus exactly the planner_board
    input; s1_pairs imports nothing from pair_m5 / groups_first / tune_m6; no rs\\, judge or ingest file changed. The
    ADAPT pin (o2): S3_CAP_REF is 0, unpatched, on every tier where s1_pairs.triggers can go, and S1d's blocks name
    neither S3_ADAPT nor S3_CAP_REF."""
import ast
import builtins
import glob
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import testkeep  # PCBR_TEST_KEEP=1: set aside, never delete (py/testkeep.py)
import tempfile
import time
import traceback
from collections import Counter

ARGS = sys.argv[1:]


def _opt(name):
    return ARGS[ARGS.index(name) + 1] if name in ARGS else None


TMPBASE, OLD, HTROOT, OUT = _opt("--tmp"), _opt("--old"), _opt("--ht"), _opt("--out")
QUICK = "--quick" in ARGS
PY = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, PY)
GIT = r"D:\Codex-Managed\03_Runtimes\PortableGit\cmd\git.exe"
BASE = _opt("--base") or "783b8df"
DATA = r"C:\Users\notin\pcb-route-data\runs"
FAIL, NOTES = [], []
T0 = time.time()
summary = {}


def check(name, cond, info=None):
    print(("ok   " if cond else "FAIL ") + name, flush=True)
    if not cond:
        FAIL.append(name)
        if info is not None:
            print("     " + str(info)[:1200])
    return cond


if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_pairfirst", TMPBASE)
TMP = tempfile.mkdtemp(prefix="pf_", dir=TMPBASE)
os.environ["PCBR_KICAD_LOCK"] = os.path.join(TMP, "kicad.lock")   # never the PC's shared lock
for k in [k for k in os.environ if k.startswith("PCBR_") and k not in ("PCBR_DATA", "PCBR_KICAD_LOCK")]:
    os.environ.pop(k)
for k in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
    os.environ[k] = "1"
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import signoff as SG  # noqa: E402
import kicad_step  # noqa: E402

kicad_step.USER_CFG_WIN = False   # as in the router's own tests (test_pass1_retry, test_signoff_kicad): the check of the user's own KiCad config (JUDGE_MERGED 3.4) is off in the tests; never the user's own
if not os.path.isdir(P.HARNESS):
    sys.path.append(os.path.join(P.plat.WIN_ROOT, "harness"))
import s1_chain as S1  # noqa: E402
import s1_escape as S  # noqa: E402
import s1_pairs as D  # noqa: E402
import s5_tune as T5  # noqa: E402
import test_s1_escape as TE  # noqa: E402  (FakeRunner, synth_handover)

TH, SP, SD, SE, ST, KEY = "PCBR_TIER_HARD", "PCBR_S1P", "PCBR_S1D", "PCBR_S1E", "PCBR_S5T", "PCBR_C4SPEC_DIR"
CTX = {"PCBR_PAIR_CLOSE": "post", "PCBR_PAIR_ESC_XSITE": "1"}
MM = 1_000_000
BID = "H99_synthpf"
SLUG = "99_synthpf"
LOG = []


def load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


FIXED_MT = 4.1e9   # 2099: the fakes' outputs' mtime, as test_pass1_retry / test_signoff_kicad (router 1b94070)


def _fix(path):
    # one fixed mtime: stage signatures (_sig: size, whole-second mtime) repeat across runs; after every attempt's start,
    # so 1b94070's S0 / S0j step records read a report as written by its attempt (look tag 2, as test_ladder at c901d20;
    # before, 1.7e9: every S0 step read "no_report" and ran 3 times with RETRY_WAIT_S = 10 s waits)
    os.utime(path, (FIXED_MT, FIXED_MT))


def _write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write(text)
    _fix(path)


def fnv(path):
    return pcbr_io.fnv1a64_file(path).lower()


def items(path):
    r = pcbr_io.read_routes(path)
    return Counter([S._tkey(dict(t, flags=t["flags"])) for t in r["tracks"]] + [S._vkey(v) for v in r["vias"]])


def source_of(path):
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            if ln.startswith("SOURCE "):
                return ln.split()[1].lower()
    return None


# ------------------------------------------------------------------------------------------------ the synthetic board
BALL_NETS = TE.BALL_NETS   # U1 4x4: [1, 2, 3, 4, 5, 9, 9, 6, 7, 9, 9, 8, 9, 9, 0, 0]


def ball(pid):
    return (int(8.5 * MM) + (pid % 4) * MM, int(8.5 * MM) + (pid // 4) * MM)


def j1(n):
    return (30 * MM, 5 * MM + n * MM)


def synth_board(path):
    """test_s1_escape's 4-layer board (4x4 1 mm BGA U1 in `array:U1`, J1, R1, zone net GND) plus: a free pair USB_P/N
    (J3 -> J2), R2.1 as a third pad of S1, nets T_P / T_N without pads, one board keep-out far away (id 0)."""
    L = ["# synthetic PAIRFIRST fixture", "PCBR 1", "BOARD synthpf", "SOURCE hand-written",
         "RULE min_clearance 100000", "RULE mask_to_copper 0", "RULE via_mask_margin -1", "RULE eps 0",
         "LAYER 0 0 F.Cu signal S", "LAYER 1 1 In1.Cu signal S", "LAYER 2 2 In2.Cu power P", "LAYER 3 31 B.Cu signal S",
         "SPAN 0 0 3 through", "CLASS 0 Default", "PROFILE 0 0 100000 100000",
         "TRACKRULE 0 * 0 100000 100000 100000 150000 200000 0 -1",
         "VIARULE 0 0 0 400000 200000 100000 150000 150000 200000",
         "REGION 0 I * board", "REGION 1 E * array:U1",
         "RPOLY 1 1 4 %d %d %d %d %d %d %d %d" % (8 * MM, 8 * MM, 12 * MM, 8 * MM, 12 * MM, 12 * MM, 8 * MM, 12 * MM),
         "NET 0 % 0 0 X"]
    L += ["NET %d S%d 0 -1 S" % (n, n) for n in range(1, 9)]
    L += ["NET 9 GND 0 -1 Z", "NET 10 USB_P 0 -1 S", "NET 11 USB_N 0 -1 S", "NET 12 T_P 0 -1 S", "NET 13 T_N 0 -1 S"]
    L += ["FP 0 U1 %d %d 0 F 0" % (10 * MM, 10 * MM), "FP 1 J1 %d %d 0 F 0" % (30 * MM, 10 * MM),
          "FP 2 R1 %d %d 0 F 0" % (20 * MM, 20 * MM), "FP 3 J2 %d %d 0 F 0" % (35 * MM, 25 * MM),
          "FP 4 J3 %d %d 0 F 0" % (5 * MM, 25 * MM), "FP 5 R2 %d %d 0 F 0" % (20 * MM, 5 * MM)]
    pads = []
    for i, net in enumerate(BALL_NETS):                                  # 0..15
        pads.append((0, "%s%d" % ("ABCD"[i // 4], i % 4 + 1), net) + ball(i) + (250000,))
    for n in range(1, 9):                                                # 16..23
        pads.append((1, str(n), n) + j1(n) + (300000,))
    pads += [(1, "9", 9, 30 * MM, 15 * MM, 300000), (2, "1", 9, 20 * MM, 20 * MM, 300000),          # 24, 25
             (3, "1", 10, 35 * MM, 25 * MM, 300000), (3, "2", 11, 35 * MM, 26 * MM, 300000),          # 26, 27
             (4, "1", 10, 5 * MM, 25 * MM, 300000), (4, "2", 11, 5 * MM, 26 * MM, 300000),            # 28, 29
             (5, "1", 1, 20 * MM, 5 * MM, 300000)]                                                    # 30
    for pid, (fid, num, net, x, y, r) in enumerate(pads):
        L.append("PAD %d %d %s %d %d %d smd 0" % (pid, fid, num, net, x, y))
        L.append("CU P %d 0 %d 100000 150000 C %d %d %d" % (pid, net, x, y, r))
        L.append("MASK %d 0 C %d %d %d" % (pid, x, y, r + 50000))
    L += ["OUTLINE 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM),
          "EDGE 0 K 0 0 %d 0 50000" % (40 * MM),
          "KEEPOUT 0 V 0 1 4 %d %d %d %d %d %d %d %d" % (38 * MM, 1 * MM, 39 * MM, 1 * MM, 39 * MM, 2 * MM, 38 * MM, 2 * MM),
          "ZONE 0 9 2 0 200000 100000 solid 0 0 0",
          "ZPOLY 0 1 4 0 0 %d 0 %d %d 0 %d" % (40 * MM, 40 * MM, 30 * MM, 30 * MM), "END"]
    _write(path, "\n".join(L) + "\n")
    return path


def T(net, a, b, layer=0):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": "", "a": a, "b": b}


def V(net, p):
    return {"net": net, "sid": 0, "x": p[0], "y": p[1], "dia": 400000, "drill": 200000, "flags": ""}


R2 = (20 * MM, 5 * MM)
B = {n: BALL_NETS.index(n) for n in range(1, 9)}
PAIR_A = {"p": 1, "n": 2, "pn": "S1", "nn": "S2", "status": "clean", "open": 0, "routed": 1,
          "tracks": [T(1, ball(B[1]), R2), T(1, R2, j1(1)), T(2, ball(B[2]), j1(2))], "vias": [V(2, ball(B[2]))]}
PAIR_B = {"p": 3, "n": 4, "pn": "S3", "nn": "S4", "status": "dirty:unc1:skew0:gap0", "open": 0, "routed": 1,
          "tracks": [T(3, ball(B[3]), j1(3)), T(4, ball(B[4]), j1(4))], "vias": []}
PAIR_C = {"p": 5, "n": 6, "pn": "S5", "nn": "S6", "status": "clean", "open": 1, "routed": 1,
          "tracks": [T(5, ball(B[5]), j1(5))], "vias": []}
PAIR_D = {"p": 7, "n": 8, "pn": "S7", "nn": "S8", "status": "clean", "open": 0, "routed": 1,
          "tracks": [T(7, ball(B[7]), j1(7)), T(8, ball(B[8]), j1(8))], "vias": []}
PAIR_E = {"p": 10, "n": 11, "pn": "USB_P", "nn": "USB_N", "status": "clean", "open": 0, "routed": 1,
          "tracks": [T(10, (5 * MM, 25 * MM), (35 * MM, 25 * MM)), T(11, (5 * MM, 26 * MM), (35 * MM, 26 * MM))], "vias": []}
PAIR_F = {"p": 12, "n": 13, "pn": "T_P", "nn": "T_N", "status": "time", "open": 0, "routed": 0, "tracks": [], "vias": []}
SCN = {"pairs": [PAIR_A, PAIR_B, PAIR_C, PAIR_D, PAIR_E, PAIR_F], "check_bad": {7}, "check_other": True}
PLANES = [T(9, (30 * MM, 15 * MM), (31 * MM, 15 * MM)), T(9, (20 * MM, 20 * MM), (21 * MM, 20 * MM))]
for t in PLANES:
    t["flags"] = "F"
ONLY_S1P = ["# PLANEFIRST s3.only.txt (test)", "# (1) non-zone nets with two or more pads: all pads",
            "ONLY 1 0 16 30", "ONLY 2 1 17", "ONLY 3 2 18", "ONLY 4 3 19", "ONLY 5 4 20", "ONLY 6 7 21", "ONLY 7 8 22",
            "ONLY 8 11 23", "ONLY 10 26 28", "ONLY 11 27 29", "# (3) zone nets", "ONLY 9 5 6 9 10 12 13 24"]


def write_pre(path, b_file):
    pcbr_io.write_routes(path, {"stage": "planes", "tracks": PLANES, "vias": [], "open": [], "stats": {}}, fnv(b_file))
    _fix(path)


# ------------------------------------------------------------------------------------------------ fake pcbr pair / check
def fake_pair(cmd, scn):
    board, raw = cmd[2], cmd[4]
    rep = cmd[cmd.index("--report") + 1]
    if scn.get("pair_rc") is not None:
        return scn["pair_rc"], "", "pair: bad input", 0.1
    if scn.get("pair_timeout"):
        return -9, "", "timeout", 1.0
    prs = scn["pairs"]
    tr = [dict(t) for pr in prs for t in pr["tracks"]]
    vi = [dict(v) for pr in prs for v in pr["vias"]]
    op = [(pr[k], pr["status"]) for pr in prs if not pr["routed"] for k in ("p", "n")]
    stats = {"pairs": len(prs)}
    if scn.get("pair_seconds") is not None:   # the router's own STAT seconds (pair.rs:4700)
        stats["seconds"] = scn["pair_seconds"]
    pcbr_io.write_routes(raw, {"stage": "pair", "tracks": tr, "vias": vi, "open": op, "stats": stats}, fnv(board))
    if scn.get("zero_len"):   # one zero-length segment of USB_P in pairs.raw (write_routes itself refuses one)
        _fix(raw)
        lines = open(raw, encoding="ascii").read().split("\n")
        k = next(i for i, ln in enumerate(lines) if ln.startswith("T 10 "))
        t = lines[k].split()
        lines[k] = " ".join(t[:8] + t[6:8])
        _write(raw, "\n".join(lines))
    L = ["PROF test", "STAT module_test=none pairs_human_escapes=0"]
    for pr in prs:
        L.append("PAIR %d %d %s %s routed=%d status=%s unc=0 unc_max=5000000 skew=0 skew_max=- gap_bad=0 vias=%d "
                 "human_vias=0 bumps=0 fallbacks=0 astar=0 len=0 pops=1 seconds=0.10 cfail=- vtry=0 vok=0 capped=0 hgeo=0 "
                 "hw1=0 acc=0 hesc=0 dgb=0/0/0 stub=0/0/0 p2=0/0/0/0 vt=0/0/0 open=%d tunerej=0/0/0/0 close=0/0/0/0/- "
                 "closeruns=- esc=0/0/-" % (pr["p"], pr["n"], pr["pn"], pr["nn"], pr["routed"], pr["status"],
                                            len(pr["vias"]), pr["open"]))
    if scn.get("bad_pair_line"):
        L.append("PAIR x1 2 S1 S2 routed=1 status=clean open=0")
    L.append("RESULT stage=pair board=synthpf pairs=%d" % len(prs))
    _write(rep, "\n".join(L) + "\n")
    if scn.get("pair_sleep"):
        time.sleep(scn["pair_sleep"])
    return ((0 if all(pr["status"] == "clean" for pr in prs) else 1), "RESULT stage=pair board=synthpf\n", "",
            scn.get("pair_dt", 0.5))


def fake_check(cmd, scn):
    """VIOL kind a b layer. check_bad: a pair track vs PAD3 (a pad of S3: pair-pad); check_plane: a pair track vs the
    first plane track T0 (pair-plane); check_other: T0 vs PAD25 whenever plane copper leads (in the baseline too);
    check_padnew: T0 vs PAD0 (S1's ball) only with pair copper present (new, names a pair's pad); check_una: T1 vs PAD24
    (GND's own pad) only with pair copper present (new, names no pair); check_dup: the baseline's tuple once more with
    pair copper present; base_rc: the baseline check fails; base_kill / round_kill: rc -9 with err "timeout" (our wall
    kill) or "" (a SIGKILL) for the baseline / every round."""
    rep = cmd[cmd.index("--report") + 1]
    r = pcbr_io.read_routes(cmd[3])
    is_base = os.path.basename(cmd[3]) == "check_base.routes"
    if scn.get("base_rc") is not None and is_base:
        return scn["base_rc"], "", "check: bad input", 0.1
    if scn.get("base_kill") is not None and is_base:     # pipeline._run's kill: rc -9, err "timeout" (ours) or "" (a SIGKILL)
        return -9, "", scn["base_kill"], 300.0
    if scn.get("round_kill") is not None and not is_base:
        return -9, "", scn["round_kill"], 300.0
    paired = any(t["net"] != 9 for t in r["tracks"])
    v = ["VIOL clearance T%d PAD3 0" % i for i, t in enumerate(r["tracks"]) if t["net"] in scn.get("check_bad", ())]
    v += ["VIOL clearance T%d T0 0" % i for i, t in enumerate(r["tracks"]) if t["net"] in scn.get("check_plane", ())]
    if scn.get("check_other") and r["tracks"] and r["tracks"][0]["net"] == 9:
        v.append("VIOL clearance T0 PAD25 0")   # plane copper vs a pad: in the plane-alone baseline as well
    if scn.get("check_padnew") and any(t["net"] == 1 for t in r["tracks"]):   # caused by S1's copper, names only its pad
        v.append("VIOL clearance T0 PAD0 0")
    if scn.get("check_una") and paired:
        v.append("VIOL clearance T1 PAD24 0")
    if scn.get("check_dup") and paired:   # the baseline's own tuple once more (as a via-via mask item per layer)
        v.append("VIOL clearance T0 PAD25 0")
    _write(rep, "".join(x + "\n" for x in v) + "RESULT stage=check violations=%d\n" % len(v))
    return (1 if v else 0), "RESULT stage=check\n", "", 0.2


def unit_runner(scn, calls):
    def r(cmd, timeout, env):
        calls.append((list(cmd), timeout, dict(env)))
        if cmd[1] == "pair":
            return fake_pair(cmd, scn)
        if cmd[1] == "check":
            return fake_check(cmd, scn)
        raise RuntimeError("unexpected %r" % (cmd,))
    return r


# ------------------------------------------------------------------------------------------------ the spec pack (fake)
PACK = os.path.join(TMP, "pack")
# S3 / S4: a length group, not a pair of the spec (tunelast 9ba301f leaves a spec pair's nets out of its length groups, so
# a group of pair nets alone would leave S5t nothing to run); the fake pair router still lays them (PAIR_B, scenario SCN)
SPEC_GROUPS = {"c4spec": 2, "slug": SLUG, "length_groups": [{"rule": "HT_g0", "id": "g0", "kind": "lane", "nets": ["S3", "S4"],
                                                             "fromto": {}, "tol_mm": 2.5}],
               "pair_groups": [{"rule": "HT_dp_D", "id": "dp", "pairs": [["S1", "S2"], ["S5", "S6"], ["S7", "S8"],
                                                                         ["USB_P", "USB_N"], ["T_P", "T_N"]]}],
               "intra_skew_groups": []}


def make_pack(root, spec=SPEC_GROUPS, slug=SLUG):
    os.makedirs(os.path.join(root, slug), exist_ok=True)
    with open(os.path.join(root, slug, "spec_groups.json"), "w", encoding="utf-8", newline="\n") as f:
        f.write(json.dumps(spec, indent=1, sort_keys=True) + "\n")
    _write(os.path.join(root, slug, "spec.kicad_dru"), "(version 1)\n# ===== section 0\n# ===== section 2\n")
    return root


make_pack(PACK)
ORIG = os.path.join(TMP, "orig", "orig.kicad_pcb")
_write(ORIG, "(kicad_pcb)")
PCBR_FAKE = os.path.join(TMP, "pcbr_fake")
UB = os.path.join(TMP, "unit")
BOARD = synth_board(os.path.join(TMP, "synth", "board.pcbr"))


def trig_for(key=PACK):
    sp = os.path.join(key, SLUG, "spec_groups.json")
    return {"switch": "1", "mode": D.HANDOVER_MODE, "key": key, "slug": SLUG, "spec": sp, "spec_sha256": D.sha_file(sp)}


def stage(name, scn=SCN, pre=True, only=True, mode="copy", board=None, wd=None, env_extra=None, patch=None):
    wd = wd or os.path.join(UB, name, "wd")
    os.makedirs(wd, exist_ok=True)
    shutil.copyfile(BOARD, os.path.join(wd, "board.pcbr"))
    bf = board or os.path.join(wd, "board.pcbr")
    if pre:
        write_pre(os.path.join(wd, "planes.routes"), os.path.join(wd, "board.pcbr"))
    if only:
        _write(os.path.join(wd, "s3.only.txt"), "\n".join(ONLY_S1P) + "\n")
    calls = []
    env = dict(os.environ, PCBR_HUMAN_REF="1", PCBR_ROLE_HUMAN="1", PCBR_KEEP_ME="x", **CTX)
    env[KEY] = PACK
    env.update(env_extra or {})
    saved = D.HANDOVER_MODE
    D.HANDOVER_MODE = mode
    saved_p = {k: getattr(k[0], k[1]) for k in (patch or {})}
    for (o, a), v in (patch or {}).items():
        setattr(o, a, v)
    try:
        rec = D.run_stage(wd, bf, PCBR_FAKE, env, unit_runner(scn, calls), trig_for(),
                          pre=os.path.join(wd, "planes.routes") if pre else None,
                          only=os.path.join(wd, "s3.only.txt") if only else None)
    finally:
        D.HANDOVER_MODE = saved
        for (o, a), v in saved_p.items():
            setattr(o, a, v)
    return rec, wd, calls


def rows_by(rec):
    return {r["pname"]: r for r in rec.get("per_pair") or []}


# ================================================================ 1. trigger
os.environ.pop(KEY, None)
g0, r0 = D.triggers("hard", BID, ORIG)
os.environ[KEY] = PACK
g1, r1 = D.triggers("medium", BID, ORIG)
g2, r2 = D.triggers("hard", "H98_other", ORIG)
g3, r3 = D.triggers("hard", BID, ORIG)
pack_np = make_pack(os.path.join(TMP, "pack_np"), spec={"length_groups": [{"nets": ["S3"], "tol_mm": 1}], "pair_groups": [],
                                                       "intra_skew_groups": []})
os.environ[KEY] = pack_np
g4, r4 = D.triggers("hard", BID, ORIG)
pack_ip = make_pack(os.path.join(TMP, "pack_ip"), spec={"pair_groups": [], "intra_skew_groups": [{"pairs": [["S1", "S2"]]}]})
os.environ[KEY] = pack_ip
g5, r5 = D.triggers("hard", BID, ORIG)
os.environ.pop(KEY, None)
check("1. trigger: no key / not hard / no spec file / no pair -> not run, each with its why; a pair group or an intra-pair "
      "group -> run, with the spec file's path, sha256, slug and pair counts",
      (g0, g1, g2, g4, g3, g5) == (False, False, False, False, True, True) and "no key" in r0["why"]
      and "not hard" in r1["why"] and "no spec_groups.json" in r2["why"] and "no pair" in r4["why"]
      and r3["spec_pairs"] == 5 and r3["slug"] == SLUG and len(r3["spec_sha256"]) == 64 and r5["spec_intra_pairs"] == 1
      and r3["mode"] == "copy", (r0, r1, r2, r3, r4, r5))
os.environ[KEY] = PACK
sd = D.spec_dru(BID, ORIG)
sd_other = D.spec_dru("H98_other", ORIG)
os.environ.pop(KEY, None)
sd_nokey = D.spec_dru(BID, ORIG)
check("1. spec_dru (S0's --dru): the key's <slug>\\spec.kicad_dru with its sha256; none without the key or the file",
      sd.get("path") == os.path.join(PACK, SLUG, "spec.kicad_dru") and sd.get("sha256") == D.sha_file(sd["path"])
      and "path" not in sd_other and "no key" in sd_nokey.get("why", ""), (sd, sd_other, sd_nokey))
check("1. the switch is '1' stripped only", all((os.environ.__setitem__(SD, v) or D.on()) == w
                                                for v, w in (("1", True), (" 1 ", True), ("0", False), ("true", False), ("", False), ("2", False))))
os.environ.pop(SD, None)
check("1. slug candidates: H24_tinyfpga-ex -> 24_tinyfpga-ex, the id, the original's folder (never opened)",
      D.slug_candidates("H24_tinyfpga-ex", r"C:\x\24_tinyfpga-ex\ref_refill.kicad_pcb") == ["24_tinyfpga-ex", "H24_tinyfpga-ex"])

# ================================================================ 2. keep rule
rec, wd, calls = stage("main")
rb = rows_by(rec)
check("2. keep rule: S1/S2 (clean, open 0, no check item) and USB_P/N kept; S3/S4 dirty, S5/S6 open 1, S7/S8 a check item, "
      "T_P/T_N time -> not kept",
      rec["ok"] and rec["kept"] == 2 and rb["S1"]["kept"] and rb["USB_P"]["kept"] and rb["S3"]["why"] == "dirty"
      and rb["S5"]["why"] == "open" and rb["S7"]["why"] == "check" and rb["T_P"]["why"] == "time"
      and rec["dropped"] == {"dirty": 1, "open": 1, "check": 1, "time": 1} and rec["kept_nets"] == [1, 2, 10, 11]
      and rec["candidates"] == 3 and rec["pairs"] == 6 and rec["clean"] == 4 and rec["limit_bit"] is True,
      {k: rec.get(k) for k in ("ok", "kept", "dropped", "kept_nets", "candidates", "why", "fallback")})
rd_ = rec.get("check_rounds") or []
check("2. check rounds: round 0 names S7/S8 (S7's track vs PAD3, a pair-pad item; the plane-vs-pad item T0/PAD25 is in the "
      "plane-alone baseline and ignored), round 1 on the rest names nothing",
      len(rd_) == 2 and rd_[0]["named"] == 1 and rd_[0]["baseline"] == 1 and rd_[0]["unattributed"] == 0
      and rd_[1]["named"] == 0 and rd_[1]["baseline"] == 1 and rd_[1]["candidates"] == 2
      and rec.get("check_baseline_items") == 1 and rec.get("check_unattributed") == 0
      and rb["S7"].get("check_first") == [["clearance", "T%d" % (len(PLANES) + 3), "PAD3", "0"]], (rd_, rb["S7"].get("check_first")))
pc = [c for c in calls if c[0][1] == "check"]
ci = [k for k, c in enumerate(calls) if c[0][1] == "check"]
pi = [k for k, c in enumerate(calls) if c[0][1] == "pair"]
u0 = pcbr_io.read_routes(os.path.join(wd, "s1d", "check_union_r0.routes"))
b0 = pcbr_io.read_routes(os.path.join(wd, "s1d", D.BASE_ROUTES))
check("2. baseline (director 18:2x): one pcbr check of the plane copper alone (s1d\\check_base.routes = planes.routes' items, "
      "no pair) runs first, before pcbr pair; then the rounds, plane copper first, then the candidates' copper (labels "
      "T<i> >= the plane count are pair items)",
      len(pc) == 3 and ci[0] < pi[0] < ci[1] and pc[0][0][3] == os.path.join(wd, "s1d", D.BASE_ROUTES)
      and [t["net"] for t in b0["tracks"]] == [9, 9] and not b0["vias"] and b0["source"] == fnv(os.path.join(wd, "board.pcbr"))
      and [t["net"] for t in u0["tracks"]] == [9, 9, 1, 1, 2, 7, 8, 10, 11] and pc[1][0][2] == os.path.join(wd, "board.pcbr")
      and (rec.get("check_base") or {}).get("items") == 1, ([t["net"] for t in u0["tracks"]], rec.get("check_base")))
# D-d's fixtures (director 18:2x): pair-plane (not kept), baseline-only (ignored), pair-pad (not kept), a new item naming
# a pair's pad only (not kept), a new item naming no pair (nothing kept), the baseline check failing (no pair router)
r_, w_, _ = stage("dd_plane", dict(SCN, check_bad=set(), check_plane={10}))
rb_ = rows_by(r_)
check("2. D-d pair-plane: a new item naming USB_P's track and a plane track (T0) -> USB not kept ('check'); S1/S2 and S7/S8 kept",
      r_["kept"] == 2 and rb_["USB_P"]["why"] == "check" and rb_["S1"]["kept"] and rb_["S7"]["kept"]
      and rb_["USB_P"]["check_first"][0][1:3] == ["T%d" % (len(PLANES) + 5), "T0"], {k: (v["why"], v.get("check_first")) for k, v in rb_.items()})
r_, w_, _ = stage("dd_base", dict(SCN, check_bad=set()))
check("2. D-d baseline-only: the plane-vs-pad item (T0/PAD25) is in the baseline and in the union -> ignored; all three "
      "candidates kept after one round",
      r_["kept"] == 3 and len(r_["check_rounds"]) == 1 and r_["check_rounds"][0]["baseline"] == 1
      and r_["check_rounds"][0]["named"] == 0 and r_["check_rounds"][0]["unattributed"] == 0, r_.get("check_rounds"))
r_, w_, _ = stage("dd_pad", dict(SCN, check_bad={10}, check_other=False))
rb_ = rows_by(r_)
check("2. D-d pair-pad: a new item naming USB_P's track and PAD3 (a pad of S3) -> USB not kept ('check'); the rest kept",
      r_["kept"] == 2 and rb_["USB_P"]["why"] == "check" and rb_["USB_P"]["check_first"][0][2] == "PAD3"
      and r_["check_baseline_items"] == 0, {k: v["why"] for k, v in rb_.items()})
r_, w_, _ = stage("dd_padnew", dict(SCN, check_bad=set(), check_padnew=True))
rb_ = rows_by(r_)
check("2. D-d a new item naming only a plane track and S1's ball pad (PAD0) -> S1/S2 not kept ('check'); S7/S8, USB kept",
      r_["kept"] == 2 and rb_["S1"]["why"] == "check" and rb_["S7"]["kept"] and rb_["USB_P"]["kept"]
      and r_["check_rounds"][0]["named"] == 1 and r_["check_rounds"][-1]["unattributed"] == 0,
      ({k: v["why"] for k, v in rb_.items()}, r_.get("check_rounds")))
r_, w_, _ = stage("dd_una", dict(SCN, check_bad=set(), check_una=True))
rb_ = rows_by(r_)
check("2. D-d a new item naming no pair (plane track T1 vs GND's pad PAD24, absent from the baseline) -> nothing kept, every "
      "candidate 'check-unattributed'; the record counts it",
      r_["kept"] == 0 and r_["ok"] and r_["dropped"].get("check-unattributed") == 3 and r_["check_unattributed"] == 1
      and rb_["S1"]["check_first"] == [["clearance", "T1", "PAD24", "0"]], (r_.get("dropped"), r_.get("check_rounds")))
r_, w_, cl_ = stage("dd_unaplus", dict(SCN, check_bad={7}, check_una=True))
check("2. D-d named and unattributed in one round: S7/S8 out first ('check'), then round 1 still finds the new item -> the "
      "rest 'check-unattributed'",
      r_["kept"] == 0 and rows_by(r_)["S7"]["why"] == "check" and r_["dropped"].get("check-unattributed") == 2
      and len(r_["check_rounds"]) == 2, r_.get("check_rounds"))
r_, w_, cl_ = stage("dd_basefail", dict(SCN, base_rc=3))
check("2. D-d the baseline check fails (rc 3): the stage fails before any pair (no pcbr pair), nothing kept, s3_args hands "
      "S1p's files on",
      r_["ok"] is False and r_["kept"] == 0 and "baseline check failed rc=3" in (r_.get("why") or "") and not r_["limit_bit"]
      and not [c for c in cl_ if c[0][1] == "pair"] and D.s3_args(w_, ["--pre", "x"], {})[2] is None
      and (r_.get("check_base") or {}).get("rc") == 3, r_.get("why"))
for nm, scn_, want in (("rc3", dict(SCN, pair_rc=3), "pair router rc=3"), ("killed", dict(SCN, pair_timeout=True), "killed"),
                       ("none", dict(SCN, pairs=[PAIR_B, PAIR_C, PAIR_F]), "nothing kept")):
    r_, w_, _ = stage("f_" + nm, scn_)
    a3, e3, pb3 = D.s3_args(w_, ["--pre", "x"], {"PCBR_ONLY": "y"})
    check("2. %s: kept 0, %s; s3_args hands S1p's files on unchanged, no planner copy" % (nm, want),
          r_["kept"] == 0 and want in (r_.get("why") or "") and (r_["ok"] is (nm == "none")) and a3 == ["--pre", "x"]
          and e3 == {"PCBR_ONLY": "y"} and pb3 is None and not os.path.exists(os.path.join(w_, "s1d", D.PRE)), r_.get("why"))
r_, w_, _ = stage("rounds", dict(SCN, check_bad={1, 2, 7, 10}))
check("2. every candidate named by the check -> nothing kept (round 0 names all three)",
      r_["kept"] == 0 and r_["dropped"].get("check") == 3 and len(r_["check_rounds"]) == 1, r_.get("check_rounds"))
r_, w_, _ = stage("dup", dict(SCN, check_bad=set(), check_dup=True))
check("2. 丙 (h) a duplicate tuple: the baseline's item (T0/PAD25) once in the baseline, twice in the union -> one ignored, "
      "the second copy new and unattributed -> nothing kept ('check-unattributed')",
      r_["kept"] == 0 and r_["check_rounds"][0]["baseline"] == 1 and r_["check_rounds"][0]["unattributed"] == 1
      and r_["dropped"] == {"dirty": 1, "open": 1, "time": 1, "check-unattributed": 3}, r_.get("check_rounds"))

# ---- check fix round (director 11-18 19:3x): time cuts (甲-1, 甲-2), the stage bound, stage errors (乙-1)
TC = lambda r: [(x["step"], x["why"]) for x in r.get("time_cuts") or []]  # noqa: E731
check("2. 甲-1 pass 0 (a `time` status): limit_bit, time cut (pair, limit); every pair not clean marked 'possibly cut by "
      "time' (S3/S4 dirty, T_P/T_N time), clean ones not (S5/S6, clean with open 1, included); time_cut_pairs 2",
      rec["limit_bit"] is True and ("pair", "limit") in TC(rec) and rec["time_cut_pairs"] == 2
      and rb["S3"].get("time_cut") == "possible" and rb["T_P"].get("time_cut") == "possible"
      and not rb["S5"].get("time_cut") and not rb["S1"].get("time_cut") and not rb["S7"].get("time_cut"),
      (TC(rec), {k: v.get("time_cut") for k, v in rb.items()}))
PAIR_G = dict(PAIR_F, status="pops:150000")   # pass 1 left a pass-0 failure as it was: routed=0, pass 0's reason
r_, w_, _ = stage("t1_pass1", dict(SCN, pairs=[PAIR_A, PAIR_E, PAIR_G], check_bad=set(), pair_dt=640.0))
rb_ = rows_by(r_)
check("2. 甲-1 pass 1: a retry the limit skipped keeps pass 0's result (routed=0, status pops:..., never `time`); pcbr pair "
      "took 640 s >= its limit -> limit_bit, time cut (pair, limit), T_P marked; S1/S2 and USB kept as before",
      r_["limit_bit"] and ("pair", "limit") in TC(r_) and r_["time_cut_pairs"] == 1 and rb_["T_P"].get("time_cut") == "possible"
      and rb_["T_P"]["why"] == "not routed" and r_["kept"] == 2 and r_["pair_s"] == 640.0, (TC(r_), r_.get("time_cut_pairs")))
r_, w_, _ = stage("t1_close", dict(SCN, pairs=[PAIR_A, PAIR_B, PAIR_E], check_bad=set(), pair_seconds="612.000"))
rb_ = rows_by(r_)
check("2. 甲-1 closure post-pass stop (pair_close.rs:413-415): S3/S4 left dirty, the router's own STAT seconds 612 >= its "
      "limit (our 0.5 s not) -> limit_bit, S3/S4 marked; the clean pairs kept",
      r_["limit_bit"] and r_["pair_reported_s"] == 612.0 and rb_["S3"].get("time_cut") == "possible" and r_["time_cut_pairs"] == 1
      and r_["kept"] == 2, (TC(r_), r_.get("pair_reported_s")))
r_, w_, _ = stage("t1_none", dict(SCN, pairs=[PAIR_A, PAIR_B, PAIR_E], check_bad=set(), pair_seconds="12.000"))
check("2. 甲-1 control: no `time` status, 0.5 s and 12 s under the limit -> limit_bit false, no time cut, nothing marked",
      r_["limit_bit"] is False and TC(r_) == [] and r_["time_cut_pairs"] == 0 and r_["kept"] == 2, TC(r_))
r_, w_, _ = stage("t2_round", dict(SCN, pairs=[PAIR_A, PAIR_D, PAIR_E], check_bad=set(), round_kill="timeout"))
check("2. 甲-2 a check round killed at our 300 s wall (rc -9, err 'timeout'): the round keeps the err and is a time cut "
      "(check r0, time-check), limit_bit; its candidates 'time-check', nothing kept",
      r_["ok"] and r_["kept"] == 0 and r_["limit_bit"] and TC(r_) == [("check r0", "time-check")]
      and r_["check_rounds"][0]["err"] == "timeout" and r_["check_rounds"][0]["time_cut"] is True
      and r_["dropped"] == {"time-check": 3}, (TC(r_), r_.get("check_rounds"), r_.get("dropped")))
r_, w_, _ = stage("t2_sigkill", dict(SCN, pairs=[PAIR_A, PAIR_D, PAIR_E], check_bad=set(), round_kill=""))
check("2. 甲-2 rc -9 without 'timeout' (a SIGKILL, e.g. OOM) stays a kill: candidates 'check killed', no time cut, "
      "limit_bit false",
      r_["kept"] == 0 and r_["limit_bit"] is False and TC(r_) == [] and r_["dropped"] == {"check killed": 3}
      and r_["check_rounds"][0]["time_cut"] is False, (TC(r_), r_.get("dropped")))
r_, w_, cl_ = stage("t2_base", dict(SCN, base_kill="timeout"))
check("2. 甲-2 the baseline check killed at our wall: a time cut (baseline, time-check), the stage fails before pcbr pair",
      r_["ok"] is False and r_["limit_bit"] and TC(r_) == [("baseline", "time-check")] and "time cut" in r_["why"]
      and not [c for c in cl_ if c[0][1] == "pair"], (TC(r_), r_.get("why")))
r_, w_, _ = stage("t2_pairwall", dict(SCN, pair_timeout=True))
check("2. the pair router killed at our wall: a time cut (pair, wall), limit_bit, nothing kept",
      r_["ok"] is False and r_["limit_bit"] and TC(r_) == [("pair", "wall")] and r_["kept"] == 0, (TC(r_), r_.get("why")))
r_, w_, cl_ = stage("t3_base", patch={(D, "S1D_STAGE_LIMIT_S"): 0.0})
check("2. stage bound S1D_STAGE_LIMIT_S (director 19:3x): no room -> nothing starts (no baseline, no pcbr pair), a time cut "
      "(baseline, stage-limit), limit_bit; nothing handed over",
      r_["ok"] is False and r_["limit_bit"] and TC(r_) == [("baseline", "stage-limit")] and not cl_
      and D.s3_args(w_, ["--pre", "x"], {})[2] is None, (TC(r_), r_.get("why")))
r_, w_, cl_ = stage("t3_pair", patch={(D, "S1D_STAGE_LIMIT_S"): 0.5})
check("2. stage bound: under 1 s left after the baseline -> pcbr pair does not start: time cut (pair, stage-limit)",
      r_["ok"] is False and TC(r_) == [("pair", "stage-limit")] and [c[0][1] for c in cl_] == ["check"], (TC(r_), r_.get("why")))
r_, w_, cl_ = stage("t3_rounds", dict(SCN, pairs=[PAIR_A, PAIR_E], check_bad=set(), pair_sleep=2.2),
                    patch={(D, "S1D_STAGE_LIMIT_S"): 2.0})
pp_ = [c for c in cl_ if c[0][1] == "pair"]
check("2. stage bound: pcbr pair gets --time-limit 1 (the room left, whole seconds) and ends past the bound -> no check "
      "round starts; its candidates 'time-stage', nothing kept, a time cut (check r0, stage-limit); the keep rule never "
      "reads the clock",
      r_["kept"] == 0 and r_["limit_bit"] and TC(r_) == [("check r0", "stage-limit")] and r_["dropped"] == {"time-stage": 2}
      and [c[0][1] for c in cl_] == ["check", "pair"] and pp_ and pp_[0][0][-2:] == ["--time-limit", "1"]
      and r_["check_rounds"] == [{"round": 0, "rc": None, "stopped": "stage-limit", "candidates": 2}],
      (TC(r_), r_.get("dropped"), [c[0][1] for c in cl_]))


def _raise_os(*a, **k):
    raise OSError("disk gone (test)")


orig_mpb = D.make_planner_board
for nm, scn_, patch_, want in (
        ("e_zero", dict(SCN, check_bad=set(), zero_len=True), None, "zero-length"),
        ("e_mpb", dict(SCN, check_bad=set()),
         {(D, "make_planner_board"): lambda rb0, b0, balls, kos, outp: orig_mpb(rb0, b0, list(balls) + [999], kos, outp)},
         "ball PAD lines changed"),
        ("e_pairline", dict(SCN, bad_pair_line=True), None, "ValueError"),
        ("e_oserror", dict(SCN), {(D, "array_facts"): _raise_os}, "OSError")):
    r_, w_, _ = stage(nm, scn_, patch=patch_)
    j_ = json.load(open(os.path.join(w_, "s1d", D.RECORD), encoding="utf-8"))
    a3, e3, pb3 = D.s3_args(w_, ["--pre", "x"], {"PCBR_ONLY": "y"})
    check("2. 乙-1 %s: a stage error (%s), not a refusal: ok False, kept 0, nothing handed over (the record file: kept 0, no "
          "file), s3_args = S1p's files, no planner copy" % (nm, want),
          r_["ok"] is False and r_["kept"] == 0 and (r_.get("why") or "").startswith("stage error: ") and want in r_["why"]
          and not r_.get("refused") and j_["files"] == {} and j_["record"]["kept"] == 0 and a3 == ["--pre", "x"]
          and e3 == {"PCBR_ONLY": "y"} and pb3 is None and not any(x.get("kept") for x in r_.get("per_pair") or []),
          r_.get("why"))

# ================================================================ 3. re-flag and the pre file
kp = pcbr_io.read_routes(os.path.join(wd, "s1d", D.KEPT))
pre_d = pcbr_io.read_routes(os.path.join(wd, "s1d", D.PRE))
kept_items = PAIR_A["tracks"] + PAIR_E["tracks"]
check("3. pairs_kept.routes: the kept pairs' items only (S1 x2, S2 + its via, USB_P, USB_N), every one flag F, SOURCE = the board",
      len(kp["tracks"]) == 5 and len(kp["vias"]) == 1 and all(x["flags"] == "F" for x in kp["tracks"] + kp["vias"])
      and {t["net"] for t in kp["tracks"]} == {1, 2, 10, 11} and kp["source"] == fnv(os.path.join(wd, "board.pcbr"))
      and [(t["a"], t["b"]) for t in kp["tracks"]] == [(t["a"], t["b"]) for t in kept_items], kp["tracks"])
check("3. pre_s1d.routes = planes.routes (first, unchanged) + the kept pairs; nothing of S3/S4, S5/S6 or S7/S8",
      pre_d["tracks"][:2] == pcbr_io.read_routes(os.path.join(wd, "planes.routes"))["tracks"]
      and pre_d["tracks"][2:] == kp["tracks"] and pre_d["vias"] == kp["vias"]
      and not {t["net"] for t in pre_d["tracks"]} & {3, 4, 5, 6, 7, 8}, [t["net"] for t in pre_d["tracks"]])
check("3. reflag: '-' / '' -> F, F kept, other flags kept (+F)",
      [x["flags"] for x in D.reflag([{"flags": ""}, {"flags": "-"}, {"flags": "F"}, {"flags": "H"}, {"flags": "MF"}])] == ["F", "F", "F", "HF", "MF"])
rw_, ww_, _ = stage("nopre", pre=False)
pre_np = pcbr_io.read_routes(os.path.join(ww_, "s1d", D.PRE))
check("3. S1p off (no planes.routes): pcbr pair gets '-', pre_s1d.routes = the kept pairs only",
      rw_["kept"] == 2 and len(pre_np["tracks"]) == 5)

# ================================================================ 4. ONLY edits
only_lines = open(os.path.join(wd, "s1d", D.ONLY), encoding="ascii").read().splitlines()
want_lines = [x for x in ONLY_S1P if not re.match(r"^ONLY (1|2|10|11) ", x)]
check("4. s1d.only.txt = S1p's list with every line of a kept net (1, 2, 10, 11) out, comments and other lines as they were",
      only_lines[1:] == want_lines and only_lines[0].startswith("# PAIRFIRST") and rec["only"]["lines_removed"] == 4
      and rec["only"]["anchored_lines"] == 0 and rec["only"]["base"] == "s1p", only_lines)
rf_, wf_, _ = stage("nofull", only=False)
lf = [x for x in open(os.path.join(wf_, "s1d", D.ONLY), encoding="ascii").read().splitlines() if x.startswith("ONLY")]
bfull = pcbr_io.read_board(BOARD)
want_full = ["ONLY %d %s" % (n, " ".join(map(str, v))) for n, v in D.only_full_lines(bfull) if n not in (1, 2, 10, 11)]
check("4. S1p off (no list): every net with two or more pads, all its pads (s1_escape.only_full), kept nets out",
      lf == want_full and rf_["only"]["base"] == "full" and S.only_full(S.scan_board(BOARD)) == dict(D.only_full_lines(bfull)), lf)
scn_anchor = dict(SCN, pairs=[dict(PAIR_A, tracks=[T(1, ball(B[1]), j1(1)), T(2, ball(B[2]), j1(2))], vias=[]), PAIR_E])
ra_, wa_, _ = stage("anchor", scn_anchor)
la = open(os.path.join(wa_, "s1d", D.ONLY), encoding="ascii").read().splitlines()
check("4. S1 kept with R2.1 (pad 30) unreached: its line holds pad 30 plus one anchor, the nearest reached pad on a signal "
      "layer (J1.1, pad 16); S2 / USB out; pads_unreached_geom 1",
      ra_["kept"] == 2 and la[-1] == "ONLY 1 16 30" and not any(re.match(r"^ONLY (2|10|11) ", x) for x in la)
      and ra_["only"]["anchored_lines"] == 1 and ra_["pads_unreached_geom"] == 1, la[-3:])
b_noS = pcbr_io.read_board(BOARD)
for i in (0, 16):
    b_noS["pads"][i]["layers"] = [2]
check("4. anchor_for: none when no reached pad lies on a signal-role layer", D.anchor_for(b_noS, {0, 16}, [30]) is None
      and D.anchor_for(bfull, {0, 16}, [30]) == 16)
rn_, wn_, _ = stage("noanchor", scn_anchor, patch={(D, "anchor_for"): lambda b, r, u: None})
check("4. a kept net with an unreached pad and no anchor -> the pair is not kept (no-anchor); the other pair is",
      rows_by(rn_)["S1"]["why"] == "no-anchor" and rn_["kept"] == 1 and rn_["kept_nets"] == [10, 11], rows_by(rn_).get("S1"))
bad_only = False
try:
    D.write_only(os.path.join(TMP, "bad_only.txt"), [(1, [0, 17])], bfull, "x")
except ValueError:
    bad_only = True
check("4. write_only refuses a line pcbr would reject (a pad of another net)", bad_only)


# ---- 4b. S1d's ONLY edit after S1e (director 11-18 19:4x (o1)): s3_only on the list S3 gets, S1e's edits first
def s1e_list(w_, edits, base_lines=None):
    """a stand-in for S1e's hand-over in w_: s1e\\s3.only.txt = S1e's edits on S1p's list (or `base_lines`), and
    s1e\\escfirst.json naming them as applied (only_edits). Returns its path."""
    base_d = base_lines if base_lines is not None else S.read_only(os.path.join(w_, "s3.only.txt"))
    os.makedirs(os.path.join(w_, "s1e"), exist_ok=True)
    pth = S.write_only(os.path.join(w_, "s1e", "s3.only.txt"), S.apply_only_edits(base_d, edits)[0], "test")
    with open(os.path.join(w_, "s1e", "escfirst.json"), "w", encoding="utf-8") as f:
        json.dump({"only_edits": edits}, f)
    return pth


def s1d_first(w_, edits):
    """c7a4213's order: S1e's edits on S1d's list (s1d.only.txt)"""
    return S.apply_only_edits(S.read_only(os.path.join(w_, "s1d", D.ONLY)), edits)[0]


bd_ = os.path.join(wd, "board.pcbr")
p1p = os.path.join(wd, "s3.only.txt")
e_s, i_s = D.s3_only(wd, bd_, {"PCBR_ONLY": p1p, "X": "1"}, {"PCBR_ONLY": p1p})
check("4. s3_only, S3 reads S1p's list itself (S1e handed none, or every S1e edit reverted): PCBR_ONLY = s1d.only.txt, "
      "S1d's edit on that same list; base s1p, no overlap, sha256 of the file; the rest of the env as given",
      e_s == {"PCBR_ONLY": os.path.join(wd, "s1d", D.ONLY), "X": "1"} and i_s["base"] == "s1p" and i_s["edit_overlap"] == []
      and i_s["sha256"] == D.sha_file(os.path.join(wd, "s1d", D.ONLY)) and not os.path.exists(os.path.join(wd, "s1d", D.S3_ONLY)), i_s)
e_f, i_f = D.s3_only(wf_, os.path.join(wf_, "board.pcbr"), {}, {})
check("4. s3_only, no S1p list and S1e handed none: s1d.only.txt (S1d's edit on the full list), base full",
      e_f == {"PCBR_ONLY": os.path.join(wf_, "s1d", D.ONLY)} and i_f["base"] == "full", i_f)
ED1 = {"replace": [[3, 2, 31], [4, 3, 32]], "drop": [[9, 5], [9, 6]]}   # S1e: S3's and S4's balls slotted, two GND balls served
pe1 = s1e_list(wd, ED1)
e_e, i_e = D.s3_only(wd, bd_, {"PCBR_ONLY": pe1}, {"PCBR_ONLY": p1p})
fin_e = S.read_only(e_e["PCBR_ONLY"])
check("4. s3_only on S1e's list: s1d\\s1d_s3.only.txt = S1e's list (slots 31 / 32 kept as S1e wrote them, GND without the "
      "served balls) with nets 1, 2, 10, 11 out; = c7a4213's order (S1d's edit first, then S1e's) on the same edits; base "
      "s1e, edit_overlap []",
      e_e["PCBR_ONLY"] == os.path.join(wd, "s1d", D.S3_ONLY) and fin_e == s1d_first(wd, ED1) and fin_e[3] == [31, 18]
      and 5 not in fin_e[9] and not set(fin_e) & {1, 2, 10, 11} and i_e["base"] == "s1e" and i_e["edit_overlap"] == []
      and i_e["lines_removed"] == 4, (i_e, sorted(fin_e)))
m0 = os.path.getmtime(e_e["PCBR_ONLY"])
os.utime(e_e["PCBR_ONLY"], (m0 - 100, m0 - 100))
e_e2, i_e2 = D.s3_only(wd, bd_, {"PCBR_ONLY": pe1}, {"PCBR_ONLY": p1p})
check("4. s3_only again on the same lists (a resume): the file is not rewritten (mtime kept), same sha256",
      abs(os.path.getmtime(e_e2["PCBR_ONLY"]) - (m0 - 100)) < 0.01 and i_e2["sha256"] == i_e["sha256"])
ED2 = {"replace": ED1["replace"] + [[1, 0, 33]], "drop": ED1["drop"]}   # S1e also slots S1's ball (a kept pair's ball in U1)
pe2 = s1e_list(wd, ED2)
e_o, i_o = D.s3_only(wd, bd_, {"PCBR_ONLY": pe2}, {"PCBR_ONLY": p1p})
check("4. a kept pair net whose ball S1e edited (S1's ball 0 in the kept array U1): edit_overlap [1], recorded; the list is "
      "the same in either order (S1d's edit drops the whole line)",
      i_o["edit_overlap"] == [1] and S.read_only(e_o["PCBR_ONLY"]) == s1d_first(wd, ED2) and 1 not in S.read_only(e_o["PCBR_ONLY"]),
      i_o)
pe3 = s1e_list(wa_, ED2)
e_a, i_a = D.s3_only(wa_, os.path.join(wa_, "board.pcbr"), {"PCBR_ONLY": pe3},
                     {"PCBR_ONLY": os.path.join(wa_, "s3.only.txt")})
fin_a = S.read_only(e_a["PCBR_ONLY"])
check("4. with S1d's anchored line (S1: R2.1 + its anchor J1.1) and S1e's slot on S1's ball 0: the anchored line comes back "
      "as S1d wrote it ([16, 30]), = c7a4213's order; edit_overlap [1]",
      fin_a.get(1) == [16, 30] and fin_a == s1d_first(wa_, ED2) and i_a["edit_overlap"] == [1] and i_a["anchored_lines"] == 1,
      (i_a, fin_a.get(1)))

# ================================================================ 5. hand-over
ho = rec["hand_over"]
copy_p = os.path.join(wd, "s1d", D.PLANNER)
real_b = open(os.path.join(wd, "board.pcbr"), "rb").read()
copy_b = open(copy_p, "rb").read() if os.path.exists(copy_p) else b""
bc = pcbr_io.read_board(copy_p) if copy_b else None
check("5. planner copy written: the balls of the kept pairs in U1 (S1 A1 = pad 0, S2 A2 = pad 1) have net 0 there; every other "
      "pad as on the real board",
      bc is not None and ho["balls_removed"] == 2 and ho["arrays_touched"] == ["U1"] and bc["pads"][0]["net"] == 0
      and bc["pads"][1]["net"] == 0 and all(bc["pads"][i]["net"] == bfull["pads"][i]["net"] for i in range(2, len(bfull["pads"]))),
      ho)
kos = bc["keepouts"] if bc else []
new_ko = kos[1:]
in_ring = lambda pt, ring: pcbr_io._in_ring(pt[0], pt[1], ring)  # noqa: E731
cover = all(any(in_ring(t["a"], k["poly"][0]) and in_ring(t["b"], k["poly"][0]) and t["layer"] in k["layers"] for k in new_ko)
            for t in [PAIR_A["tracks"][0], PAIR_A["tracks"][2]]) if new_ko else False
cover_v = any(in_ring(ball(B[2]), k["poly"][0]) and k["layers"] == [0, 1, 2, 3] for k in new_ko)
check("5. keep-outs: the board's own keep-out stays id 0; the kept copper inside the U1 box (S1's ball track, S2's track and "
      "via) is written as TV keep-outs with ids from 1, covering each item on its layers (the via on its span); the free pair "
      "and S1's far track get none",
      len(kos) == 1 + ho["keepouts"] and ho["keepout_ids_from"] == 1 and ho["keepouts"] == 3 and all(k["flags"] == "TV" for k in new_ko)
      and kos[0]["flags"] == "V" and cover and cover_v, [(k["flags"], k["layers"]) for k in kos])
cl = copy_b.splitlines(True)
rl = real_b.splitlines(True)
tagged = [x for x in cl if x.startswith(D.COPY_TAG)]
rest = [x for x in cl if not x.startswith(D.COPY_TAG) and not (x.startswith(b"KEEPOUT ") and int(x.split()[1]) >= 1)]
rest = [re.sub(rb"^(PAD (?:0|1) 0 A[12]) 0 ", lambda m: m.group(1) + (b" 1 " if b"A1" in m.group(1) else b" 2 "), x) for x in rest]
check("5. the copy is the real board's bytes plus one tag line, the new KEEPOUT lines (before ZONE) and the two ball nets; "
      "nothing else (strip_planner_board drops the added lines)",
      len(tagged) == 1 and rest == rl and b"base=" + fnv(os.path.join(wd, "board.pcbr")).encode() in tagged[0]
      and cl.index([x for x in cl if x.startswith(b"ZONE ")][0]) > max(i for i, x in enumerate(cl) if x.startswith(b"KEEPOUT "))
      and D.strip_planner_board(copy_b).count(b"KEEPOUT ") == 1)
cls = {"nc": [], "signal": []}
for q in range(16):   # plan_escape.Ctx.classify's first test (:695): no net or free -> nc; read through pcbr_io as BoardData does
    p_ = bc["pads"][q]
    (cls["nc"] if (not p_["net"] or p_.get("free")) else cls["signal"]).append(q)
check("5. what the planner reads from the copy (pcbr_io.read_board, BoardData's reader): the kept balls are `nc` (not escaped, "
      "still obstacles: their pad copper stays), the V flag on every new keep-out (StaticSites reads V keep-outs)",
      0 in cls["nc"] and 1 in cls["nc"] and 2 in cls["signal"] and len(bc["pads"][0]["cu"]) == 1
      and all("V" in k["flags"] for k in new_ko))
a3, e3, pb3 = D.s3_args(wd, ["--pre", "planes"], {"PCBR_ONLY": "s1p"})
check("5. s3_args after a kept stage: --pre pre_s1d.routes, the env unchanged (S1e gets S1p's PCBR_ONLY, as arm A; "
      "director 19:4x (o1)), the planner copy for S1e",
      a3 == ["--pre", os.path.join(wd, "s1d", D.PRE)] and e3 == {"PCBR_ONLY": "s1p"} and pb3 == copy_p)
rr_, wr_, _ = stage("rf", mode="free")
rbr = rows_by(rr_)
check("5. RF mode ('free', ruling RF): S1/S2 (array end in U1) not kept ('array-end (RF mode)'), USB_P/N kept; no planner "
      "copy; the record names the mode",
      rr_["kept"] == 1 and rbr["S1"]["why"] == "array-end (RF mode)" and rbr["USB_P"]["kept"] and rr_["mode"] == "free"
      and not os.path.exists(os.path.join(wr_, "s1d", D.PLANNER)) and D.s3_args(wr_, [], {})[2] is None
      and rr_["hand_over"]["mode"] == "free", rbr)
ef_, wfr_, _ = stage("free_only", dict(SCN, pairs=[PAIR_E]))
check("5. a kept free pair outside every array box: no ball, no keep-out, so no copy (S1e's planner gets the real board)",
      ef_["kept"] == 1 and ef_["hand_over"]["balls_removed"] == 0 and ef_["hand_over"]["keepouts"] == 0
      and D.s3_args(wfr_, [], {})[2] is None)

# ================================================================ 6. env
pc0 = [c for c in calls if c[0][1] == "pair"]
envs = [c[2] for c in calls]
check("6. pcbr pair: argv pair board <planes.routes> s1d\\pairs.raw --report s1d\\pairs.txt --time-limit <the stage's room "
      "left, whole seconds, at most 600: 599 after the baseline here>; wall = that + 120 s",
      len(pc0) == 1 and pc0[0][0][1:5] == ["pair", os.path.join(wd, "board.pcbr"), os.path.join(wd, "planes.routes"),
                                          os.path.join(wd, "s1d", D.RAW)]
      and rec.get("pair_limit_s") in (599.0, 600.0)
      and pc0[0][0][5:] == ["--report", os.path.join(wd, "s1d", D.REPORT), "--time-limit", "%g" % rec["pair_limit_s"]]
      and pc0[0][1] == rec["pair_limit_s"] + 120.0 and rec["stage_limit_s"] == 600.0, ([c[:2] for c in pc0[:1]], rec.get("pair_limit_s")))
check("6. env of pcbr pair and pcbr check: PCBR_HUMAN_REF and the key removed, PCBR_PAIR_ESC=ball, PCBR_PAIR_CLOSE=post and "
      "PCBR_PAIR_ESC_XSITE=1 passed through, the rest kept; the record lists both; PCBR_ROLE_HUMAN removed too (丙 (d))",
      all("PCBR_HUMAN_REF" not in e and KEY not in e and "PCBR_ROLE_HUMAN" not in e and e.get("PCBR_PAIR_ESC") == "ball"
          and e.get("PCBR_PAIR_CLOSE") == "post" and e.get("PCBR_PAIR_ESC_XSITE") == "1" and e.get("PCBR_KEEP_ME") == "x"
          for e in envs)
      and rec["env_dropped"] == [KEY, "PCBR_HUMAN_REF", "PCBR_ROLE_HUMAN"]
      and rec["pair_env"] == {"PCBR_PAIR_CLOSE": "post", "PCBR_PAIR_ESC": "ball", "PCBR_PAIR_ESC_XSITE": "1"}, rec.get("pair_env"))
tk0 = D.pair_env_token(dict(os.environ, **CTX))
check("6. the pair-context token differs with PCBR_PAIR_CLOSE / XSITE, not with PCBR_HUMAN_REF or the key",
      tk0 != D.pair_env_token(dict(os.environ)) and tk0 == D.pair_env_token(dict(os.environ, PCBR_HUMAN_REF="1", **dict(CTX, **{KEY: "z"})))
      and tk0 != D.pair_env_token(dict(os.environ, PCBR_PAIR_CLOSE="post")))

# ================================================================ 7. path guard
opened = []
real_open, real_exists = builtins.open, os.path.exists


def rec_open(path, *a, **k):
    opened.append(str(path))
    return real_open(path, *a, **k)


def rec_exists(path):
    opened.append(str(path))
    return real_exists(path)


keyc = make_pack(os.path.join(TMP, "x", "constraints", "pack"))
os.environ[KEY] = keyc
builtins.open, os.path.exists = rec_open, rec_exists
try:
    gc_, rc_ = D.triggers("hard", BID, ORIG)
    sdc = D.spec_dru(BID, ORIG)
finally:
    builtins.open, os.path.exists = real_open, real_exists
os.environ.pop(KEY, None)
check("7. RA (c): a key under a constraints folder -> trigger and spec_dru refused, nothing under it opened or tested",
      gc_ is False and rc_.get("refused") and sdc.get("refused") and not any("constraints" in x.lower() for x in opened), opened[:5])
cb = os.path.join(TMP, "y", "constraints", "board.pcbr")
os.makedirs(os.path.dirname(cb), exist_ok=True)
shutil.copyfile(BOARD, cb)
rg_, wg_, cg_ = stage("guard_board", board=cb)
check("7. RA (c): a board file under a constraints folder -> the stage fails (refused, ok False), no process, nothing written",
      rg_.get("refused") and not rg_["ok"] and not cg_ and not os.path.exists(os.path.join(wg_, "s1d")))
rj_, wj_, cj_ = stage("guard_wd", wd=os.path.join(UB, "judge", "b"))
check("7. RA (c): a work dir under a judge folder -> refused, no process", rj_.get("refused") and not cj_)
k9ok = True
for q in (os.path.join(P.plat.data("boards", "hardtier_k9"), "24_tinyfpga-ex", "constraints", "report.json"),
          os.path.join(P.plat.data("boards", "hardtier_k9"), "24_tinyfpga-ex", "ref_refill.kicad_pcb")):
    try:
        D.guard(q)
        k9ok = False
    except D.Refused:
        pass
check("7. RA (c): any path in the K9 judge pack is refused", k9ok)
# 丙 (h): a pre or ONLY file under a constraints folder (code check fix round)
for nm, which in (("guard_pre", "pre"), ("guard_only", "only")):
    wq = os.path.join(UB, nm, "wd")
    os.makedirs(wq, exist_ok=True)
    shutil.copyfile(BOARD, os.path.join(wq, "board.pcbr"))
    cq = os.path.join(TMP, nm, "constraints")
    os.makedirs(cq, exist_ok=True)
    write_pre(os.path.join(wq, "planes.routes"), os.path.join(wq, "board.pcbr"))
    _write(os.path.join(wq, "s3.only.txt"), "\n".join(ONLY_S1P) + "\n")
    shutil.copyfile(os.path.join(wq, "planes.routes" if which == "pre" else "s3.only.txt"),
                    os.path.join(cq, "planes.routes" if which == "pre" else "s3.only.txt"))
    pre_q = os.path.join(cq if which == "pre" else wq, "planes.routes")
    only_q = os.path.join(cq if which == "only" else wq, "s3.only.txt")
    cq_calls = []
    rq = D.run_stage(wq, os.path.join(wq, "board.pcbr"), PCBR_FAKE, dict(os.environ, **{KEY: PACK}), unit_runner(SCN, cq_calls),
                     trig_for(), pre=pre_q, only=only_q)
    check("7. 丙 (h): a%s %s file under a constraints folder -> refused, no process, nothing written" % (
              "n" if which == "only" else "", "ONLY" if which == "only" else "pre"),
          rq.get("refused") and not rq["ok"] and not cq_calls and not os.path.exists(os.path.join(wq, "s1d")), rq.get("why"))
# 丙 (d): <dir>.judge folders; the judge pack's place unknown -> fail closed; a refused key on any tier
dj = os.path.join(TMP, "runs_x.judge", "H24_tinyfpga-ex", "board.pcbr")
try:
    D.guard(dj)
    dj_ok = False
except D.Refused:
    dj_ok = True
rjd_, wjd_, cjd_ = stage("guard_dotjudge", wd=os.path.join(UB, "root.judge", "b"))
check("7. 丙 (d): a path under a <dir>.judge folder (ingest.judge_dir_for's other form) is refused; a work dir there -> "
      "refused, no process", dj_ok and rjd_.get("refused") and not cjd_)
saved_ing = sys.modules.get("ingest")
sys.modules["ingest"] = None   # `import ingest` now fails
try:
    try:
        D.guard(os.path.join(TMP, "anything", "board.pcbr"))
        fc_ok = False
    except D.Refused as e:
        fc_ok = "unknown" in str(e)
finally:
    if saved_ing is None:
        sys.modules.pop("ingest", None)
    else:
        sys.modules["ingest"] = saved_ing
check("7. 丙 (d): the judge pack's place unknown (import ingest fails) -> the guard fails closed: every path refused", fc_ok)
os.environ[KEY] = keyc
tiers_ = {t: D.triggers(t, BID, ORIG) for t in ("medium", "small", "hard")}
os.environ.pop(KEY, None)
check("7. 丙 (d): a refused key ends the board on any tier (D-k): triggers refuses it on medium, small and hard before the "
      "tier test",
      all(g is False and r.get("refused") for g, r in tiers_.values()), {t: r.get("why") for t, (g, r) in tiers_.items()})

# ================================================================ 8. run_board with fakes
def step(cmd):
    if len(cmd) > 2 and os.path.basename(str(cmd[1])) == "ingest.py":
        return cmd[2]
    if len(cmd) > 1 and os.path.basename(str(cmd[1])) == "plan_planes.py":
        return "planner"
    if len(cmd) > 2 and str(cmd[1]) == "tune":
        return "pcbr tune"
    return "pcbr " + str(cmd[1])


def copper_lines(path):
    if not path or not os.path.exists(path):
        return ""
    with open(path, encoding="ascii", errors="replace") as f:
        return "".join(ln for ln in f if ln[:2] in ("T ", "V "))


PLANES_RESID = []   # pad names fake_planes puts in GND's residual list (as test_ladder 9's; 8h); empty: no residual line


def fake_planes(wd):
    """test_ladder's: planes.routes / planes.only.txt / planes.json, every zone pad outside U1 joined by one fixed track
    (PLANES_RESID: those pads left unconnected, in the residual list)"""
    b = pcbr_io.read_board(os.path.join(wd, "board.pcbr"))
    zone = {n for n in range(1, len(b["nets"])) if b["nets"][n]["kind"] == "Z"}
    st, tracks = {}, []
    for i, p in enumerate(b["pads"]):
        if p["net"] in zone:
            if b["fps"][p["fp"]]["ref"] == "U1":
                continue
            st[S1._pad_key(b, i)] = "root"
            tracks.append({"net": p["net"], "layer": 0, "pid": 0, "width": 100000, "flags": "F",
                           "a": (p["x"], p["y"]), "b": (p["x"] + MM, p["y"])})
    _write(os.path.join(wd, "planes.only.txt"), "")
    res = [{"net": "GND", "pads": list(PLANES_RESID)}] if PLANES_RESID else []
    _write(os.path.join(wd, "planes.json"), json.dumps({"board": b["name"], "human": None, "pad_status": st,
                                                        "residual": {"nets": len(res), "list": res}, "ours": {"via_objects": 0},
                                                        "arrays": [], "balls": []}))
    pcbr_io.write_routes(os.path.join(wd, "planes.routes"), {"stage": "planes", "tracks": tracks, "vias": [], "open": [],
                                                             "stats": {}}, b["hash"])
    _fix(os.path.join(wd, "planes.routes"))


class _nolock:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class Fake:
    """subprocess.run stand-in: S0 copies the sample; the plane planner writes fake_planes; `pcbr pair` / `pcbr check` as
    fake_pair / fake_check; `pcbr detail` writes its --pre copper through (as detail.rs) with SOURCE = the board it read;
    `pcbr opt` copies its input copper; `pcbr tune tune` returns its input (no change)."""

    def __init__(self, sample, scn):
        self.sample, self.scn = sample, scn
        self.calls, self.detail = [], []

    def __call__(self, cmd, **kw):
        if os.path.basename(str(cmd[0])).lower().startswith("git"):
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")
        s = step(cmd)
        self.calls.append((list(cmd), dict(kw)))
        LOG.append((s, list(cmd), dict(kw)))
        rc, out, err = 0, "RESULT ok\n", ""
        if s == "strip":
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
            fake_planes(cmd[2])
        elif s == "pcbr pair":
            rc, out, err, _ = fake_pair(cmd, self.scn)
            if err == "timeout":
                raise subprocess.TimeoutExpired(cmd, kw.get("timeout"))
        elif s == "pcbr check":
            rc, out, err, _ = fake_check(cmd, self.scn)
        elif s == "pcbr detail":
            tl = float(cmd[cmd.index("--time-limit") + 1])
            pre = cmd[cmd.index("--pre") + 1] if "--pre" in cmd else None
            self.detail.append({"board": cmd[2], "pre": pre, "only": (kw.get("env") or {}).get("PCBR_ONLY"), "env": kw.get("env")})
            _write(cmd[3], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE detail\n%sSTAT seconds_work %.3f\nSTAT open_connections 2\nOPEN 3 time\nEND\n"
                   % (fnv(cmd[2]), copper_lines(pre), 0.9 * tl))
        elif s == "pcbr opt":
            tl = float(cmd[cmd.index("--time-limit") + 1]) if "--time-limit" in cmd else 30.0
            _write(cmd[4], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE opt\n%sSTAT seconds_work %.3f\nOPEN 3 open\nEND\n"
                   % (fnv(cmd[2]), copper_lines(cmd[3]), 0.9 * tl))
        elif s == "pcbr tune":
            _write(cmd[6], "PCBR-ROUTES 1\nSOURCE %s\nSTAGE tune\n%sEND\n" % (fnv(cmd[3]), copper_lines(cmd[4])))
            _write(cmd[cmd.index("--report") + 1], "TUNE 3 S3 status=ok_untouched before=1 after=1 bumps=0 segments=0\n")
        else:
            raise RuntimeError("unexpected subprocess %r" % (cmd,))
        return subprocess.CompletedProcess(cmd, rc, stdout=out, stderr=err)


class Esc(TE.FakeRunner):
    """s1_escape.run_child stand-in (test_s1_escape's FakeRunner) writing to the shared log; records the planner's board
    (its board dir's board.pcbr) and every realiser call. mode 'none': the planner finds no array."""

    def __init__(self, cfg=None, mode=None):
        TE.FakeRunner.__init__(self, cfg or {})
        self.mode, self.boards, self.realise = mode, [], []

    def __call__(self, cmd, env, timeout, log_path):
        names = [os.path.basename(str(c)).lower() for c in cmd]
        kind = "plan" if "plan_escape.py" in names else str(cmd[1])
        LOG.append(("s1e " + kind, list(cmd), {"env": dict(env), "timeout": timeout}))
        if kind == "plan":
            i = names.index("plan_escape.py")
            with open(os.path.join(cmd[i + 2], "board.pcbr"), "rb") as f:
                self.boards.append(f.read())
            if self.mode == "none":
                S.leak_guard(cmd, env)
                with open(os.path.join(cmd[i + 3], "rows.json"), "w") as f:
                    json.dump({"summary": {}, "rows": []}, f)
                return 0, 0.01, False
        if kind == "escape":
            pre = cmd[cmd.index("--pre") + 1]
            self.realise.append({"board": cmd[2], "pre": pre, "items": items(pre)})
        return TE.FakeRunner.__call__(self, cmd, env, timeout, log_path)


def esc_cfg(drop=()):
    k = TE.synth_handover()[0]
    return {"U1": {"slots": [s for s in k["slots"] if s["ball"] not in drop], "served": k["served"], "sigma_real": 0}}


SIGN = {"n": 0, "calls": []}


def fake_signoff(wd, orig, routes_path=None, time_s=None, out=None, judge_dir=None, where="S6"):
    """signoff.signoff's parameters as at router 1b94070 (where=, no ref_cache / ref_from) and its own verdict names
    (X15.2: c2_drc_clean_pipeline, all4_pipeline, which repair_loop reads), as test_ladder at c901d20"""
    k = SIGN["n"]
    SIGN["n"] += 1
    rp = routes_path or os.path.join(wd, "opt.routes")
    SIGN["calls"].append({"routes": rp, "source": source_of(rp) if os.path.exists(rp) else None, "where": where})
    LOG.append(("signoff", [rp], {}))
    return {"board": os.path.join(wd, "out.kicad_pcb"), "unconnected": 499 - 5 * k, "c1_complete": False,
            "c2_drc_clean_pipeline": True, "c3_vias_wl": True, "c5_time": True, "all4_pipeline": False,
            "drc_route_errors": 0, "wl_exact_mm": 100.0 + k, "vias": 3, "time_s": round((time_s or 0.0) + 1.0, 2),
            "signed": os.path.basename(rp)}


MODS = ("s1_chain", "s1_escape", "s1_pairs", "s5_tune")


def run(mod, name, sample, env=None, scn=None, esc=None, wd_reuse=None, mods=None, board_id=BID):
    """run_board of `mod` with the fakes. mods: {module name: module or None (must not be imported by the run)}; default
    this branch's modules (so the patched run_child is the one used)."""
    root = wd_reuse or os.path.join(TMP, "rb", name)
    wd = os.path.join(root, "boards", board_id)
    fake = Fake(sample, scn or SCN)
    LOG.clear()
    use = {"s1_chain": S1, "s1_escape": S, "s1_pairs": D, "s5_tune": T5}
    use.update(mods or {})
    esc_mod = use.get("s1_escape") or S
    saved_env = dict(os.environ)
    saved_mods = {k: sys.modules.get(k) for k in MODS}
    real = (subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, esc_mod.run_child)
    for k in (TH, SP, SD, SE, ST, KEY, "PCBR_HUMAN_REF") + tuple(CTX):
        os.environ.pop(k, None)
    os.environ.update(env or {})
    for k, m in use.items():
        if m is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = m
    subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT = fake, _nolock, fake_signoff, False
    esc_mod.run_child = esc or Esc(esc_cfg())
    SIGN.update(n=0, calls=[])
    err, tb, row = None, None, None
    try:
        row = mod.run_board(ORIG, wd, board_id=board_id, pcbr=PCBR_FAKE, threads=4, ingest=P.INGEST)
    except Exception as e:  # noqa: BLE001
        err, tb = repr(e), traceback.format_exc()
    finally:
        imported = {k: (use.get(k) is None and k in sys.modules) for k in MODS}
        subprocess.run, mod.kicad_lock, SG.signoff, mod.S3_ADAPT, esc_mod.run_child = real
        for k, m in saved_mods.items():
            if m is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = m
        os.environ.clear()
        os.environ.update(saved_env)
    rd = lambda n: json.load(open(os.path.join(wd, n), encoding="utf-8")) if os.path.exists(os.path.join(wd, n)) else None  # noqa: E731
    jd = os.path.join(root, "judge", board_id)
    ls = lambda d: sorted(os.listdir(d)) if os.path.isdir(d) else None  # noqa: E731
    return {"row": row, "err": err, "tb": tb, "stages": rd("stages.json"), "pipe": rd("pipeline.json"), "rowfile": rd("row.json"),
            "calls": fake.calls, "detail": fake.detail, "log": list(LOG), "sign": list(SIGN["calls"]), "imported": imported,
            "root": root, "wd": wd, "jd": jd, "ls_wd": ls(wd), "ls_jd": ls(jd), "esc": esc}


CID_KEYS = ("call_id", "PCBR_KICAD_STEP_CHILD")
_HEX32 = re.compile(r"[0-9a-f]{32}")


def cid_tags(R):
    """Router 1b94070: every S0 / S0j KiCad step has a fresh call_id (kicad_step.new_call_id, a uuid4: 32 hex digits) on
    its record and, as PCBR_KICAD_STEP_CHILD, in its program's env. A run's ids are named CID1, CID2, ... in order of
    first appearance (the calls' env, then stages.json, pipeline.json, row.json, the row), as test_ladder at c901d20."""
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


def norm(x, tags, hexsig=False):
    if isinstance(x, dict):
        out = {}
        for k, v in x.items():
            if k in ("s", "t", "seconds") or k.endswith("_s"):
                continue
            if k == "sig" and isinstance(v, str):
                v = ("|" + v.split("|", 1)[1]) if "|" in v else ""
                if hexsig:
                    v = re.sub(r"=[0-9a-f]{16}", "=*", v)
                out[k] = v
            else:
                out[k] = norm(v, tags, hexsig)
        return out
    if isinstance(x, (list, tuple)):
        return [norm(v, tags, hexsig) for v in x]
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


RECORDS_FILE = "kicad_records.jsonl"


def records_view(path, root):
    """Router 1b94070's <wd>\\kicad_records.jsonl (kicad_step's records file: a line per attempt start / end and per step
    record, the same S0 / S0j steps the row's kicad_steps carry) as compared: every line as JSON, its call_ids named CID1,
    CID2, ... in order of first appearance in the file, the run's root named ROOT, wall times out (norm). Look tag 2."""
    lines = [json.loads(x) for x in open(path, encoding="utf-8") if x.strip()]
    seen = []

    def walk(x):
        if isinstance(x, dict):
            for k, v in x.items():
                if k in CID_KEYS and isinstance(v, str) and _HEX32.fullmatch(v):
                    if v not in seen:
                        seen.append(v)
                else:
                    walk(v)
        elif isinstance(x, list):
            for v in x:
                walk(v)
    walk(lines)
    tags = [(root, "ROOT")] + [(v, "CID%d" % (i + 1)) for i, v in enumerate(seen)]
    return json.dumps(norm(lines, tags), sort_keys=True).encode("utf-8")


def file_bytes(wd):
    out = {}
    root = os.path.dirname(os.path.dirname(os.path.abspath(wd)))
    for dp, _, fs in os.walk(wd):
        for f in fs:
            if f.endswith(".json") or f.endswith(".log") or f.endswith(".pkl"):
                continue   # JSON compared as JSON (timings aside); logs carry wall times and run paths
            fp = os.path.join(dp, f)
            out[os.path.relpath(fp, wd)] = records_view(fp, root) if f == RECORDS_FILE else open(fp, "rb").read()
    return out


def env_keys_out(x, names):
    if isinstance(x, dict):
        return {k: ([n for n in v if n not in names] if k == "env_keys" and isinstance(v, list) else env_keys_out(v, names))
                for k, v in x.items()}
    if isinstance(x, list):
        return [env_keys_out(v, names) for v in x]
    return x


def diffs(Ra, Rb, drop_env=(), drop_meta=(), drop_stages=(), drop_row=(), hexsig=False, full_sigs=True):
    tags = [(Ra["root"], "ROOT"), (Rb["root"], "ROOT")]
    tags += cid_tags(Ra) + cid_tags(Rb)   # router 1b94070's call_ids, named per run (uuid4s: no clash between runs)
    out = []
    Ra, Rb = dict(Ra), dict(Rb)
    for R in (Ra, Rb):
        R["pipe"] = {k: v for k, v in (R["pipe"] or {}).items() if k not in drop_meta}
        if R["pipe"].get("stages"):
            R["pipe"]["stages"] = {k: v for k, v in R["pipe"]["stages"].items() if k not in drop_stages}
        R["stages"] = {k: v for k, v in (R["stages"] or {}).items() if k not in drop_stages}
        for key in ("rowfile", "row"):
            if R[key]:
                R[key] = {k: v for k, v in R[key].items() if k not in drop_row}
                for f in ("pipeline", "stage_s"):
                    if isinstance(R[key].get(f), dict):
                        R[key][f] = {k: v for k, v in R[key][f].items() if k not in drop_stages}
    ca = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Ra["calls"]], tags)
    cb = norm([[c, {k: v for k, v in kw.items() if k != "env"}] for c, kw in Rb["calls"]], tags)
    if ca != cb:
        out.append("calls %s" % first_diff(ca, cb))
    ea = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Ra["calls"]], tags)
    eb = norm([{k: v for k, v in (kw.get("env") or {}).items() if k not in drop_env} for _, kw in Rb["calls"]], tags)
    if ea != eb:
        out.append("env %s" % first_diff(ea, eb))
    for k in ("err", "stages", "pipe", "rowfile", "row", "ls_wd", "ls_jd"):
        a_, b_ = json.loads(json.dumps(norm(Ra[k], tags, hexsig))), json.loads(json.dumps(norm(Rb[k], tags, hexsig)))
        if drop_env:   # the S1e record's child env key names (P14) list the dropped keys too
            a_, b_ = env_keys_out(a_, drop_env), env_keys_out(b_, drop_env)
        if json.dumps(a_, sort_keys=True) != json.dumps(b_, sort_keys=True):
            out.append("%s %s" % (k, first_diff(a_, b_)))
    fa, fb = file_bytes(Ra["wd"]), file_bytes(Rb["wd"])
    if fa != fb:
        out.append("work-dir bytes %s" % sorted(k for k in set(fa) | set(fb) if fa.get(k) != fb.get(k))[:4])
    if full_sigs:
        sa = {k: v.get("sig") for k, v in (Ra["stages"] or {}).items()}
        sb = {k: v.get("sig") for k, v in (Rb["stages"] or {}).items()}
        if sa != sb:
            out.append("sigs %s" % first_diff(sa, sb))
    return out


def drop(*Rs):
    for R in Rs:
        testkeep.rmtree(R["root"], ignore_errors=True)


calls_of = lambda R, verb: [(c, kw) for c, kw in R["calls"] if step(c) == verb]  # noqa: E731
idx = lambda steps, pred: next((i for i, s in enumerate(steps) if pred(s)), None)  # noqa: E731

ALL = {TH: "1", SP: "1", SD: "1", SE: "1", ST: "1", KEY: PACK, "PCBR_HUMAN_REF": "1"}
ALL.update(CTX)
ARM_A = {TH: "1", SP: "1", SE: "1", KEY: PACK}
ARM_A.update(CTX)

# 8a. --dru only under the switch
strip_tail = lambda R: [c[5:] for c, _ in calls_of(R, "strip")]  # noqa: E731
Ron = run(P, "dru_on", BOARD, env={SD: "1", KEY: PACK, TH: "1"})
spec_dru_p = os.path.join(PACK, SLUG, "spec.kicad_dru")
s0sig = ((Ron["stages"] or {}).get("S0") or {}).get("sig", "")
check("8. --dru: with the switch and the key, S0's strip gets `--dru <key>\\%s\\spec.kicad_dru`; S0's signature ends "
      "|s1d=<sha256[:16]>|L0; meta s1d_dru names the file" % SLUG,
      strip_tail(Ron) == [["--dru", spec_dru_p]] and s0sig.endswith("|s1d=%s|L0" % D.sha_file(spec_dru_p)[:16])
      and (Ron["pipe"] or {}).get("s1d_dru", {}).get("path") == spec_dru_p and "--dru" not in calls_of(Ron, "one")[0][0],
      (strip_tail(Ron), s0sig))
bad8 = []
for v in (None, "0", "true", "", "2"):
    Rv = run(P, "dru_v", BOARD, env=dict({KEY: PACK, TH: "1"}, **({SD: v} if v is not None else {})), mods={"s1_pairs": None})
    if strip_tail(Rv) != [[]] or Rv["imported"]["s1_pairs"] or "|s1d=" in str((Rv["stages"] or {}).get("S0", {}).get("sig")):
        bad8.append((v, strip_tail(Rv), Rv["imported"]))
    drop(Rv)
Rk = run(P, "dru_nokey", BOARD, env={SD: "1", TH: "1"})
check("8. --dru: never without the switch (unset, '0', 'true', '', '2': no --dru, no |s1d token, s1_pairs not imported), "
      "nor with the switch and no key (S1d records why: no key)",
      not bad8 and strip_tail(Rk) == [[]] and ((Rk["stages"] or {}).get("S1d") or {}).get("ran") is False
      and "no key" in str(((Rk["stages"] or {}).get("S1d") or {}).get("why")), (bad8, strip_tail(Rk)))
drop(Ron)

# 8b. all on
R = run(P, "on", BOARD, env=ALL, esc=Esc(esc_cfg(drop=(0, 1))))
wd = R["wd"]
st = R["stages"] or {}
sd_ = st.get("S1d") or {}
check("8. all on: run_board ends without an error", R["err"] is None and not (R["rowfile"] or {}).get("error"),
      R["tb"] or (R["rowfile"] or {}).get("error"))
steps = [s for s, _, _ in R["log"]]
order = [idx(steps, lambda s: s == "pcbr opt"), idx(steps, lambda s: s == "planner"), idx(steps, lambda s: s == "pcbr pair"),
         idx(steps, lambda s: s.startswith("s1e ")), idx(steps, lambda s: s == "pcbr detail"),
         idx([s if (s != "pcbr opt" or os.path.dirname(R["log"][k][1][2]) == wd) else "-" for k, s in enumerate(steps)],
             lambda s: s == "pcbr opt"),
         idx(steps, lambda s: s == "pcbr tune"), idx(steps, lambda s: s == "signoff")]
s0h_ok = order[0] is not None and os.path.normcase(os.path.dirname(R["log"][order[0]][1][2])) == os.path.normcase(R["jd"])
check("8. all on, order: S0h -> S1p (planner) -> S1d (baseline check, pcbr pair, 2 check rounds) -> S1e (plan, escape, "
      "check-base, check) -> S3 -> S5 -> S5t -> sign-off",
      None not in order and s0h_ok and order == sorted(order)
      and [s for s in steps if s == "pcbr check"] == ["pcbr check"] * 3
      and steps[order[2] - 1] == "pcbr check" and os.path.basename(R["log"][order[2] - 1][1][3]) == D.BASE_ROUTES
      and order[1] < order[2] - 1
      and steps[order[2] + 1:order[2] + 3] == ["pcbr check", "pcbr check"] and order[3] == order[2] + 3, steps)
check("8. S1d record: ok, kept 2 (S1/S2, USB), in stages.json, pipeline.json (stages and meta s1d), the row's pipeline and "
      "stage_s; its seconds in the board's time",
      sd_.get("ok") is True and sd_.get("kept") == 2 and sd_.get("kept_nets") == [1, 2, 10, 11]
      and "S1d" in ((R["pipe"] or {}).get("stages") or {}) and (R["pipe"] or {}).get("s1d", {}).get("spec_pairs") == 5
      and ((R["rowfile"] or {}).get("pipeline") or {}).get("S1d", {}).get("kept") == 2
      and "S1d" in ((R["rowfile"] or {}).get("stage_s") or {})
      and abs(((R["rowfile"] or {}).get("time_s") or 0) - round(sum((st.get(k) or {}).get("s", 0) for k in ("S0", "S1p", "S1d", "S1e", "S3", "S5", "S5t")) + 1.0, 2)) <= 0.03,
      {k: sd_.get(k) for k in ("ok", "kept", "why", "fallback")})
pp = calls_of(R, "pcbr pair")
check("8. S1d's pcbr pair: through the pipeline's runner, on board.pcbr with S1p's planes.routes; its env has PCBR_PAIR_ESC=ball, "
      "PCBR_PAIR_CLOSE=post and PCBR_PAIR_ESC_XSITE=1, no PCBR_HUMAN_REF (which S3's env still has) and no key",
      len(pp) == 1 and pp[0][0][2:4] == [os.path.join(wd, "board.pcbr"), os.path.join(wd, "planes.routes")]
      and pp[0][1]["env"].get("PCBR_PAIR_ESC") == "ball" and pp[0][1]["env"].get("PCBR_PAIR_CLOSE") == "post"
      and pp[0][1]["env"].get("PCBR_PAIR_ESC_XSITE") == "1" and "PCBR_HUMAN_REF" not in pp[0][1]["env"]
      and KEY not in pp[0][1]["env"] and R["detail"] and R["detail"][0]["env"].get("PCBR_HUMAN_REF") == "1"
      and any(e.get("cmd", [None, None])[1] == "pair" for e in (R["pipe"] or {}).get("log", [])), [c for c, _ in pp[:1]])
esc = R["esc"]
copy_on = os.path.join(wd, "s1d", D.PLANNER)
check("8. hand-over to S1e: the planner's board dir held s1d\\planner_board.pcbr (balls 0 / 1 net 0, keep-outs), not the real "
      "board; the realiser ran on the real board.pcbr with --pre = pre_s1d.routes (planes + kept pairs)",
      len(esc.boards) == 1 and os.path.exists(copy_on) and esc.boards[0] == open(copy_on, "rb").read()
      and esc.boards[0] != open(os.path.join(wd, "board.pcbr"), "rb").read()
      and len(esc.realise) == 1 and esc.realise[0]["board"] == os.path.join(wd, "board.pcbr")
      and esc.realise[0]["items"] == items(os.path.join(wd, "s1d", D.PRE))
      and ((st.get("S1e") or {}).get("ok") and (st.get("S1e") or {}).get("kept") == 1),
      (len(esc.boards), esc.realise[:1]))
ej = json.load(open(os.path.join(wd, "s1e", "escfirst.json"), encoding="utf-8"))
pre_s3 = os.path.join(wd, "s1e", "pre_s3.routes")
d3 = R["detail"]
only_s3 = S.read_only(d3[0]["only"]) if d3 and d3[0]["only"] else {}
s1p_l = S.read_only(os.path.join(wd, "s3.only.txt"))
s1e_l = S.read_only(ej["files"]["only_file"]) if ej["files"].get("only_file") else None
check("8. S3: one run on the S1e copy with --pre pre_s3.routes = planes + kept pairs + kept escapes (S1d's pre first), "
      "PCBR_ONLY = s1d\\s1d_s3.only.txt = S1e's list (its edits on S1p's own list) with S1d's edit: no line for nets 1, 2, "
      "10, 11; = c7a4213's list (S1e's edits on s1d.only.txt); S1e's record names the planner copy",
      len(d3) == 1 and os.path.basename(d3[0]["board"]) == "board_s3.pcbr" and d3[0]["pre"] == pre_s3
      and items(pre_s3) == items(os.path.join(wd, "s1d", D.PRE)) + items(ej["files"]["kept_routes"])
      and d3[0]["only"] == os.path.join(wd, "s1d", D.S3_ONLY) and s1e_l == S.apply_only_edits(s1p_l, ej["only_edits"])[0]
      and only_s3 == {n: v for n, v in s1e_l.items() if n not in (1, 2, 10, 11)} and 3 in only_s3
      and only_s3 == s1d_first(wd, ej["only_edits"])
      and (ej["record"].get("planner_board") or {}).get("file") == D.PLANNER, ([{k: v for k, v in x.items() if k != "env"} for x in d3], sorted(only_s3)))
inv_ = ej["record"].get("invariant") or {}
so_ = sd_.get("s3_only") or {}
check("8. (o1) S1e on arm A's inputs: its invariant ran on S1p's own list and S1p's planes.json (next to s3.only.txt, as "
      "arm A); no planes.json in s1d; the S1d record names the list S3 got (base s1e, its sha256) and edit_overlap []",
      inv_.get("checked") is True and not inv_.get("violations") and inv_.get("action") == "holds"
      and inv_.get("planes_json") == os.path.join(wd, "planes.json") and not os.path.exists(os.path.join(wd, "s1d", "planes.json"))
      and so_.get("base") == "s1e" and so_.get("file") == os.path.join("s1d", D.S3_ONLY) and sd_.get("edit_overlap") == []
      and so_.get("sha256") == D.sha_file(os.path.join(wd, "s1d", D.S3_ONLY)), (inv_, so_))
check("8. (o1) commutation: the kept pair S1/S2 has its balls (0, 1) in U1, the array S1e kept; S1e made no edit on nets 1, "
      "2 (their balls are net 0 on the planner copy), and S1e's edits then S1d's = S1d's then S1e's",
      not any(e[0] in (1, 2, 10, 11) for e in ej["only_edits"]["replace"] + ej["only_edits"]["drop"])
      and (sd_.get("hand_over") or {}).get("arrays_touched") == ["U1"] and (sd_.get("hand_over") or {}).get("balls_removed") == 2
      and [a["ref"] for a in ej["record"]["per_array"] if a["kept"]] == ["U1"]
      and only_s3 == s1d_first(wd, ej["only_edits"]), ej["only_edits"])
check("8. kept pair copper reaches S3's and S5's output whole (row s1d_kept_missing {s3: 0, s5: 0}); the sign-off reads the "
      "real board's hash",
      (R["rowfile"] or {}).get("s1d_kept_missing") == {"s3": 0, "s5": 0}
      and all(s["source"] == fnv(os.path.join(wd, "board.pcbr")) for s in R["sign"]), (R["rowfile"] or {}).get("s1d_kept_missing"))
sig = {k: (v or {}).get("sig", "") for k, v in st.items()}
hx = r"[0-9a-f]{16}"
check("8. signatures: S0 |s1d=<spec sha>|L0; S1d |s1d=copy|penv=<12>|s1p=<16>|L0; S1e |s1e|s1p=..|s1d=..|L0 (S1d's "
      "outputs, its pre file included: other S1d copper -> S1e runs again); S3 |hard|s1p=..|s1d=..|s1e=..|s1d3=<sha256[:16] "
      "of the list S3 reads>|L0",
      re.search(r"\|s1d=%s\|L0$" % hx, sig.get("S0", "")) is not None
      and re.search(r"\|s1d=copy\|penv=[0-9a-f]{12}\|s1p=%s\|L0$" % hx, sig.get("S1d", "")) is not None
      and re.search(r"\|s1e\|s1p=%s\|s1d=%s\|L0$" % (hx, hx), sig.get("S1e", "")) is not None
      and re.search(r"\|hard\|s1p=%s\|s1d=%s\|s1e=%s\|s1d3=%s\|L0$" % (hx, hx, hx, so_.get("sha256", "x")[:16]),
                    sig.get("S3", "")) is not None
      and os.path.join(wd, "s1d", D.PRE) in D.outputs(wd), sig)
check("8. S5t ran after S5 on the same board (its own record: not kept, the fake tuner changed nothing)",
      (st.get("S5t") or {}).get("ran") is True and (st.get("S5t") or {}).get("kept") is False,
      {k: v for k, v in (st.get("S5t") or {}).items() if k not in ("children",)})

# 8c. resume, context flip, switch flip
R2 = run(P, "on", BOARD, env=ALL, esc=Esc(esc_cfg(drop=(0, 1))), wd_reuse=R["root"])
check("8. resume (all on, same work dir): no subprocess call, no S1e child; S1d's record as before (ok, kept 2)",
      R2["err"] is None and not R2["calls"] and not [s for s, _, _ in R2["log"] if s != "signoff"]
      and (R2["stages"].get("S1d") or {}).get("kept") == 2 and R2["stages"]["S1d"]["sig"] == R["stages"]["S1d"]["sig"]
      and (R2["rowfile"] or {}).get("s1d_kept_missing") == {"s3": 0, "s5": 0}, [s for s, _, _ in R2["log"]][:6])
R3 = run(P, "on", BOARD, env=dict(ALL, PCBR_PAIR_CLOSE="0"), esc=Esc(esc_cfg(drop=(0, 1))), wd_reuse=R["root"])
s3_ = [s for s, _, _ in R3["log"]]
check("8. another pair context (PCBR_PAIR_CLOSE changed): S0 and S1p fresh, S1d runs again (penv token), then S1e and S3",
      "strip" not in s3_ and "planner" not in s3_ and "pcbr pair" in s3_ and "pcbr detail" in s3_
      and (R3["stages"]["S1d"]["sig"] != R["stages"]["S1d"]["sig"]), s3_)
R4 = run(P, "on", BOARD, env={k: v for k, v in ALL.items() if k != SD}, esc=Esc(esc_cfg()), wd_reuse=R["root"],
         mods={"s1_pairs": None})
s4_ = [s for s, _, _ in R4["log"]]
d4 = R4["detail"]
check("8. switch flipped off in that work dir: S0 runs again without --dru, no pcbr pair, S1e's planner gets the real board, "
      "S3's --pre is S1e's on planes.routes (no pair copper); s1_pairs not imported; the row carries nothing of the old S1d "
      "record (pipeline, stage_s, s1d_kept_missing), as S1e's code check 乙-2 rule",
      R4["err"] is None and strip_tail(R4) == [[]] and "pcbr pair" not in s4_ and d4
      and not (items(os.path.join(R4["wd"], "s1d", D.KEPT)) & items(d4[0]["pre"])) and "|s1d" not in R4["stages"]["S3"]["sig"]
      and R4["esc"].boards == [open(os.path.join(R4["wd"], "board.pcbr"), "rb").read()]
      and not R4["imported"]["s1_pairs"] and "s1d_kept_missing" not in (R4["rowfile"] or {})
      and "S1d" not in ((R4["rowfile"] or {}).get("pipeline") or {}) and "S1d" not in ((R4["rowfile"] or {}).get("stage_s") or {}),
      (s4_, [{k: v for k, v in x.items() if k != "env"} for x in d4[:1]], R4["imported"], R4["err"]))
drop(R)
# 8d. refused key ends the board
Rr = run(P, "refused", BOARD, env=dict(ALL, **{KEY: keyc}), esc=Esc(esc_cfg()))
check("8. RA (c): a key under a constraints folder ends the board: row error 'S1d refused', no pcbr pair, no S3, no sign-off; "
      "S0 had no --dru",
      Rr["err"] is None and "S1d refused" in ((Rr["rowfile"] or {}).get("error") or "") and not calls_of(Rr, "pcbr pair")
      and not calls_of(Rr, "pcbr detail") and not Rr["sign"] and strip_tail(Rr) == [[]], (Rr["rowfile"] or {}).get("error"))
drop(Rr, Rk)
# 8e. S1d on with no key: as the switch-off arm (the stage record and meta aside)
Ra_ = run(P, "nokey_a", BOARD, env={k: v for k, v in ALL.items() if k not in (SD, KEY)}, esc=Esc(esc_cfg()))
Rb_ = run(P, "nokey_b", BOARD, env={k: v for k, v in ALL.items() if k != KEY}, esc=Esc(esc_cfg()))
d8e = diffs(Ra_, Rb_, drop_env=(SD,), drop_meta=("s1d", "s1d_dru"), drop_stages=("S1d", "S5t"), hexsig=True, full_sigs=False)
check("8. switch on without the key: every call, env, stage, row and file as the switch-off arm (S1d's own record aside)",
      not d8e and (Rb_["stages"]["S1d"] or {}).get("ran") is False, d8e)
drop(Ra_, Rb_)
# 8f. 乙-1 through the pipeline: a stage error in S1d (a malformed PAIR line) -> the board goes on as with the switch off
Re_ = run(P, "stage_err", BOARD, env=ALL, scn=dict(SCN, bad_pair_line=True), esc=Esc(esc_cfg()))
se_ = (Re_["stages"] or {}).get("S1d") or {}
de_ = Re_["detail"]
check("8. 乙-1 a stage error in S1d (malformed PAIR line): no row error, the board goes on; S1d's record ok False 'stage "
      "error'; S1e's planner gets the real board; S3's --pre and ONLY carry nothing of S1d; the sign-off runs",
      Re_["err"] is None and not (Re_["rowfile"] or {}).get("error") and se_.get("ok") is False
      and str(se_.get("why", "")).startswith("stage error: ") and Re_["esc"].boards == [open(os.path.join(Re_["wd"], "board.pcbr"), "rb").read()]
      and de_ and all("s1d" not in (x["pre"] or "") and "s1d" not in (x["only"] or "") for x in de_) and Re_["sign"]
      and "|s1d=" not in (Re_["stages"].get("S3") or {}).get("sig", ""),
      (Re_["err"], se_.get("why"), [{k: v for k, v in x.items() if k != "env"} for x in de_[:1]]))
drop(Re_)

# 8g. (o1) S1p absent: S1d keeps its pairs, S1e keeps U1 and serves plane (GND) balls. S1e gets no list (as arm A), so
# no invariant runs and nothing falls back; S3's list = S1e's hand-over (its edits on the full list) with S1d's edit.
NO_SP = {k: v for k, v in ALL.items() if k != SP}
Rg = run(P, "nos1p", BOARD, env=NO_SP, esc=Esc(esc_cfg(drop=(0, 1))))
Rga = run(P, "nos1p_a", BOARD, env={k: v for k, v in ARM_A.items() if k != SP}, esc=Esc(esc_cfg()), mods={"s1_pairs": None})
wg = Rg["wd"]
sg_d, sg_e = (Rg["stages"] or {}).get("S1d") or {}, (Rg["stages"] or {}).get("S1e") or {}
sga_e = (Rga["stages"] or {}).get("S1e") or {}
ejg = json.load(open(os.path.join(wg, "s1e", "escfirst.json"), encoding="utf-8")) if os.path.exists(os.path.join(wg, "s1e", "escfirst.json")) else {}
full_g = S.only_full(S.scan_board(os.path.join(wg, "board.pcbr")))
s1e_g = S.read_only(ejg["files"]["only_file"]) if (ejg.get("files") or {}).get("only_file") else None
dg = Rg["detail"]
fin_g = S.read_only(dg[0]["only"]) if dg and dg[0]["only"] else None
check("8. (o1) S1p absent, S1d keeps 2, S1e keeps U1 with GND balls served: no invariant (S1e got no list, as arm A's S1e "
      "with S1p absent), no fallback; S3 reads s1d\\s1d_s3.only.txt = S1e's hand-over (its edits on the full list) with "
      "nets 1, 2, 10, 11 out",
      Rg["err"] is None and sg_d.get("kept") == 2 and sg_e.get("ok") and sg_e.get("kept") == 1 and sg_e.get("fallback") is None
      and "invariant" not in sg_e and (ejg.get("record") or {}).get("invariant") is None
      and any(e[0] == 9 for e in (ejg.get("only_edits") or {}).get("drop", []))
      and s1e_g is not None and s1e_g == S.apply_only_edits(full_g, ejg["only_edits"])[0]
      and bool(dg) and dg[0]["only"] == os.path.join(wg, "s1d", D.S3_ONLY)
      and fin_g == {n: v for n, v in s1e_g.items() if n not in (1, 2, 10, 11)}
      and (sg_d.get("s3_only") or {}).get("base") == "s1e" and sg_d.get("edit_overlap") == [],
      (Rg["tb"], {k: sg_e.get(k) for k in ("ok", "kept", "fallback", "fallback_reason")}, sg_d.get("s3_only")))
check("8. (o1) the same board in arm A's context with S1p absent: S1e ok, kept 1, no invariant, no fallback, its GND drops "
      "applied: S1e acts as in arm B, S1d's kept copper aside",
      Rga["err"] is None and sga_e.get("ok") and sga_e.get("kept") == 1 and sga_e.get("fallback") is None and "invariant" not in sga_e,
      {k: sga_e.get(k) for k in ("ok", "kept", "fallback")})
drop(Rg, Rga)

# 8h. (o1) + ladder a1454a9's per-net restore: S1p leaves J1.9 and R1.1 unconnected, so it lists GND whole; S1e's served
# drops would leave GND with no verified anchor, so S1e gives GND its step-2 line back; S1d's edit then goes on that list.
PLANES_RESID[:] = ["J1.9", "R1.1"]
try:
    Rh_ = run(P, "restore", BOARD, env=ALL, esc=Esc(esc_cfg(drop=(0, 1))))
finally:
    PLANES_RESID[:] = []
wh = Rh_["wd"]
sh_d, sh_e = (Rh_["stages"] or {}).get("S1d") or {}, (Rh_["stages"] or {}).get("S1e") or {}
ejh = json.load(open(os.path.join(wh, "s1e", "escfirst.json"), encoding="utf-8")) if os.path.exists(os.path.join(wh, "s1e", "escfirst.json")) else {}
s1p_h = S.read_only(os.path.join(wh, "s3.only.txt"))
s1e_h = S.read_only(ejh["files"]["only_file"]) if (ejh.get("files") or {}).get("only_file") else None
dh = Rh_["detail"]
fin_h = S.read_only(dh[0]["only"]) if dh and dh[0]["only"] else None
bh = pcbr_io.read_board(os.path.join(wh, "board.pcbr"))
gnd_h = [i for i, p in enumerate(bh["pads"]) if p["net"] == 9]
check("8. (o1) a zone net restored in S1e plus kept pairs in S1d: S1e ok, kept 1, restored [GND anchor], no fallback, its "
      "invariant on S1p's own list and planes.json; S3's list = the restored list (GND = S1p's whole line, the other nets "
      "with S1e's applied edits) with S1d's edit (nets 1, 2, 10, 11 out)",
      Rh_["err"] is None and sh_d.get("kept") == 2 and sh_e.get("ok") and sh_e.get("kept") == 1 and sh_e.get("fallback") is None
      and [(x["net"], x["case"]) for x in sh_e.get("restored") or []] == [(9, "anchor")] and sh_e.get("invariant_restored") == 1
      and (sh_e.get("invariant") or {}).get("planes_json") == os.path.join(wh, "planes.json")
      and s1p_h.get(9) == gnd_h and s1e_h is not None and s1e_h.get(9) == gnd_h
      and s1e_h == S.apply_only_edits(s1p_h, ejh["only_edits"])[0]
      and fin_h == {n: v for n, v in s1e_h.items() if n not in (1, 2, 10, 11)} and fin_h.get(9) == s1p_h[9]
      and fin_h == s1d_first(wh, ejh["only_edits"]) and sh_d.get("edit_overlap") == [],
      (Rh_["tb"], {k: sh_e.get(k) for k in ("ok", "kept", "fallback", "restored", "invariant_restored")}, sorted(fin_h or {})))
drop(Rh_)

# 8i. (o1) S1e edits a kept pair net (the fake realiser also slots S1's and S2's balls 0 / 1, which the planner copy hides
# from the planner): edit_overlap [1, 2] in the S1d record; the list S3 reads is the same in either edit order
Ri_ = run(P, "overlap", BOARD, env=ALL, esc=Esc(esc_cfg()))
si_d = (Ri_["stages"] or {}).get("S1d") or {}
wi = Ri_["wd"]
eji = json.load(open(os.path.join(wi, "s1e", "escfirst.json"), encoding="utf-8")) if os.path.exists(os.path.join(wi, "s1e", "escfirst.json")) else {}
di = Ri_["detail"]
fin_i = S.read_only(di[0]["only"]) if di and di[0]["only"] else None
check("8. (o1) S1e's edits touch kept nets 1 and 2: edit_overlap [1, 2] in the S1d record (stages.json and the row), "
      "reported; S3's list (no line for 1, 2, 10, 11) = c7a4213's order (S1d's edit first, then S1e's)",
      Ri_["err"] is None and si_d.get("edit_overlap") == [1, 2]
      and ((Ri_["rowfile"] or {}).get("pipeline") or {}).get("S1d", {}).get("edit_overlap") == [1, 2]
      and fin_i is not None and not set(fin_i) & {1, 2, 10, 11} and fin_i == s1d_first(wi, eji["only_edits"]),
      (Ri_["tb"], si_d.get("edit_overlap"), si_d.get("s3_only")))
drop(Ri_)

# ================================================================ 9. off identity
old = SM = None
if OLD:
    old = load("pipeline_m", os.path.join(OLD, "pipeline.py"))
    old.HERE, old.INGEST, old.HARNESS = P.HERE, P.INGEST, P.HARNESS
    SM = load("s1_escape_m", os.path.join(OLD, "s1_escape.py"))
    SM.HERE, SM.PLANNER = S.HERE, S.PLANNER
SETS = {
    "HT35": os.path.join(DATA, "ht35_s0_e8afcb3", "boards", "*", "board.pcbr"),
    "PWM36": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pwm36_9c73490_T2R_off", "boards", "*", "board.pcbr"),
    "PW679": os.path.join(DATA, "t2r_full_boards_pull_1116", "x", "pw679_9c73490_T2R_off", "boards", "*", "board.pcbr"),
}
samples = [{"set": s, "id": os.path.basename(os.path.dirname(p_)), "path": p_} for s, pat in SETS.items() for p_ in sorted(glob.glob(pat))]
for r_ in samples:
    r_["pads"], r_["layers"] = P._count_pads(r_["path"])
    r_["arrays"] = P._array_regions(r_["path"])
if old is not None and samples:
    ht = [r_ for r_ in samples if r_["set"] == "HT35"]
    pw = [r_ for r_ in samples if r_["set"] == "PW679"]
    sel = ht + [r_ for r_ in samples if r_["set"] == "PWM36"] + [r_ for r_ in pw if r_["arrays"] or r_["pads"] > 1656] \
        + [r_ for r_ in pw if not (r_["arrays"] or r_["pads"] > 1656)][::25]
    if QUICK:
        sel = [r_ for r_ in ht if r_["id"][:3] in ("H24", "H37", "H40")] + [r_ for r_ in samples if r_["set"] == "PWM36"][:2] + pw[:2]
    print("     9. run_board %s vs this file on %d stored S0 outputs" % (BASE, len(sel)), flush=True)
    none = {"s1_pairs": None, "s1_chain": None, "s1_escape": None, "s5_tune": None}
    bad9, bad9b, bad9c, imp9, n9c = [], [], [], [], 0
    for i, r_ in enumerate(sel):
        bid = r_["id"]
        Ro = run(old, "o%03d" % i, r_["path"], mods=none, board_id=bid)
        Rn = run(P, "n%03d" % i, r_["path"], mods=none, board_id=bid)
        d = diffs(Ro, Rn)
        if d or Ro["err"]:
            bad9.append((r_["set"], bid, d, Ro["err"]))
        if any(Rn["imported"].values()):
            imp9.append((bid, Rn["imported"]))
        if i % 3 == 0:
            for v in ("0", "true", "", "2"):
                Rv = run(P, "v%03d" % i, r_["path"], env={SD: v, KEY: PACK}, mods=none, board_id=bid)
                d = diffs(Ro, Rv, drop_env=(SD, KEY))
                if d or any(Rv["imported"].values()):
                    bad9b.append((bid, v, d, Rv["imported"]))
                drop(Rv)
        if r_["set"] == "HT35" and (i % 2 == 0 or QUICK):   # the hard tier, key and pair context set, the switch unset
            env_h = dict({TH: "1", KEY: PACK}, **CTX)
            Rh0 = run(old, "ho%03d" % i, r_["path"], env=env_h, mods=none, board_id=bid)
            Rh1 = run(P, "hn%03d" % i, r_["path"], env=env_h, mods=none, board_id=bid)
            d = diffs(Rh0, Rh1)
            if d or Rh0["err"] or any(Rh1["imported"].values()):
                bad9c.append((bid, d, Rh0["err"]))
            n9c += 1
            drop(Rh0, Rh1)
        drop(Ro, Rn)
        if (i + 1) % 20 == 0:
            print("     ... %d boards, %.0f s" % (i + 1, time.time() - T0), flush=True)
    check("9. off (PCBR_S1D unset): run_board = %s's on %d stored S0 outputs (calls, argv, env, stages + full signatures, "
          "pipeline.json, row.json, work-dir bytes)" % (BASE, len(sel)), not bad9, bad9[:3])
    check("9. off: s1_pairs (and the ladder / tune stages) never imported", not imp9, imp9[:3])
    check("9. PCBR_S1D '0', 'true', '', '2' with the key set: the same, env aside (%d boards x 4)" % len(range(0, len(sel), 3)),
          not bad9b, bad9b[:3])
    check("9. the hard tier with the key and PCBR_PAIR_CLOSE / XSITE set, the switch unset: = %s on %d HT boards" % (BASE, n9c),
          not bad9c, bad9c[:3])
    summary["off_identity"] = {"boards": len(sel), "bad": len(bad9), "bad_values": len(bad9b), "hard_boards": n9c, "bad_hard": len(bad9c)}
    # arm A's context: the ladder switches on, the key and the pair context set, PCBR_S1D unset
    bad9d = []
    arm_samples = [("syn", BOARD, Esc(esc_cfg()), Esc(esc_cfg()))]
    arm_samples += [(r_["id"], r_["path"], Esc(mode="none"), Esc(mode="none")) for r_ in ht if r_["id"][:3] in ("H24", "H21", "H32")]
    for nm, smp, eo, en in arm_samples:
        bid = BID if nm == "syn" else nm
        Ro = run(old, "ao_" + nm, smp, env=ARM_A, esc=eo, mods={"s1_escape": SM, "s1_pairs": None}, board_id=bid)
        Rn = run(P, "an_" + nm, smp, env=ARM_A, esc=en, mods={"s1_pairs": None}, board_id=bid)
        d = diffs(Ro, Rn, hexsig=True, full_sigs=False)
        if d or Ro["err"] or Rn["imported"]["s1_pairs"] or eo.boards != en.boards:
            bad9d.append((nm, d, Ro["err"], Rn["imported"]))
        drop(Ro, Rn)
    check("9. arm A's context (PCBR_TIER_HARD, PCBR_S1P, PCBR_S1E, the key, PCBR_PAIR_CLOSE=post, PCBR_PAIR_ESC_XSITE=1; "
          "PCBR_S1D unset) = %s with its own s1_escape.py, on the synthetic board and %d HT boards: calls, env, stages, "
          "pipeline.json, row, work-dir bytes, the planner's board; s1_pairs not imported" % (BASE, len(arm_samples) - 1),
          not bad9d, bad9d[:2])
else:
    check("9. off identity: --old (%s's pipeline.py and s1_escape.py) and the stored boards are available" % BASE, False)

# ================================================================ 10. source
if OLD:
    so = open(os.path.join(OLD, "pipeline.py"), encoding="utf-8").read().replace("\r\n", "\n")
    sn = open(P.__file__, encoding="utf-8").read().replace("\r\n", "\n")
    r = sn
    i = r.index("PAIRFIRST (PCBR_S1D=1")
    r = r[:i] + r[r.index("\n\n", i) + 2:]
    r = r[:r.index("def _s1d_on():")] + r[r.index("def _s5t_on():"):]
    i, j = r.index("    # PAIRFIRST (PCBR_S1D=1): the router-side strip"), r.index("    sig0 = (_sig(")
    r = r[:i] + r[j:]
    r = r.replace('    sig0 = (_sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")])\n'
                  '            + ("|s1d=" + meta["s1d_dru"]["sha256"][:16] if s1d_dru else "") + MODE_SIG)\n',
                  '    sig0 = _sig([orig, ingest, os.path.join(HERE, "oracle.py"), os.path.join(HERE, "pcbr_io.py")]) + MODE_SIG\n', 1)
    r = r.replace('"strip", orig, p("input")] + s1d_dru, [', '"strip", orig, p("input")], [', 1)
    i, j = r.index("\n    # ---- S1d PAIRFIRST"), r.index("\n    # ---- S1e ESCFIRST")
    block = r[i:j]
    r = r[:i] + r[j:]
    r = r.replace(', planner_board=s1d_planner)', ')', 1)
    i, j = r.index("\n    # ---- S1d's ONLY edit after S1e"), r.index("\n    s1e_errs = []")
    after_blk = r[i:j]
    r = r[:i] + r[j:]
    i, j = r.index('    if not s1d_ran:'), r.index("    # detail / opt summaries")
    rowblk = r[i:j]
    r = r[:i] + r[j:]
    check("10. pipeline.py = %s's plus exactly: the docstring paragraph, _s1d_on, S0's guarded --dru and |s1d token, the S1d "
          "block between S1p and S1e, S1e's planner_board input, the block after S1e (S1d's ONLY edit on S3's list, "
          "director 19:4x (o1)), the row's S1d lines (stale record out when not run, as S1e's; s1d_kept_missing)" % BASE,
          r == so, first_diff(r.splitlines(), so.splitlines()))
    check("10. the S1d block is guarded by _s1d_on() and imports s1_pairs inside the guard; s1_pairs is imported in guarded "
          "places only (S0 --dru, the block, the row under s1d_ran, which only the block sets); the block after S1e runs "
          "only under s1d_kept, which only the S1d block sets (after a kept stage)",
          "    if not bad and _s1d_on():\n        import s1_pairs\n        s1d_ran = True" in block
          and sn.count("import s1_pairs") == 3 and sn.count("s1d_ran = True") == 1
          and "    if _s1d_on() and leakfree_s0:\n        import s1_pairs" in sn
          and '    if s1d_ran and (stages.get("S1d") or {}).get("kept"):\n' in rowblk and rowblk.count("import s1_pairs") == 1
          and "\n    if s1d_kept and not bad:\n" in after_blk and sn.count("s1d_kept = True") == 1 and "s1d_kept = True" in block
          and "import " not in after_blk)
    # (o2) the ADAPT pin for S1d (director 11-18 19:3x / 19:4x; ladder f0c5ef4 removed D7, the pin lives in tests): ADAPT's
    # adaptive S3 gets nothing of S1d, and it never runs where S1d triggers because S3_CAP_REF is 0 there, read unpatched
    pin_msg = "ADAPT could run on a tier where S1d triggers; do not cut the look tag"
    tiers10 = sorted(set(P.S3_CAP_REF) | set(P.BOARD_BUDGET) | set(P.S0_NOM) | {"small", "medium", "hard"})
    os.environ[KEY] = PACK
    try:
        go10 = [t for t in tiers10 if D.triggers(t, BID, ORIG)[0]]
    finally:
        os.environ.pop(KEY, None)
    check("10. (o2) %s: S3_CAP_REF.get(tier, 0) = 0, unpatched, on every tier where s1_pairs.triggers goes (%s of %s)"
          % (pin_msg, go10, tiers10), bool(go10) and all(P.S3_CAP_REF.get(t, 0) == 0 for t in go10),
          {t: P.S3_CAP_REF.get(t, 0) for t in go10})
    check("10. (o2) %s: S1d's blocks (the S1d block, the block after S1e) name neither S3_ADAPT nor S3_CAP_REF" % pin_msg,
          not any(x in blk for blk in (block, after_blk) for x in ("S3_ADAPT", "S3_CAP_REF")))
    check("10. STAGES unchanged (S1d is a record, not a STAGES entry)", P.STAGES == old.STAGES)
    eo_ = open(os.path.join(OLD, "s1_escape.py"), encoding="utf-8").read().replace("\r\n", "\n")
    en_ = open(S.__file__, encoding="utf-8").read().replace("\r\n", "\n")
    # the forms after the merges of ladder 519d40f and a1454a9 (丙-D6's `planes=` input, 丙-F1's record fields;
    # PAIRFIRST's `planner_board=` after them)
    r = en_.replace(", env=None, children=None, planes=None, planner_board=None):", ", env=None, children=None, planes=None):", 1)
    i = r.index("    planner_board (PAIRFIRST")
    r = r[:i] + r[r.index('    Returns {"kept_routes"', i):]
    r = r.replace("shutil.copyfile(planner_board or board,", "shutil.copyfile(board,", 1)
    r = r.replace('    if planner_board:\n        rec["planner_board"] = {"file": os.path.basename(planner_board), "hash": pcbr_io.fnv1a64_file(planner_board)}\n', "", 1)
    r = r.replace("limit=None, planes=None, planner_board=None):", "limit=None, planes=None):", 1)
    r = r.replace("    after ok and kept). planner_board: PAIRFIRST's copy for the planner (run_escfirst), None as before.\"\"\"",
                  "    after ok and kept).\"\"\"", 1)
    r = r.replace("env=env, children=kids, planes=planes, planner_board=planner_board)", "env=env, children=kids, planes=planes)", 1)
    check("10. s1_escape.py = %s's plus exactly the planner_board input (run_stage -> run_escfirst -> the planner's board dir "
          "copy, recorded); default None = as before" % BASE, r == eo_, first_diff(r.splitlines(), eo_.splitlines()))
tree = ast.parse(open(D.__file__, encoding="utf-8").read())
mods = {a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names} | {
    n.module for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)}
check("10. s1_pairs imports nothing from pair_m5 / groups_first / tune_m6 (imports: %s)" % sorted(mods),
      not mods & {"pair_m5", "groups_first", "tune_m6", "tune_prep"})


def git(*a):
    if not os.path.exists(GIT):
        return None
    p_ = subprocess.run([GIT, "-C", PY] + list(a), capture_output=True, text=True, encoding="utf-8", errors="replace")
    return p_.stdout if p_.returncode == 0 else None


names = git("diff", "--name-only", BASE)
untracked = git("ls-files", "--others", "--exclude-standard", "--full-name")
if names is not None:
    changed = sorted(set(names.split()) | set((untracked or "").split()))
    allowed = {"py/pipeline.py", "py/s1_escape.py", "py/s1_pairs.py", "py/test_pairfirst.py", "py/test_ladder.py", "py/test_tunelast.py"}
    check("10. files changed against %s: %s; no rs\\ file (pair.rs, pair_close.rs, detail.rs), no plan_escape.py, no ingest.py "
          "(JUDGE_FILES as it was, RA (e)), no judge / bench / sign-off file" % (BASE, ", ".join(changed)),
          set(changed) <= allowed and not any(c.startswith("rs/") for c in changed))

summary.update(fail=FAIL, seconds=round(time.time() - T0, 1))
if OUT:
    with open(OUT, "w", encoding="utf-8") as f:
        json.dump(summary, f, indent=1)
testkeep.rmtree(TMP, ignore_errors=True)
print("\n%s: %d failed; %.0f s" % ("ALL OK" if not FAIL else "FAILED", len(FAIL), time.time() - T0))
for n in NOTES:
    print("note: " + n)
sys.exit(1 if FAIL else 0)
