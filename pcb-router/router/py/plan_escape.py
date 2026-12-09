"""S1 pin-array escape, planning half (ARCH §2 as amended by A1, A2, A6, A9, A10). Owner: agent E.

Per board (S0's board.pcbr; the router never reads human.routes, see `judge`):
  1. pin arrays (ARCH §2.1 first item): every footprint whose copper pads form a 2-D grid of >= 16 pads,
     >= 4 rows and columns, fill >= 0.3, <= 5 % off-grid after snapping to the dominant step, with pads of
     >= 2 nets off the grid's outer ring (QFN/QFP/SON outlines with or without an exposed pad are not arrays);
  2. ball classes: signal (net has a pad outside the array box), local, plane (A10(4): S0 kind Z, >= 4 pads,
     a zone >= 2 mm^2), NC;
  3. escape layers (A10(5)): S0 role S, outer layers, KiCad type signal/mixed;
  4. escape via padstack: the VIARULE row; via-in-pad where the footprint allows it (S0's vip flag).
     PCBR_HUMAN_REF=1 (a measurement, it reads human.routes): A10(2), per span the smallest DRC-legal
     (dia, drill) the human uses in the box (never larger than the VIARULE row), and in-pad only where >= 50 %
     of the human's vias in the box sit in pads;
  5. ring peel + per-layer max-flow on the Yan-Wong tile graph with the exact gate rule of §2.2 (A9 default;
     K4a code): rings < R0 escape on the array layer L0 without vias, the others get via stacks at dogbone /
     in-pad / depopulated sites (A10(3)); plane balls share sites (<= 4 balls per via);
  6. an array-local lattice whose pitch divides the half ball pitch (dogbone sites and gate midlines on nodes);
  7. the plan file read by escape.rs (format in rs\\src\\escape.rs).
`run` drives the realisation (`pcbr escape`, or a development driver), re-plans the pins it reports failed
(round 2-3: failed L0 pins get vias, failed sites are excluded), runs `pcbr check`, and writes one JSON row
per array; `judge` (a separate step on the judge side, the only reader of human.routes outside the
PCBR_HUMAN_REF / PCBR_ESC_A17 measurements) adds the human's via count per array box to rows.json;
`table` writes results\\M4a\\TABLE.md; `arrays` (read only; rung H, PCBR_S1E_UNITS=planner) lists the arrays of
step 1 and, for every footprint of ARRAY_LIST_MIN_PADS pads or more that step 1 rejects, the test that rejects it.

Usage:
  python plan_escape.py plan  <board_dir> <out_dir> [--variant strict|a3]
  python plan_escape.py run   <board_dir> <out_dir> [--variant strict|a3] [--exe pcbr.exe] [--time-limit S]
                              [--pre <copper so far.routes>]   (SEE, rung H switch 1: see PRE_GROW below)
                              [--keeplast <deadline, epoch s>]  (PCBR_S1E_KEEPLAST: see KL_FRAC below)
  python plan_escape.py arrays <board_dir> <out_dir>           (writes <out_dir>\\arrays.json, see array_list)
  python plan_escape.py judge <judge_board_dir with human.routes> <out_dir of a run>
  python plan_escape.py table <runs_root> <out.md>
Single-threaded; a watchdog thread ends the process if its working set passes 2 GB (PCBR_PY_MEM_GB).
"""
import ctypes
import heapq
import json
import math
import os
import pickle
import shutil
import subprocess
import sys
import threading
import time
from collections import Counter, defaultdict

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import maximum_flow
from scipy.spatial import Delaunay
from shapely.geometry import LineString, MultiLineString, Point, Polygon
from shapely.geometry import box as sbox
from shapely.ops import unary_union
from shapely.prepared import prep

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import pcbr_io  # noqa: E402
import plat  # noqa: E402

EPS = 100          # nm, ARCH A7
BIG = 10 ** 6      # "infinite" capacity
SITE_MARGIN = 500  # nm: shapely circles are inscribed 64-gons (r = 0.2 mm: 0.24 um short)
R0_POLICY = os.environ.get("PCBR_ESC_R0", "first")
ROLE_P_COST = 12
AUG_SITES = 400        # candidate sites examined per augmenting search
AUG_BUDGET = 2000      # candidate sites examined by all augmenting searches of one place() call (a work count,
                       # not wall time, so a plan does not depend on the machine's speed or load)
TH_REACH = 1.0e6       # nm: via land + clearance + stub reach around a thermal spoke (relation 8 site test)
# relation 8 (ThermalSpokes), off unless PCBR_ESC_THERMAL=1: repair mode, after each placement a via that starves
# a relief is moved to another candidate site of its ball (or its site shifted 50-200 um) where no relief starves;
# a via with no such site stays, so the plan flow and plane service never drop. PCBR_ESC_THERMAL=refuse is the old
# site test (refuses the site; on H18 IC1 the plan flow dropped 232 -> 222 and 59 plane via objects were lost).
TH_SITES = os.environ.get("PCBR_ESC_THERMAL", "0") in ("1", "refuse")
TH_MODE = "refuse" if os.environ.get("PCBR_ESC_THERMAL") == "refuse" else "repair"   # 1 = repair (ViaPlacer._th_repair)
TH_SHIFTS = (50000, 100000, 150000, 200000)   # nm: shifts of a starving via's site tried after its own candidates
R2 = math.sqrt(0.5)
# run 4 (box, HT-35 strict, 91 arrays): L0FB + PULL + VSIZE together take sigma = 0 and clean from 56 to 62 arrays
# and sigma 549 -> 497 with no array worse by more than 3 balls; on by default, =0 turns each off. THERMAL=1 cuts
# escape-copper violations 41 -> 32 but H18 IC1 loses one ball, so it stays off; LAT=pitch only changes H03 U15
# (sigma 57 -> 67), so it stays off.
PULL_IN = os.environ.get("PCBR_ESC_PULL", "1") == "1"   # E1b pulled-in dogbone sites (ViaPlacer.options)
# VIPNOFIT (rung H, H_VIPNOFIT_ROUTER_FABLE.md section 2): the cost of a listed ball's own pad among its candidate sites,
# above every other kind (depop-B2 6 .. 8): in the pad only where no other site fits. No environment key: the VIPIN board
# records are the switch (BoardData.vipin)
VIP_LAST_COST = 9.0
L0_FALLBACK = os.environ.get("PCBR_ESC_L0FB", "1") == "1"   # E1c balls without a via site tried on L0 (l0_fallback)
LAT_PITCH = os.environ.get("PCBR_ESC_LAT", "auto") == "pitch"   # pitch-aligned lattice for fallback arrays
LAT_AXIS = os.environ.get("PCBR_ESC_LAT", "auto") == "axis"     # lattice aligned on the tighter axis only (choose_lattice)
VIA_SIZE_SKIP = os.environ.get("PCBR_ESC_VSIZE", "1") == "1"    # spans whose escape padstack fails relation 6
# X1 (REVIEW_M4a_layercap.md), off unless PCBR_ESC_DEEPEN=1: a via escape that fails (congestion / route) while its
# span reaches one escape layer is not site-excluded in the re-plan; its ball takes the next deeper layer that a
# chain with the same number of via objects reaches (deepen_target), and is no source on shallower layers
DEEPEN = os.environ.get("PCBR_ESC_DEEPEN", "0") == "1"
# re-plan rounds, PCBR_ESC_ROUNDS=auto (off: the fixed --rounds count, 3): after the usual rounds, more while each
# round has fewer failed escapes than every round before it, up to ROUNDS_MAX rounds and ROUNDS_WORK_S seconds of
# realisation work (escape.rs work units / ESC_WORK_PER_S, machine-independent); the board keeps its best round
# ARCH A17 (coordinator 2026-11-14), off unless PCBR_ESC_A17=1: on a formerly-plane layer (role S only because the
# human routes some signal tracks there) an array's escapes are capped at the human's own signal escapes on that
# layer inside the array box (nets of the array's signal balls with such copper there); cap 0 = not an escape layer
# of the array. The human's length there is reported next to ours (escape.rs is not length-capped).
A17 = os.environ.get("PCBR_ESC_A17", "0") == "1"
# L0 consistency, off unless PCBR_ESC_L0CHK=1: ring_peel re-checks its L0 set against the final vias (round 1 at
# HEAD: H14 U16 49 -> 47, H19 U12 50 -> 48, H31 U2 46 -> 44, H37 U18 61 -> 58 L0 escapes; those arrays' L0
# failures in realisation) and gives the balls that drop out vias from the start (at most 2 more passes)
L0_CHECK = os.environ.get("PCBR_ESC_L0CHK", "0") == "1"
ROUNDS_AUTO = os.environ.get("PCBR_ESC_ROUNDS", "3") == "auto"
ROUNDS_MAX = 6
ROUNDS_WORK_S = 200.0
ESC_WORK_PER_S = 1.35e7      # escape.rs WORK_PER_S
# PCBR_S1E_KEEPLAST (design\H_KEEPLAST_DESIGN_20261121.md §2.2-2.3), only with `run --keeplast <child deadline, epoch s>`,
# which the S1e stage passes when the switch is on (off: none of this is reached and every file is as before):
#   - every round that the child finished (plan written, `pcbr escape` rc 0 / 1, report read) is copied to
#     <out>\kl\r<N>\ (KL_FILES) and sealed by <out>\kl\r<N>.json, written last through a temp file and os.replace, with
#     the three files' sizes and FNV-1a 64 hashes; round N-1's copies are removed only after marker N exists;
#   - kl\r<N>.start.json and kl\r<N>.realise.json (advisory) name the phase a kill lands in;
#   - stop rule A: the next round is not started when now + KL_FRAC x the last realisation's wall seconds passes the
#     deadline (a lower bound: KL_FRAC is under every measured ratio of consecutive realisations, 0.91-1.58), recorded
#     as summary.keeplast.skipped and kl\skip.json; the stage's rule B takes the last sealed round after a kill.
KL_FRAC = 0.8
KL_DIR = "kl"
KL_FILES = ("escape_plan.txt", "escape_report.txt", "escape.routes")
# stub hole clearance, off unless PCBR_ESC_STUBH=1: an off-diagonal stub keeps the hole clearance from the drill of
# another net's via (stub_free, and site_ok for a new via beside a placed stub), not only the copper clearance from
# its land. escape.rs checks both; R3 box: 44 L0 stubs failed in realisation on 9 boards, all HoleClearance at H24
STUB_HOLE = os.environ.get("PCBR_ESC_STUBH", "0") == "1"
# per-net gate model, off unless PCBR_ESC_NETW=1 (coordinator 11-14): a gate's capacity is counted for each net
# with the width S0 gives that net in the gate's region (its in-region neck, or its class width where it cannot
# neck) and its own clearances, not for one reference class. Nets with the same track rows form one width group;
# joint_flow runs one max-flow per group, widest first, each on the gate room the groups before it left
# (joint_flow_net). Off: every gate is counted for Rules.ref_cls (H11 U1 / U3, H08, H20, H23: impedance nets of
# 111-300 um planned through via-to-via gates only the 76-127 um reference class fits, so the plan flow was full
# while 31 of 32 route failures were those nets)
NET_GATES = os.environ.get("PCBR_ESC_NETW", "0") == "1"
# P4 (design\unified\LAYERS_MERGED.md section 3, user approval 11-14): escape layers from the role token.
# PCBR_ESC_LAYERS = role (default): role S and the outer layers; type: role plus the KiCad types signal / mixed (the
# code before P4, arm A of E1); all: every layer that is not role N (arm D; a start on a role-P layer costs
# ROLE_P_COST lattice pitches, the plan's LCOST records)
ESC_LAYERS = os.environ.get("PCBR_ESC_LAYERS", "role")
if ESC_LAYERS not in ("role", "type", "all"):
    raise SystemExit("PCBR_ESC_LAYERS must be role, type or all, not %r" % ESC_LAYERS)
# BGA minimum via, off unless PCBR_BGA_MINVIA=1 (user rule 11-14, CAMPAIGN.md 23:38): inside a BGA fan-out region (the
# package REGION of A20) an escape via may use the board's own minimum via; clearances, hole-to-hole and annular ring
# stay as they are. S0 writes the option as VIAMIN <cid> <sid> <rid> <dia> <drill> (board.pcbr, behind the same
# switch); via_spec then gives the site test and the gate model that padstack for an array whose centre lies in the
# region, and the plan hands it to escape.rs per array (AVIAPAD). Off, or no VIAMIN record: the plan is unchanged
MIN_VIA = os.environ.get("PCBR_BGA_MINVIA", "0") == "1"
# area-scoped via rules, off unless PCBR_ESC_CRULEVIA=1 (12-07): S0's VIAMIN resolves the DRU via minimums with no region
# (ingest.py: item regions = set()), so a designer's rule that allows a smaller via only inside a rule area never
# reaches the plan. H01 (WREN) clearance_under_fpga: via_diameter 400 um, hole_size 200 um in R8 / R9 under the FPGA;
# VIAMIN gave 500 / 300, which fits no cell of IC14's 0.8 mm grid of 450 um balls (500 / 300 misses the 125 um
# clearance by 34 um at the cell centre; 400 / 200 fits with 16 um), so 7 vias for 364 signal balls and 213 failed
# escapes. On: via_spec takes the through padstack those rules allow for the via's class at the array centre's regions
# (crule_via_min) when it is no larger in both diameter and drill than the row it has; the checker and KiCad hold the
# same rules per item, so a via outside the area fails its legal_via there as before
CRULE_VIA = os.environ.get("PCBR_ESC_CRULEVIA", "0") == "1"
# leak-free (coordinator 11-14, audit R13 / R14): the escape via padstack comes from the via rules only and in-pad
# from the footprint's vip flag only; PCBR_HUMAN_REF=1 restores the old reads of human.routes as a measurement
HUMAN_REF = os.environ.get("PCBR_HUMAN_REF", "0") == "1"
BOX_NECK = os.environ.get("PCBR_ESC_BOXNECK") == "1"   # diagnostic: neck-down region over every array box   # lattice pitches added to an escape start on a role-P layer (A10(5) admits them, S4.3 avoids them)
# Rung H switch 1, PCBR_S1E_SEE=1 (H_SYNTH_20261120.md row 1; H_DIRECTION_A_FABLE.md §3.1; H_CROSS_B_on_A.md §5.1): the
# stage passes `run ... --pre <copper so far>` (S1p's plane copper + the arrays kept before). The plan then sees that
# copper: its vias are fixed placer entries (hole-to-hole and via-via clearance for every site, obstacles of the layer
# graphs of their span); its tracks are copper items of the site and stub tests and obstacles of their layer's graph; a
# standing via of a plane ball's own net within one ball pitch, whose span joins the ball layer to a zone of the net, is
# a site of that ball cheaper than every new one (written PREVIA, the realiser looks it up in --pre and adds nothing);
# every realisation of the planner's rounds gets --pre too. Without --pre nothing of this is reached.
PRE_GROW = 3           # ball pitches: the copper so far is read inside the array box grown by this
PRE_REUSE = 1.0        # ball pitches: a standing own-net via this close to a plane ball is a reuse site
# Rung H, PCBR_S1E_DEST=1 (design\H_DEST_DESIGN_20261121.md B2 with Part C; review H_DEST_REVIEW_FABLE.md D8, D9, D13,
# D14): PCBR_ESC_DEST = the parts the stage switched on (zone, side or zone,side). Only the stage sets it and the tuning
# keys, from its own `dest`; it strips every hand-set PCBR_ESC_DEST* key from its children (D13). Unset: nothing below
# is read and write_plan writes no new record.
#   zone: after each ARRAY record a DZONE record. The realiser's pass Z extends each routed escape from today's ring to
#         the outer ring of the array box grown per side by DEST_LAND (rounded down to the lattice pitch g, at least g),
#         at board width where the clearance holds, ending where a straight board-width corridor of DEST_AHEAD (first
#         class) or DEST_A2 (second class) is clear (escape.rs raises both to S3's reach, D9). A side that faces another
#         array's ball box across a gap under 2 x DEST_LAND + 2 x DEST_AHEAD gets depth g, for both arrays (D8). When the
#         grown lattice would hold more than DEST_NODE_CAP x today's nodes, the four depths are scaled down together.
#   side: one DSIDE record per signal escape whose net (not kind Z, D14) has a pad outside the array: the centre of the
#         nearest such pad; ending off the facing arc costs DEST_SIDEPEN ball pitches (DZONE cside). Without zone the
#         DZONE box is today's lattice box and a1 = a2 = 0 (no pass Z, only the audit of today's ends).
DEST_KEYS = ("zone", "side")
_dest_v = (os.environ.get("PCBR_ESC_DEST") or "").strip()
DEST_PARTS = frozenset(p.strip() for p in _dest_v.split(",") if p.strip())
if _dest_v and (not DEST_PARTS or not DEST_PARTS <= set(DEST_KEYS)):
    raise SystemExit("PCBR_ESC_DEST must be zone, side or zone,side, not %r" % _dest_v)
DEST_A2 = 300000       # nm: second-class corridor (A3's 0.3 mm break); escape.rs takes max(this, 3 S3 pitches)
DEST_NODE_CAP = 2.0    # grown lattice nodes / today's lattice nodes, at most
DEST_LAND = DEST_AHEAD = DEST_SIDEPEN = None
# the realiser's ARRAY tokens of pass Z / SIDE (escape.rs run_array; written only with a DZONE record), copied to rows
DEST_REPORT_KEYS = ("zone_depth", "zone_nodes", "legacy_nodes", "zone_a1", "zone_a2", "zone_p3", "zone_cside",
                    "zone_ends", "zone2_ends", "legacy_ends", "zone_split", "side_on", "side_off", "side_none",
                    "audit_cut", "zone_peeled", "zone_thermal", "zone_sides_closed", "ring_why", "zone_work",
                    "zone_cap", "zone_stop", "zone_searches", "zone_iters", "pops")
if DEST_PARTS:
    DEST_LAND = int(round(float(os.environ.get("PCBR_ESC_DEST_LAND") or 600) * 1000))      # um -> nm, zone depth
    DEST_AHEAD = int(round(float(os.environ.get("PCBR_ESC_DEST_AHEAD") or 1000) * 1000))   # um -> nm, a1
    DEST_SIDEPEN = float(os.environ.get("PCBR_ESC_DEST_SIDEPEN") or 4)                     # ball pitches


# ================================================================================================ memory watchdog

IS_WIN = os.name == "nt"
if IS_WIN:
    import ctypes.wintypes as wt

    class _PMC(ctypes.Structure):
        _fields_ = [("cb", wt.DWORD), ("PageFaultCount", wt.DWORD), ("PeakWorkingSetSize", ctypes.c_size_t),
                    ("WorkingSetSize", ctypes.c_size_t), ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaPagedPoolUsage", ctypes.c_size_t), ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                    ("QuotaNonPagedPoolUsage", ctypes.c_size_t), ("PagefileUsage", ctypes.c_size_t),
                    ("PeakPagefileUsage", ctypes.c_size_t)]

    _psapi = ctypes.WinDLL("psapi")
    _k32 = ctypes.WinDLL("kernel32")
    _psapi.GetProcessMemoryInfo.argtypes = [wt.HANDLE, ctypes.POINTER(_PMC), wt.DWORD]
    _psapi.GetProcessMemoryInfo.restype = wt.BOOL
    _k32.GetCurrentProcess.restype = wt.HANDLE


def mem_info(handle=None):
    """(working set, peak working set) in bytes of a process handle (default: this process); POSIX: "handle" is a
    pid, VmRSS / VmHWM through plat.mem_info."""
    if not IS_WIN:
        return plat.mem_info(handle)
    pmc = _PMC()
    pmc.cb = ctypes.sizeof(_PMC)
    h = handle if handle is not None else _k32.GetCurrentProcess()
    if not _psapi.GetProcessMemoryInfo(h, ctypes.byref(pmc), pmc.cb):
        return 0, 0
    return pmc.WorkingSetSize, pmc.PeakWorkingSetSize


def start_watchdog(limit_gb=None):
    lim = float(limit_gb or os.environ.get("PCBR_PY_MEM_GB", "2")) * (1 << 30)

    def loop():
        while True:
            ws, _ = mem_info()
            if ws > lim:
                sys.stderr.write("plan_escape: working set %.2f GB > %.2f GB, exiting\n" % (ws / 2 ** 30, lim / 2 ** 30))
                sys.stderr.flush()
                os._exit(99)
            time.sleep(0.25)

    t = threading.Thread(target=loop, daemon=True)
    t.start()
    return t


# ================================================================================================ geometry / rules

def rot_to_fp(fp, x, y):
    """board -> footprint frame (rotation removed, origin at the footprint)."""
    a = -fp["rot_mdeg"] / 1000.0 * math.pi / 180.0
    dx, dy = x - fp["x"], y - fp["y"]
    ca, sa = math.cos(a), math.sin(a)
    return (dx * ca + dy * sa, -dx * sa + dy * ca)


def shape_bbox(s):
    k = s[0]
    if k == "C":
        _, x, y, r = s
        return (x - r, y - r, x + r, y + r)
    if k == "K":
        _, ax, ay, bx, by, r = s
        return (min(ax, bx) - r, min(ay, by) - r, max(ax, bx) + r, max(ay, by) + r)
    if k == "P":
        r = s[1]
        xs = [p[0] for p in s[2]]
        ys = [p[1] for p in s[2]]
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)
    if k == "G":
        r = s[1]
        xs = [p[0] for ring in s[2] for p in ring]
        ys = [p[1] for ring in s[2] for p in ring]
        return (min(xs) - r, min(ys) - r, max(xs) + r, max(ys) + r)
    raise ValueError(k)


def pad_radius_circle(cu):
    if len(cu) == 1 and cu[0]["shape"][0] == "C":
        s = cu[0]["shape"]
        return (s[1], s[2], s[3])
    return None


def core_geom(s):
    k = s[0]
    if k == "C":
        return Point(s[1], s[2])
    if k == "K":
        return LineString([(s[1], s[2]), (s[3], s[4])]) if (s[1], s[2]) != (s[3], s[4]) else Point(s[1], s[2])
    if k == "P":
        return Polygon(s[2])
    if k == "G":
        g = Polygon(s[2][0], s[2][1:])
        return g if g.is_valid else g.buffer(0)
    raise ValueError(k)


class Item:
    def __init__(self, cls, kinds, regions):
        self.cls = cls
        self.kinds = set(kinds)
        self.regions = set(regions)


def _lit_ok(lit, it):
    neg = lit.startswith("!")
    l = lit[1:] if neg else lit
    if l.startswith("R"):
        v = int(l[1:]) in it.regions
    elif l.startswith("K"):
        v = l[1:] in it.kinds
    else:
        raise ValueError(lit)
    return v != neg


def _part_ok(cls, lits, it):
    if cls != "*" and it.cls not in cls:
        return False
    if lits != "*":
        for l in lits:
            if not _lit_ok(l, it):
                return False
    return True


def crule_matches(cr, a, b):
    if not cr["terms"]:
        return True
    for (ac, al, bc, bl) in cr["terms"]:
        if _part_ok(ac, al, a) and _part_ok(bc, bl, b):
            return True
        if _part_ok(ac, al, b) and _part_ok(bc, bl, a):
            return True
    return False


def pair_value(b, typ, layer, a, bb, own_a, own_b):
    """ARCH A8 resolution (FORMAT.md Change 2026-11-14b item 10)."""
    best = None
    any_match = False
    for cr in b.get("crules", []):
        if cr["type"] != typ:
            continue
        if cr["layers"] is not None and layer not in cr["layers"]:
            continue
        if not crule_matches(cr, a, bb):
            continue
        any_match = True
        if cr["min"] is not None:
            best = cr["min"]
    if any_match:
        if best is not None:
            return best
        if typ == "clearance":
            ncs = b.get("class_nc_clr", [])
            va = ncs[a.cls] if a.cls < len(ncs) and ncs[a.cls] is not None else 0
            vb = ncs[bb.cls] if bb.cls < len(ncs) and ncs[bb.cls] is not None else 0
            return max(va, vb, b["rules"].get("min_clearance", 0))
        return {"hole_clearance": b["rules"].get("hole_clearance", 0),
                "hole_to_hole": b["rules"].get("hole_to_hole", 0)}.get(typ, 0)
    v = max(own_a, own_b)
    if typ == "clearance":
        for pc in b["pairclr"]:
            if layer in pc["layers"] and {pc["a"], pc["b"]} == {a.cls, bb.cls}:
                v = max(v, pc["clr"])
    return v


def trackrule(b, cls, layer, regions):
    best = None
    for r in b["trackrules"]:
        if r["cls"] != cls or layer not in r["layers"]:
            continue
        if r["rid"] != 0 and r["rid"] not in regions:
            continue
        if best is None or r["rid"] > best["rid"]:
            best = r
    return best


def viarule(b, cls, sid, regions):
    best = None
    for r in b["viarules"]:
        if r["cls"] != cls or r["sid"] != sid:
            continue
        if r["rid"] != 0 and r["rid"] not in regions:
            continue
        if best is None or r["rid"] > best["rid"]:
            best = r
    return best


# ================================================================================================ board

class BoardData:
    """board.pcbr of one S0 work dir, parsed once (pickle next to the run outputs, keyed by the input files'
    hashes so that nothing carries over between inputs, e.g. leak-test arms). human.routes is read only when
    `human` is asked for (PCBR_HUMAN_REF / PCBR_ESC_A17 measurements, the judge step, plane_cut.py): self.r is
    None otherwise, and the router runs without the file."""

    def __init__(self, board_dir, cache_dir, human=None):
        self.dir = board_dir
        self.name = os.path.basename(board_dir.rstrip("\\/"))
        src = os.path.join(board_dir, "board.pcbr")
        rts = os.path.join(board_dir, "human.routes")
        if human is None:
            human = HUMAN_REF or A17
        human = human and os.path.exists(rts)
        self.hash = pcbr_io.fnv1a64_file(src)
        key = (self.hash, pcbr_io.fnv1a64_file(rts) if human else None)
        os.makedirs(cache_dir, exist_ok=True)
        pk = os.path.join(cache_dir, "cache_board.pkl")
        got = None
        if os.path.exists(pk):
            try:
                with open(pk, "rb") as f:
                    got = pickle.load(f)
                if not (isinstance(got, tuple) and len(got) == 3 and got[0] == key):
                    got = None
            except Exception:
                got = None
        if got is not None:
            _, self.b, self.r = got
        else:
            self.b = pcbr_io.read_board(src)
            self.r = pcbr_io.read_routes(rts) if human else None
            with open(pk, "wb") as f:
                pickle.dump((key, self.b, self.r), f, protocol=4)
        b = self.b
        self.nl = len(b["layers"])
        self.net_pads = defaultdict(list)
        for pid, p in enumerate(b["pads"]):
            if p["net"]:
                self.net_pads[p["net"]].append(pid)
        self.zone_area = defaultdict(float)
        for z in b["zones"]:
            if not z["net"]:
                continue
            for poly in z["outline"]:
                g = Polygon(poly[0], poly[1:])
                if not g.is_valid:
                    g = g.buffer(0)
                self.zone_area[z["net"]] = max(self.zone_area[z["net"]], g.area / 1e12)
        self.rpolys = {}
        for rid, reg in enumerate(b["regions"]):
            if rid == 0:
                continue
            ps = []
            for poly in reg["polys"]:
                try:
                    g = Polygon(poly[0], poly[1:])
                    if not g.is_valid:
                        g = g.buffer(0)
                    ps.append((g.bounds, prep(g)))
                except Exception:
                    pass
            self.rpolys[rid] = (reg["mode"], set(reg["layers"]), ps)
        self.court_rid = next((rid for rid, reg in enumerate(b["regions"])
                               if rid and reg["mode"] == "E" and reg["name"] == "courtyard"), None)
        self.zone_cache = {}
        # P2 reader (LAYERS_MERGED.md 1.5, class bans): rule class -> layers its nets may have no track on. The
        # records exist only under PCBR_ROLES=merged; without them nothing is banned and the plan is unchanged
        self.class_bans = defaultdict(set)
        for bn in (b.get("layer_roles") or {}).get("bans", []):
            for c in bn["classes"]:
                self.class_bans[c].update(bn["layers"])
        # PCBR_BGA_MINVIA: the VIAMIN records, read from the file (pcbr_io has no reader for them yet)
        self.pre = None             # SEE: the --pre routes (run_board), None without the argument
        # VIPNOFIT (FORMAT.md Change 2026-11-22): S0's VIPIN records (PCBR_VIP=nofit, the router's no-fit list),
        # {fid: {class: (span, dia, drill)}}; empty without them, and then no planner branch reads it
        self.vipin = {}
        for r in b.get("vipin", ()):
            self.vipin.setdefault(r["fid"], {}).setdefault(r["cls"], (r["sid"], r["dia"], r["drill"]))
        self.minvia = []
        if MIN_VIA:
            with open(src, encoding="ascii", errors="replace") as f:
                for ln in f:
                    if ln.startswith("VIAMIN "):
                        t = ln.split()
                        self.minvia.append({"cls": int(t[1]), "sid": int(t[2]), "rid": int(t[3]),
                                            "dia": int(t[4]), "drill": int(t[5])})

    def is_plane_net(self, n):
        """A10(4): S0 kind Z, >= 4 pads, a zone of >= 2 mm^2 (not a teardrop / route pour)."""
        return bool(n) and self.b["nets"][n]["kind"] == "Z" and len(self.net_pads[n]) >= 4 \
            and self.zone_area.get(n, 0.0) >= 2.0

    def regions_of(self, geom, layer):
        # bounding boxes first (a polygon contains / intersects geom only if its box does): same answers as the
        # plain test, without the prepared-geometry call for the far polygons (most of the planning time, H11)
        gx0, gy0, gx1, gy1 = geom.bounds
        out = []
        for rid, (mode, lays, ps) in self.rpolys.items():
            if layer not in lays:
                continue
            if mode == "E":
                ok = any(p.contains(geom) for (bx0, by0, bx1, by1), p in ps
                         if bx0 <= gx0 and by0 <= gy0 and bx1 >= gx1 and by1 >= gy1)
            else:
                ok = any(p.intersects(geom) for (bx0, by0, bx1, by1), p in ps
                         if bx0 <= gx1 and by0 <= gy1 and bx1 >= gx0 and by1 >= gy0)
            if ok:
                out.append(rid)
        return frozenset(out)

    def zones_of(self, net):
        z = self.zone_cache.get(net)
        if z is None:
            z = []
            for zz in self.b["zones"]:
                if zz["net"] != net:
                    continue
                for poly in zz["outline"]:
                    g = Polygon(poly[0], poly[1:])
                    if not g.is_valid:
                        g = g.buffer(0)
                    z.append((set(zz["layers"]), prep(g)))
            self.zone_cache[net] = z
        return z

    def role_changed(self):
        """A17: the formerly-plane layers (S0 made them role S because the human routes signal tracks there;
        ingest_report.json layer_role_changes) -> None if the report is missing."""
        if not hasattr(self, "_rc"):
            p = os.path.join(self.dir, "ingest_report.json")
            self._rc = None
            if os.path.exists(p):
                with open(p, encoding="utf-8") as f:
                    self._rc = set(c["layer"] for c in json.load(f).get("layer_role_changes", []))
        return self._rc

    def a17_copper(self, x0, y0, x1, y1, layers):
        """A17: the human's signal copper (tracks of nets > 0 without a copper zone, S0's own test) on `layers`
        inside the box: {layer: (nets, length nm clipped to the box)}."""
        if not hasattr(self, "_zone_nets"):
            self._zone_nets = set(z["net"] for z in self.b["zones"])
        bx = Polygon([(x0, y0), (x1, y0), (x1, y1), (x0, y1)])
        nets, length = defaultdict(set), Counter()
        for t in self.r["tracks"]:
            l = t["layer"]
            if l not in layers or t["net"] <= 0 or t["net"] in self._zone_nets:
                continue
            (ax, ay), (bx_, by) = t["a"], t["b"]
            if max(ax, bx_) < x0 or min(ax, bx_) > x1 or max(ay, by) < y0 or min(ay, by) > y1 or t["a"] == t["b"]:
                continue
            ln = LineString([t["a"], t["b"]])
            if not ln.intersects(bx):
                continue
            nets[l].add(t["net"])
            length[l] += ln.intersection(bx).length
        return {l: (nets[l], int(length[l])) for l in layers}

    def escape_layers(self):
        """P4: the escape layers from the role token (PCBR_ESC_LAYERS). role: role S and the outer layers; type: the
        same plus KiCad type signal / mixed (A10(5) before P4); all: every layer that is not role N."""
        b = self.b
        outer = (0, self.nl - 1)
        if ESC_LAYERS == "all":
            return [l for l in range(self.nl) if l in outer or b["layers"][l]["role"] != "N"]
        if ESC_LAYERS == "type":
            return [l for l in range(self.nl) if b["layers"][l]["role"] == "S" or l in outer
                    or b["layers"][l]["type"] in ("signal", "mixed")]
        return [l for l in range(self.nl) if b["layers"][l]["role"] == "S" or l in outer]

    def banned(self, net, layer):
        """P2 reader: does a class ban (LBAN, FORMAT.md Change 2026-11-14i) forbid tracks of `net` on `layer`?"""
        return bool(self.class_bans) and net > 0 and layer in self.class_bans.get(self.b["nets"][net]["cls"], ())


# ================================================================================================ arrays

def _dominant_step(vals):
    v = sorted(set(round(x / 1000.0) for x in vals))
    d = [b - a for a, b in zip(v, v[1:]) if b - a > 20]
    if not d:
        return None
    c = Counter(d)
    step, n = c.most_common(1)[0]
    tot = sum(m for s, m in c.items() if abs(s - step) <= 2)
    if tot < 0.5 * len(d):
        return None
    return step * 1000


# Rung H ARRAYS_ROBUST (PCBR_ARRAYS_ROBUST=1, default off): a footprint find_arrays rejects is tried again with a grid
# step that tolerates coordinate jitter and the grid origin at the dominant lattice's lowest corner, not the
# footprint's lowest pad (on the ladder's ht35 set H02 U5 and H08 U10 have ball columns at -3202, -2400, -1601, 1600,
# 2398, 3200 um: no gap value holds half the gaps within 2 um, so the step test failed and the fallback took 798 um;
# H16 / H17 U2, U3 and H17 U5 have pads off the ball grid below and left of it, which set the lowest corner, so 0-3
# balls fit). Every other test is as before, and an array the rule as before finds is kept as it is (on ht35 the
# robust rule on every footprint would also re-index or trim 9 found arrays on 9 boards and drop H39 J3). S0 copies
# these functions (ingest.escape_detector copies function definitions only), so the switch and the tolerance are read
# inside functions, the same way on both sides; the judge side's copy (`ingest.py ref`) and the `judge` step
# (judge_board) run with robust=False.

def _arrays_robust():
    """PCBR_ARRAYS_ROBUST=1 (stripped): find_arrays' default; unset or any other value: off (the rule as before)."""
    return os.environ.get("PCBR_ARRAYS_ROBUST", "").strip() == "1"


def _jitter_tol(step):
    """PCBR_ARRAYS_ROBUST: the coordinate-jitter tolerance (nm) at grid step `step` (nm): 0.5 % of the step, at least
    3 um. The jittered packages of the ht35 set (H02 U5, H08 U10, 0.8 mm) sit at most 2 um off the 0.8 mm lattice
    (gaps 798-802 um), so 4 um there is twice the jitter; 3 um keeps 0.4 mm grids above it; 0.5 % stays far below the
    gap between pitches a package mixes (H42 U4: 0.46 mm rings around a 0.65 mm field)."""
    return max(3000.0, 0.005 * step)


def _robust_step(vals):
    """PCBR_ARRAYS_ROBUST's _dominant_step: the same test (coordinates more than 20 um apart are distinct, one step
    for at least half the gaps), but the distinct coordinates are the means of the coordinates within 20 um of each
    other (pads a few um off their column), a gap is the step when it is within _jitter_tol of it, and the step is the
    gaps' mean in um (the window of twice the tolerance that holds the most gaps, then the gaps within the tolerance of
    their mean: rows +-2 um off give gaps of 796-804 um). H02 U5's x gaps 802, 799, 3201, 798, 802 um: four of five
    within 4 um of 800 um."""
    xs = sorted(x / 1000.0 for x in vals)
    if not xs:
        return None
    v, run = [], [xs[0]]
    for x in xs[1:]:
        if x - run[-1] > 20:
            v.append(sum(run) / len(run))
            run = []
        run.append(x)
    v.append(sum(run) / len(run))
    d = [b - a for a, b in zip(v, v[1:])]
    if not d:
        return None
    best = None
    for s in sorted(set(d)):
        g = [t for t in d if s <= t <= s + 2 * _jitter_tol(s * 1000.0) / 1000.0]
        if best is None or len(g) > len(best):
            best = g
    c = sum(best) / float(len(best))
    g = [t for t in d if abs(t - c) <= _jitter_tol(c * 1000.0) / 1000.0]
    if not g or len(g) < 0.5 * len(d):
        return None
    return int(round(sum(g) / float(len(g)))) * 1000


def _phase_classes(vals, step):
    """PCBR_ARRAYS_ROBUST: vals (nm) modulo step (nm) in classes: sorted residues, a new class where a residue is more
    than _jitter_tol(step) above the previous one, the last class joined to the first across 0 when the wrap gap is
    within it. -> the class id of each value (ids in residue order, the class through 0 first)."""
    tol = _jitter_tol(step)
    r = [v % step for v in vals]
    order = sorted(range(len(r)), key=lambda k: r[k])
    cls = [0] * len(r)
    c = 0
    for n, k in enumerate(order):
        if n and r[k] - r[order[n - 1]] > tol:
            c += 1
        cls[k] = c
    if c and r[order[0]] + step - r[order[-1]] <= tol:
        for k in range(len(r)):
            if cls[k] == c:
                cls[k] = 0
    return cls


def _lattice_origin(loc, px, py):
    """PCBR_ARRAYS_ROBUST: the grid origin (x0, y0) of the dominant lattice: the pads' x modulo px and y modulo py in
    classes (_phase_classes); the (x class, y class) pair with the most pads is the lattice (a tie: the lowest ids);
    x0 / y0 = the lowest x / y of its pads. H17 U5 (eMMC, 153 balls at 0.5 mm): its three pads off the grid, at
    (-6500, -5750) um and the like, no longer set the corner; find_arrays leaves a pad off the lattice out of the array
    (off_grid), as any pad off the grid."""
    qs = list(loc)
    key = list(zip(_phase_classes([loc[q][0] for q in qs], px), _phase_classes([loc[q][1] for q in qs], py)))
    cnt = Counter(key)
    top = max(cnt.values())
    k0 = min(k for k, m in cnt.items() if m == top)
    on = [loc[q] for q, k in zip(qs, key) if k == k0]
    return min(l[0] for l in on), min(l[1] for l in on)


def find_arrays(b, why=None, robust=None):
    """The pin arrays of board dict `b` (largest first). why (the `arrays` step; None = as before): a dict that gets,
    for each footprint with a pad with copper on its own layers that is not returned, fid -> (test, detail): the test
    that rejected it. The rule itself does not read `why` (S0 runs this function too, ingest.escape_detector).
    robust: PCBR_ARRAYS_ROBUST (None = the switch, _arrays_robust; False = as before, whatever the switch): a
    footprint the rule as before rejects is tried again by _fp_array's robust attempt (its why is then that attempt's);
    an array the rule as before returns is returned as it is, so the switch only adds arrays."""
    if robust is None:
        robust = _arrays_robust()
    by_fp = defaultdict(list)
    for pid, p in enumerate(b["pads"]):
        if not any(c["layer"] in p["layers"] for c in p["cu"]):
            continue
        by_fp[p["fp"]].append(pid)
    out = []
    for fid, pids in by_fp.items():
        if len(pids) < 16:
            if why is not None:
                why[fid] = ("copper-pads", "%d pads with copper on their own layers, < 16" % len(pids))
            continue
        a = _fp_array(b, fid, pids, False, why)
        if a is None and robust:   # PCBR_ARRAYS_ROBUST: a footprint the rule as before rejects is tried again
            a = _fp_array(b, fid, pids, True, why)
            if a is not None and why is not None:
                why.pop(fid, None)
        if a is not None:
            out.append(a)
    out.sort(key=lambda a: -a["n"])
    return out


def _fp_array(b, fid, pids, robust, why):
    """find_arrays' grid rule on one footprint (fid, its pads with copper on their own layers, >= 16): the array
    dict, or None and why[fid] = the rejecting test (when why is a dict). robust=False: the rule as before; True:
    PCBR_ARRAYS_ROBUST's attempt (find_arrays runs it only on a footprint the rule as before rejects): the step by
    _robust_step (and the nearest-neighbour step with _jitter_tol), the origin by _lattice_origin, a pad below the
    origin off the grid; the tests (pad count, rows, fill, off-grid share, perimeter) as before."""
    fp = b["fps"][fid]
    loc = {q: rot_to_fp(fp, b["pads"][q]["x"], b["pads"][q]["y"]) for q in pids}
    dom = _robust_step if robust else _dominant_step
    px = dom([l[0] for l in loc.values()])
    py = dom([l[1] for l in loc.values()])
    if robust and px and py:
        x0, y0 = _lattice_origin(loc, px, py)
    else:
        x0 = min(l[0] for l in loc.values())
        y0 = min(l[1] for l in loc.values())
    idx = {}
    used = {}
    bad = 0
    if px and py:
        for q, (x, y) in loc.items():
            fi = (x - x0) / px
            fj = (y - y0) / py
            i, j = int(round(fi)), int(round(fj))
            if abs(fi - i) > 0.4 or abs(fj - j) > 0.4 or (i, j) in used or (robust and (i < 0 or j < 0)):
                bad += 1
                continue
            used[(i, j)] = q
            idx[q] = (i, j)
    nn = None
    if not (px and py) or bad > 0.05 * len(pids) or not idx:
        # nearest-neighbour pitch fallback (mixed sub-grids, H42 U4: two rings at 0.46 mm around a 0.65 mm
        # field, so no coordinate step dominates): px / py = the smallest row / column neighbour distance
        # that >= 20 % of the pads have; the grid is the pads within 5 um of it from the lowest corner, the
        # other sub-grid's pads stay obstacles (all_pids) but are not escaped
        if why is not None:
            nn = "dominant step %s x %s nm, %d of %d pads off it; nearest-neighbour step" % (px, py, bad, len(pids))
        rows, cols = defaultdict(list), defaultdict(list)
        for q, (x, y) in loc.items():
            rows[round(y / 1000.0)].append(x)
            cols[round(x / 1000.0)].append(y)
        near = {}
        for q, (x, y) in loc.items():
            rx = [abs(u - x) for u in rows[round(y / 1000.0)] if abs(u - x) > 20000]
            cy = [abs(v - y) for v in cols[round(x / 1000.0)] if abs(v - y) > 20000]
            near[q] = (round(min(rx) / 1000.0) if rx else None, round(min(cy) / 1000.0) if cy else None)
        n = len(pids)

        def nn_step(k):
            c = Counter(v[k] for v in near.values() if v[k] is not None)
            for s in sorted(c):
                if robust:   # PCBR_ARRAYS_ROBUST: the distances from s to s + twice _jitter_tol, then their mean's
                    g = [(t, m) for t, m in c.items() if s <= t <= s + 2 * _jitter_tol(s * 1000.0) / 1000.0]
                    if sum(m for t, m in g) >= 0.2 * n:
                        mu = sum(t * m for t, m in g) / float(sum(m for t, m in g))
                        g = [(t, m) for t, m in c.items() if abs(t - mu) <= _jitter_tol(mu * 1000.0) / 1000.0]
                        return int(round(sum(t * m for t, m in g) / float(sum(m for t, m in g)))) * 1000
                    continue
                if sum(m for t, m in c.items() if abs(t - s) <= 2) >= 0.2 * n:
                    return s * 1000
            return None
        px, py = nn_step(0), nn_step(1)
        if not px or not py:
            if why is not None:
                why[fid] = ("nn-pitch", "%s %s x %s nm: no row or column pitch" % (nn, px, py))
            return None
        if robust:
            x0, y0 = _lattice_origin(loc, px, py)
        idx, used = {}, {}
        for q, (x, y) in loc.items():
            i, j = int(round((x - x0) / px)), int(round((y - y0) / py))
            if (abs(x - x0 - i * px) > 5000 or abs(y - y0 - j * py) > 5000 or (i, j) in used
                    or (robust and (i < 0 or j < 0))):
                continue
            used[(i, j)] = q
            idx[q] = (i, j)
        bad = n - len(idx)
        if len(idx) < 16 or len(idx) < 0.4 * n:
            if why is not None:
                why[fid] = ("nn-grid", "%s %s x %s nm: %d of %d pads within 5 um of its grid from the %s "
                            "(%d, %d), < 16 or < 40 %%" % (nn, px, py, len(idx), n,
                                                           "dominant lattice's corner" if robust else "lowest corner",
                                                           x0, y0))
            return None
    nx = max(v[0] for v in idx.values()) + 1
    ny = max(v[1] for v in idx.values()) + 1
    if nx < 4 or ny < 4:
        if why is not None:
            why[fid] = ("rows", "%d x %d grid (step %s x %s nm), < 4 rows or columns" % (nx, ny, px, py))
        return None
    fill = len(idx) / float(nx * ny)
    if fill < 0.3:
        if why is not None:
            why[fid] = ("fill", "%d pads on a %d x %d grid (step %s x %s nm), fill %.3f < 0.3" % (
                len(idx), nx, ny, px, py, fill))
        return None
    inner_nets = {b["pads"][q]["net"] for q, (i, j) in idx.items() if 0 < i < nx - 1 and 0 < j < ny - 1}
    if len(inner_nets) <= 1:
        if why is not None:
            why[fid] = ("perimeter", "%d net(s) inside the outer ring of the %d x %d grid" % (len(inner_nets), nx, ny))
        return None        # perimeter package: one exposed pad (or none) inside the outer ring
    return {"fid": fid, "ref": fp["ref"], "n": len(idx), "nx": nx, "ny": ny, "px": px, "py": py,
            "x0": x0, "y0": y0, "idx": idx, "loc": loc, "fill": fill, "off_grid": bad,
            "side": fp["side"], "vip": fp["vip"], "rot": fp["rot_mdeg"], "all_pids": sorted(pids)}


# The `arrays` step (rung H, PCBR_S1E_UNITS=planner; H_SYNTH_20261120.md row 5, H_DIRECTION_B_FABLE.md §3.5): read only.
# S1e's unit list under the switch is this list (s1_escape.planner_arrays); the rejections are a read-out only.
ARRAY_LIST_MIN_PADS = 25    # a footprint with this many pads or more that find_arrays rejects gets its rejecting test


def array_list(board_dir, out_dir):
    """The `arrays` step: find_arrays on <board_dir>\\board.pcbr (parsed by BoardData, so its cache_board.pkl lands in
    out_dir as the `run` step's does), and for each footprint of ARRAY_LIST_MIN_PADS pads or more that is not returned
    the test that rejected it (find_arrays' `why`; a footprint with no pad with copper on its own layers: copper-pads).
    Writes <out_dir>\\arrays.json {"board", "hash", "min_pads", "arrays": [...] (find_arrays' order), "rejected": [...]}
    and one line per array and per rejection; returns the dict. Reads nothing but board.pcbr. PCBR_ARRAYS_ROBUST=1:
    also "robust": true and each array's robust_only (off: neither key)."""
    os.makedirs(out_dir, exist_ok=True)
    B = BoardData(board_dir, out_dir, human=False)
    b = B.b
    why = {}
    arrs = find_arrays(b, why=why)
    tot = Counter(p["fp"] for p in b["pads"])
    cu = Counter(p["fp"] for p in b["pads"] if any(c["layer"] in p["layers"] for c in p["cu"]))
    got = set(a["fid"] for a in arrs)
    rows = [{"ref": a["ref"], "fid": a["fid"], "pads": tot[a["fid"]], "n": a["n"], "nx": a["nx"], "ny": a["ny"],
             "px": a["px"], "py": a["py"], "fill": round(a["fill"], 4), "off_grid": a["off_grid"]} for a in arrs]
    rej = []
    for fid, fp in enumerate(b["fps"]):
        if fid in got or tot[fid] < ARRAY_LIST_MIN_PADS:
            continue
        test, detail = why.get(fid) or ("copper-pads", "%d pads with copper on their own layers, < 16" % cu[fid])
        rej.append({"ref": fp["ref"], "fid": fid, "pads": tot[fid], "copper_pads": cu[fid], "test": test, "why": detail})
    res = {"board": B.name, "hash": B.hash, "min_pads": ARRAY_LIST_MIN_PADS, "arrays": rows, "rejected": rej}
    if _arrays_robust():
        res["robust"] = True    # PCBR_ARRAYS_ROBUST=1: the list is find_arrays' robust rule (off: no key)
        # each array's robust_only: the rule as before (robust=False) does not return its footprint (find_arrays returns
        # an array the rule as before finds as it is, so the others are exactly the robust attempt's); S1e runs the arrays
        # as before first, in their order as before (s1_escape.robust_order)
        before = set(a["fid"] for a in find_arrays(b, robust=False))
        for r in rows:
            r["robust_only"] = r["fid"] not in before
    with open(os.path.join(out_dir, "arrays.json"), "w", encoding="utf-8") as f:
        json.dump(res, f, indent=1)
    for r in rows:
        print("ARRAY %s fid %d pads %d grid %d x %d step %s x %s balls %d fill %.3f" % (
            r["ref"], r["fid"], r["pads"], r["nx"], r["ny"], r["px"], r["py"], r["n"], r["fill"]))
    for r in rej:
        print("REJECT %s fid %d pads %d copper %d %s: %s" % (r["ref"], r["fid"], r["pads"], r["copper_pads"], r["test"],
                                                            r["why"]))
    return res


class Ctx:
    """One array of a board (the K4a context, generalised to any array and to PTH arrays)."""

    def __init__(self, B, arr):
        self.B = B
        self.b = B.b
        self.nl = B.nl
        self.arr = arr
        b = self.b
        self.fp = b["fps"][arr["fid"]]
        self.side_layer = 0 if self.fp["side"] == "F" else self.nl - 1
        self.pids = sorted(arr["idx"])
        xs = [arr["loc"][q][0] for q in self.pids]
        ys = [arr["loc"][q][1] for q in self.pids]
        self.fbox = (min(xs) - arr["px"] / 2.0, min(ys) - arr["py"] / 2.0, max(xs) + arr["px"] / 2.0,
                     max(ys) + arr["py"] / 2.0)
        self.pmin = min(arr["px"], arr["py"])
        npth = sum(1 for q in self.pids if b["pads"][q]["attr"] == "pth")
        self.tht = npth >= 0.5 * len(self.pids)
        self.is_plane_net = B.is_plane_net

    def edge_env(self):
        """(board outline polygons, Edge.Cuts items near the array as one geometry or None) in board nm."""
        if getattr(self, "_edge_env", None) is None:
            b = self.b
            x0, y0, x1, y1 = self.board_box()
            m = 3 * self.pmin + 2_000_000
            area = Polygon([(x0 - m, y0 - m), (x1 + m, y0 - m), (x1 + m, y1 + m), (x0 - m, y1 + m)])
            outl = []
            for rings in b.get("outline", []):
                if rings and len(rings[0]) >= 3:
                    g = Polygon(rings[0], [r for r in rings[1:] if len(r) >= 3])
                    outl.append(g if g.is_valid else g.buffer(0))
            gs = []
            for e in b.get("edges", []):
                if e[0] in ("C", "K"):
                    g = core_geom(e)
                    r = e[3] if e[0] == "C" else e[5]
                    if r > 0:
                        g = g.buffer(r, quad_segs=16)
                else:
                    g = shape_geom(e)
                if g.intersects(area):
                    gs.append(g)
            self._edge_env = (outl, unary_union(gs) if gs else None)
        return self._edge_env

    def box_pads(self):
        if getattr(self, "_box_pads", None) is None:
            self._box_pads = [pid for pid, p in enumerate(self.b["pads"]) if self.in_fbox(p["x"], p["y"])]
        return self._box_pads

    def to_fp(self, x, y):
        return rot_to_fp(self.fp, x, y)

    def to_board(self, u, v):
        a = self.fp["rot_mdeg"] / 1000.0 * math.pi / 180.0
        ca, sa = math.cos(-a), math.sin(-a)
        return (self.fp["x"] + u * ca - v * sa, self.fp["y"] + u * sa + v * ca)

    def in_fbox(self, x, y, grow=0.0):
        u, v = self.to_fp(x, y)
        x0, y0, x1, y1 = self.fbox
        return x0 - grow <= u <= x1 + grow and y0 - grow <= v <= y1 + grow

    def board_box(self):
        pts = [self.to_board(u, v) for u in (self.fbox[0], self.fbox[2]) for v in (self.fbox[1], self.fbox[3])]
        return (int(math.floor(min(p[0] for p in pts))), int(math.floor(min(p[1] for p in pts))),
                int(math.ceil(max(p[0] for p in pts))), int(math.ceil(max(p[1] for p in pts))))

    def ring(self, q):
        i, j = self.arr["idx"][q]
        return min(i, j, self.arr["nx"] - 1 - i, self.arr["ny"] - 1 - j)

    def side_dir(self, q):
        i, j = self.arr["idx"][q]
        nx, ny = self.arr["nx"], self.arr["ny"]
        d = [(i, (-1, 0)), (nx - 1 - i, (1, 0)), (j, (0, -1)), (ny - 1 - j, (0, 1))]
        d.sort(key=lambda t: t[0])
        if d[0][0] == d[1][0]:
            u = (d[0][1][0] + d[1][1][0], d[0][1][1] + d[1][1][1])
        else:
            u = d[0][1]
        bx, by = self.to_board(u[0], u[1])
        ox, oy = self.to_board(0.0, 0.0)
        vx, vy = bx - ox, by - oy
        n = math.hypot(vx, vy) or 1.0
        return (vx / n, vy / n)

    def classify(self):
        b = self.b
        out = {"signal": [], "local": [], "plane": [], "nc": []}
        for q in self.pids:
            p = b["pads"][q]
            n = p["net"]
            if not n or p.get("free"):
                out["nc"].append(q)
                continue
            pads = self.B.net_pads[n]
            if len(pads) < 2:
                out["nc"].append(q)
                continue
            if self.is_plane_net(n):
                out["plane"].append(q)
                continue
            outside = [x for x in pads if not self.in_fbox(b["pads"][x]["x"], b["pads"][x]["y"])]
            if outside:
                out["signal"].append(q)
            else:
                out["local"].append(q)
        self.cls = out
        return out


class Rules:
    def __init__(self, ctx):
        self.c = ctx
        b = ctx.b
        self.memo = {}
        cnt = Counter(b["nets"][b["pads"][q]["net"]]["cls"] for q in ctx.cls["signal"])
        self.ref_cls = cnt.most_common(1)[0][0] if cnt else 0
        self.cls_count = cnt
        cx, cy = ctx.to_board((ctx.fbox[0] + ctx.fbox[2]) / 2.0, (ctx.fbox[1] + ctx.fbox[3]) / 2.0)
        self.centre = (cx, cy)
        self.court_rid = ctx.B.court_rid
        self.via_override = {}
        self.minvia_used = {}       # PCBR_BGA_MINVIA: (class, span) -> (dia, drill) via_spec gave from a VIAMIN row
        self.override = {}

    def regions_of(self, geom, layer):
        r = self.c.B.regions_of(geom, layer)
        if BOX_NECK and self.court_rid is not None and self.court_rid not in r:
            # diagnostic (plan only): as if S0's courtyard REGION covered the array box (A10(1) neck-down)
            c = geom.centroid
            if self.c.in_fbox(c.x, c.y):
                r = r | {self.court_rid}
        return r

    def track_profile(self, layer, regs):
        return self.track_profile_cls(layer, regs, self.ref_cls)

    def track_profile_cls(self, layer, regs, cls):
        """(width, own clearance, own hole clearance) of class cls's track in regions regs: the neck where its
        applicable row has one, else the row's minimum width; None if no row applies"""
        tr = trackrule(self.c.b, cls, layer, regs)
        if tr is None:
            return None
        b = self.c.b
        w = tr["w_min"]
        pid = tr["pid_neck"] if tr["pid_neck"] >= 0 else tr["pid_opt"]
        prof = b["profiles"][pid] if pid >= 0 else None
        if prof is not None and tr["pid_neck"] >= 0:
            w = min(w, prof["width"])
        own = max(tr["clr"], prof["clr"] if prof else 0)
        return w, own, tr["hclr"]

    def clr(self, typ, layer, t_regs, t_own, ocls, okinds, oregs, oown):
        return self.pair(typ, layer, (self.ref_cls, frozenset({"track"}), t_regs, t_own), (ocls, okinds, oregs, oown))

    def clr_cls(self, typ, layer, t_regs, t_own, ocls, okinds, oregs, oown, tcls):
        """clr for a track of class tcls (NETW)"""
        return self.pair(typ, layer, (tcls, frozenset({"track"}), t_regs, t_own), (ocls, okinds, oregs, oown))

    def group_of(self, q):
        """NETW width group of ball q's net: classes with the same track rows (widths, necks, clearances, per region
        and layer) and no class-specific clearance rule share a group; the group's class is its smallest member"""
        if not hasattr(self, "_grp"):
            self._grp, self.group_cls, self.group_w = {}, {}, {}
        b = self.c.b
        n = b["pads"][q]["net"]
        c = b["nets"][n]["cls"] if n else 0
        g = self._grp.get(c)
        if g is None:
            rows = tuple(sorted((tuple(r["layers"]), r["rid"], r["w_min"], r["pid_neck"] >= 0 and
                                 b["profiles"][r["pid_neck"]]["width"], r["clr"], r["hclr"])
                                for r in b["trackrules"] if r["cls"] == c))
            own = any(pc["a"] == c or pc["b"] == c for pc in b["pairclr"]) or any(
                cr["type"] in ("clearance", "hole_clearance") and any(
                    t[0] != "*" and c in t[0] or t[2] != "*" and c in t[2] for t in cr["terms"])
                for cr in b.get("crules", []))
            ncs = b.get("class_nc_clr", [])
            g = (rows, ncs[c] if c < len(ncs) else None, c if own else -1)
            self._grp[c] = g
            if g not in self.group_cls or c < self.group_cls[g]:
                self.group_cls[g] = c
            L0 = self.c.side_layer
            pr = self.track_profile_cls(L0, self.regions_of(Point(*self.centre), L0), c)
            self.group_w[g] = pr[0] if pr else 0
        return g

    def pair(self, typ, layer, A, B):
        key = (typ, layer, A, B)
        v = self.memo.get(key)
        if v is None:
            v = pair_value(self.c.b, typ, layer, Item(A[0], A[1], A[2]), Item(B[0], B[1], B[2]), A[3], B[3])
            self.memo[key] = v
        ov = self.override.get(typ)
        if ov is not None:
            v = min(v, ov)
        return v


# ================================================================================================ obstacles, gates

def ball_cores(ctx, rules, q, layer):
    p = ctx.b["pads"][q]
    cores = []
    for cu in p["cu"]:
        if cu["layer"] != layer:
            continue
        s = cu["shape"]
        kinds = frozenset({"pad", p["attr"] if p["attr"] in ("smd", "pth", "npth") else "smd"})
        geom = None if s[0] == "C" else core_geom(s)
        r = s[3] if s[0] == "C" else (s[5] if s[0] == "K" else s[1])
        cx, cy = (s[1], s[2]) if s[0] == "C" else (p["x"], p["y"])
        regs = rules.regions_of(Point(cx, cy).buffer(max(r, 1)), layer)
        ncls = ctx.b["nets"][p["net"]]["cls"] if p["net"] else 0
        cores.append((geom, cx, cy, r, "clearance", cu["clr"], ncls, kinds, regs))
    return cores


def hole_cores(ctx, pid, layer):
    p = ctx.b["pads"][pid]
    out = []
    if p["attr"] not in ("pth", "npth"):
        return out
    for h in ctx.b["holes"]:
        if h["pid"] == pid and h["ltop"] <= layer <= h["lbot"] and h["shape"][0] == "C":
            s = h["shape"]
            out.append((None, s[1], s[2], s[3], "hole_clearance", h["hclr"], 0, frozenset({"pad", p["attr"]}),
                        frozenset()))
    return out


def via_cores(rules, x, y, dia, drill, vclr, vhclr, vcls, layer):
    regs = rules.regions_of(Point(x, y).buffer(dia / 2.0), layer)
    return [(None, x, y, (drill + 1) // 2, "hole_clearance", vhclr, vcls, frozenset({"via"}), regs),
            (None, x, y, (dia + 1) // 2, "clearance", vclr, vcls, frozenset({"via"}), regs)]


def keepout_radius(rules, layer, t_regs, t_own, t_hown, core, tcls=None):
    geom, cx, cy, r, ctype, own, ocls, okinds, oregs = core
    if ctype == "edge":
        return r + own          # copper-to-edge clearance of the track's row
    if tcls is not None:        # NETW: a track of class tcls
        typ, to = ("clearance", t_own) if ctype == "clearance" else ("hole_clearance", t_hown)
        return r + rules.clr_cls(typ, layer, t_regs, to, ocls, okinds, oregs, own, tcls)
    if ctype == "clearance":
        c = rules.clr("clearance", layer, t_regs, t_own, ocls, okinds, oregs, own)
    else:
        c = rules.clr("hole_clearance", layer, t_regs, t_hown, ocls, okinds, oregs, own)
    return r + c


def kfit(L, w, ctt):
    if L + 2 * EPS - w < -1e-6:
        return 0
    return int(math.floor((L + 2 * EPS - w + 1e-6) / (w + ctt - EPS))) + 1


def obstacle_gap(o1, o2, rules, layer, prof, t_regs, tcls=None):
    w, own, hown = prof
    best = None
    for c1 in o1["cores"]:
        R1 = keepout_radius(rules, layer, t_regs, own, hown, c1, tcls)
        for c2 in o2["cores"]:
            R2 = keepout_radius(rules, layer, t_regs, own, hown, c2, tcls)
            if c1[0] is None and c2[0] is None:
                d = math.hypot(c1[1] - c2[1], c1[2] - c2[2]) - c1[3] - c2[3]
            else:
                g1 = c1[0] if c1[0] is not None else Point(c1[1], c1[2])
                g2 = c2[0] if c2[0] is not None else Point(c2[1], c2[2])
                d = g1.distance(g2) - c1[3] - c2[3]
            L = d - (R1 - c1[3]) - (R2 - c2[3])
            if best is None or L < best:
                best = L
    return best


class LayerGraph:
    def __init__(self, ctx, rules, layer, obstacles, conn_pairs):
        self.layer = layer
        self.ctx = ctx
        x0, y0, x1, y1 = ctx.fbox
        g = ctx.pmin
        X0, Y0, X1, Y1 = x0 - g, y0 - g, x1 + g, y1 + g
        step = g / 2.0
        dpts = []
        nxs = int(math.ceil((X1 - X0) / step))
        nys = int(math.ceil((Y1 - Y0) / step))
        for i in range(nxs + 1):
            u = X0 + (X1 - X0) * i / nxs
            dpts.append((u, Y0))
            dpts.append((u, Y1))
        for j in range(1, nys):
            v = Y0 + (Y1 - Y0) * j / nys
            dpts.append((X0, v))
            dpts.append((X1, v))
        self.obs = list(obstacles)
        # outside points beyond the board outline or within edge clearance of an Edge.Cuts item are not exits: they
        # become edge obstacles (gates to them measure the copper-to-edge room)
        outl, edge = ctx.edge_env()
        tr = trackrule(ctx.b, rules.ref_cls, layer, frozenset())
        eclr = tr["eclr"] if tr else 0
        prof = rules.track_profile(layer, frozenset())
        hw = prof[0] / 2.0 if prof else 0.0
        for (u, v) in dpts:
            x, y = ctx.to_board(u, v)
            pt = Point(x, y)
            out = bool(outl) and not any(o.contains(pt) for o in outl)
            if out or (edge is not None and edge.distance(pt) < eclr + hw + EPS):
                core = (edge if edge is not None else pt, x, y, 0, "edge", eclr, 0, frozenset(), frozenset())
                self.obs.append({"pos": (x, y), "cores": [core], "net": -1, "kind": "edge"})
            else:
                self.obs.append({"pos": (x, y), "cores": [], "net": -1, "kind": "dummy"})
        P = np.array([o["pos"] for o in self.obs], dtype=float)
        tri = Delaunay(P)
        S = tri.simplices
        nt = len(S)
        emap = defaultdict(list)
        for t in range(nt):
            for e in range(3):
                i, j = S[t][(e + 1) % 3], S[t][(e + 2) % 3]
                emap[(min(i, j), max(i, j))].append((t, S[t][e]))
        parent = list(range(nt))
        merged_diag = {}

        def circum(t):
            ia, ib, ic = S[t]
            ax, ay = P[ia]
            bx, by = P[ib]
            cx_, cy_ = P[ic]
            d = 2 * (ax * (by - cy_) + bx * (cy_ - ay) + cx_ * (ay - by))
            if abs(d) < 1e-9:
                return None
            ux = ((ax * ax + ay * ay) * (by - cy_) + (bx * bx + by * by) * (cy_ - ay) + (cx_ * cx_ + cy_ * cy_) * (ay - by)) / d
            uy = ((ax * ax + ay * ay) * (cx_ - bx) + (bx * bx + by * by) * (ax - cx_) + (cx_ * cx_ + cy_ * cy_) * (bx - ax)) / d
            return (ux, uy, math.hypot(ax - ux, ay - uy))

        cc = [circum(t) for t in range(nt)]
        taken = set()
        for (i, j), lst in emap.items():
            if len(lst) != 2:
                continue
            (t1, o1), (t2, o2) = lst
            if t1 in taken or t2 in taken or cc[t1] is None:
                continue
            ux, uy, R = cc[t1]
            dd = math.hypot(P[o2][0] - ux, P[o2][1] - uy)
            if abs(dd - R) <= max(2000.0, 1e-4 * R):
                taken.add(t1)
                taken.add(t2)
                parent[t2] = t1
                merged_diag[t1] = ((i, j), (min(o1, o2), max(o1, o2)))
        self.parent, self.S, self.emap, self.merged_diag, self.P = parent, S, emap, merged_diag, P
        self.conn = conn_pairs
        self.rules = rules
        self.gate_cache = {}

    def prof_at(self, x, y):
        regs = self.rules.regions_of(Point(x, y), self.layer)
        return self.rules.track_profile(self.layer, regs), regs

    def gate_cap(self, i, j):
        key = (min(i, j), max(i, j))
        v = self.gate_cache.get(key)
        if v is not None:
            return v
        oi, oj = self.obs[i], self.obs[j]
        if oi["kind"] == "dummy" or oj["kind"] == "dummy":
            v = (BIG, None)
        elif frozenset(key) in self.conn:
            v = (0, None)
        else:
            mx = (oi["pos"][0] + oj["pos"][0]) / 2.0
            my = (oi["pos"][1] + oj["pos"][1]) / 2.0
            prof, regs = self.prof_at(mx, my)
            if prof is None:
                v = (0, None)
            else:
                L = obstacle_gap(oi, oj, self.rules, self.layer, prof, regs)
                v = (kfit(L, prof[0], self.rules.clr("clearance", self.layer, regs, prof[1], self.rules.ref_cls,
                                                     frozenset({"track"}), regs, prof[1])), L)
        self.gate_cache[key] = v
        return v

    def gate_room(self, i, j, gk):
        """NETW: (room L, width, track-to-track clearance) of gate (i, j) for the nets of width group gk, with
        that group's class profile at the gate midpoint; L = "inf" (gate to the outside) or "zero" (no track)"""
        key = (min(i, j), max(i, j), gk)
        v = self.room_cache.get(key)
        if v is not None:
            return v
        oi, oj = self.obs[i], self.obs[j]
        if oi["kind"] == "dummy" or oj["kind"] == "dummy":
            v = ("inf", 0, 0)
        elif frozenset(key[:2]) in self.conn:
            v = ("zero", 0, 0)
        else:
            mx = (oi["pos"][0] + oj["pos"][0]) / 2.0
            my = (oi["pos"][1] + oj["pos"][1]) / 2.0
            regs = self.rules.regions_of(Point(mx, my), self.layer)
            gc = self.rules.group_cls[gk]
            prof = self.rules.track_profile_cls(self.layer, regs, gc)
            if prof is None:
                v = ("zero", 0, 0)
            else:
                L = obstacle_gap(oi, oj, self.rules, self.layer, prof, regs, tcls=gc)
                ctt = self.rules.clr_cls("clearance", self.layer, regs, prof[1], gc, frozenset({"track"}), regs,
                                         prof[1], gc)
                v = (L, prof[0], ctt)
        self.room_cache[key] = v
        return v

    def gate_cap_net(self, gate, gk, used):
        """NETW: tracks of group gk that still fit gate (i, j) after `used` nm of its room went to wider groups"""
        L, w, ctt = self.gate_room(gate[0], gate[1], gk)
        if L == "inf":
            return BIG
        if L == "zero":
            return 0
        return kfit(L - used.get(gate, 0.0), w, ctt)

    def build(self):
        nt = len(self.S)
        root = [self.parent[t] for t in range(nt)]
        tiles = sorted(set(root))
        tid = {t: k for k, t in enumerate(tiles)}
        ntile = len(tiles)
        cap = np.full(ntile, BIG, dtype=np.int64)
        for t1, (d1, d2) in self.merged_diag.items():
            cap[tid[t1]] = min(self.gate_cap(*d1)[0], self.gate_cap(*d2)[0])
        sink = np.zeros(ntile, dtype=bool)
        vt = defaultdict(set)
        for t in range(nt):
            T = tid[root[t]]
            for v in self.S[t]:
                vt[v].add(T)
                if self.obs[v]["kind"] == "dummy":
                    sink[T] = True
        arcs = []
        for (i, j), lst in self.emap.items():
            if len(lst) != 2:
                continue
            (t1, _), (t2, _) = lst
            T1, T2 = tid[root[t1]], tid[root[t2]]
            if T1 == T2:
                continue
            c = self.gate_cap(i, j)[0]
            if c > 0:
                arcs.append((T1, T2, c, (i, j)))
        self.ntile, self.cap, self.sink, self.vt, self.arcs = ntile, cap, sink, vt, arcs
        if NET_GATES:
            # every inter-tile gate (also those the reference class does not fit) and the two diagonal gates of
            # each merged tile, for joint_flow_net
            self.room_cache = {}
            self.diag_of = {tid[t1]: (tuple(sorted(d1)), tuple(sorted(d2))) for t1, (d1, d2) in self.merged_diag.items()}
            edges, pair_gates = [], defaultdict(list)
            for (i, j), lst in self.emap.items():
                if len(lst) != 2:
                    continue
                (t1, _), (t2, _) = lst
                T1, T2 = tid[root[t1]], tid[root[t2]]
                if T1 == T2:
                    continue
                edges.append((T1, T2, (i, j)))
                pair_gates[(T1, T2)].append((i, j))
                pair_gates[(T2, T1)].append((i, j))
            self.edges, self.pair_gates = edges, pair_gates
        tv = defaultdict(list)
        for v, ts in vt.items():
            if self.obs[v]["kind"] == "dummy":
                for T in ts:
                    tv[T].append(self.obs[v]["pos"])
        self.exit_pos = {T: (sum(p[0] for p in ps) / len(ps), sum(p[1] for p in ps) / len(ps)) for T, ps in tv.items()}
        return self


# ================================================================================================ vias

def via_spec(ctx, rules, sid, vcls):
    b = ctx.b
    regs = rules.regions_of(Point(*rules.centre), 0)
    vr = viarule(b, vcls, sid, regs)
    rc = vcls
    if vr is None:
        vr = viarule(b, 0, sid, regs)
        rc = 0
    ov = rules.via_override.get(sid)
    if vr is not None and ov is not None and ov[0] < vr["dia"]:
        vr = dict(vr, dia=ov[0], drill=min(vr["drill"], ov[1]))
    if vr is not None and ctx.B.minvia:
        # PCBR_BGA_MINVIA: the VIAMIN row of the row's class and span in the highest-rid region at the array centre
        mv = None
        for m in ctx.B.minvia:
            if m["cls"] == rc and m["sid"] == sid and m["rid"] in regs and (mv is None or m["rid"] > mv["rid"]):
                mv = m
        if mv is not None and (mv["dia"] < vr["dia"] or mv["drill"] < vr["drill"]):
            vr = dict(vr, dia=min(vr["dia"], mv["dia"]), drill=min(vr["drill"], mv["drill"]))
            rules.minvia_used[(vcls, sid)] = (vr["dia"], vr["drill"])
    if vr is not None and CRULE_VIA and b["spans"][sid]["kind"] == "through":
        cv = crule_via_min(b, rc, regs)
        if cv is not None and cv[0] <= vr["dia"] and cv[1] <= vr["drill"] and cv != (vr["dia"], vr["drill"]):
            vr = dict(vr, dia=cv[0], drill=cv[1])
            rules.minvia_used[(vcls, sid)] = cv
    return vr


def crule_via_min(b, cls, regs):
    """PCBR_ESC_CRULEVIA: the smallest through padstack (dia, drill) the single-item via rules (via_diameter /
    hole_size / annular_width CRULEs with a min and region / class terms, A8: the last match wins) allow for a via of
    class `cls` in regions `regs`; a quantity no such rule sets keeps the board minimum. None when no area- or
    class-scoped via rule matches (a rule without terms is already the board's own minimum, S0's VIAMIN)."""
    it = Item(cls, ("via",), regs)
    vals = {}
    for cr in b.get("crules", []):
        if cr["type"] not in ("via_diameter", "hole_size", "annular_width") or cr.get("min") is None:
            continue
        if not cr["terms"] or not any(_part_ok(ac, al, it) for (ac, al, _bc, _bl) in cr["terms"]):
            continue
        vals[cr["type"]] = int(cr["min"])
    if not vals:
        return None
    rr = b["rules"]
    drill = vals.get("hole_size", rr.get("min_through_drill", 0))
    dmin = vals.get("via_diameter", rr.get("min_via_diameter", 0))
    amin = vals.get("annular_width", rr.get("min_annular", 0))
    if drill <= 0:
        return None
    return max(dmin, drill + 2 * amin), drill


def via_size_ok(b, sid, vs):
    """relation 6 at the board minimums (as Checker::legal_via's ViaSize, error severity only): the escape
    padstack of span sid is not below the minimum diameter, drill or annular ring. H24: the µvia row 250/100 has a
    75 um ring against min_annular 100, so every planned µvia was refused at realisation."""
    rr = b["rules"]
    micro = b["spans"][sid]["kind"] == "micro"
    sev = lambda k: rr.get(k, 2) == 2
    # a custom via_diameter / hole_size / annular_width rule replaces the board minimum where it matches (WREN:
    # hole_size 200 um under the FPGA against min_through_drill 300); the span is refused only below the most
    # permissive minimum any rule allows, so this test never refuses what the checker accepts
    def lo(typ, board_min):
        mins = [cr["min"] for cr in b.get("crules", []) if cr["type"] == typ and cr.get("min") is not None]
        return min([board_min] + mins)
    if sev("sev_via_diameter") and vs["dia"] < lo("via_diameter", rr.get("min_uvia_diameter" if micro else "min_via_diameter", 0)):
        return False
    if sev("sev_drill_out_of_range") and vs["drill"] < lo("hole_size", rr.get("min_uvia_drill" if micro else "min_through_drill", 0)):
        return False
    if sev("sev_annular_width") and (vs["dia"] - vs["drill"]) // 2 < lo("annular_width", rr.get("min_annular", 0)):
        return False
    return True


def stacks_to(ctx, target, fewest_objects=False, skip=()):
    """chain of allowed spans from L0 to `target` with the fewest occupied layers (or, fewest_objects, the fewest
    via objects, A1): (span ids, occupied layers) or None. Spans in `skip` are not used."""
    b = ctx.b
    L0 = ctx.side_layer
    spans = b["spans"]
    h = [(0, 0, L0, ())]
    seen = {}
    while h:
        occ, nobj, cur, chain = heapq.heappop(h)
        if cur == target:
            return list(chain), sorted(set(l for s in chain for l in range(spans[s]["top"], spans[s]["bot"] + 1)))
        if seen.get(cur, (1e9, 1e9)) <= (occ, nobj):
            continue
        seen[cur] = (occ, nobj)     # (first key, second key) of the heap order
        for sid, s in enumerate(spans):
            if cur not in (s["top"], s["bot"]) or sid in skip:
                continue
            for land in range(min(s["top"], s["bot"]), max(s["top"], s["bot"]) + 1):
                if abs(land - L0) <= abs(cur - L0):
                    continue
                ch = chain + (sid,)
                occl = len(set(l for x in ch for l in range(spans[x]["top"], spans[x]["bot"] + 1)))
                heapq.heappush(h, (len(ch), occl, land, ch) if fewest_objects else (occl, len(ch), land, ch))
    return None


def shape_geom(s):
    """shapely geometry of a FORMAT.md shape (core grown by its radius)."""
    k = s[0]
    if k == "C":
        return Point(s[1], s[2]).buffer(s[3], quad_segs=32)
    if k == "K":
        _, ax, ay, bx, by, r = s
        if ax == bx and ay == by:
            return Point(ax, ay).buffer(r, quad_segs=32)
        return LineString([(ax, ay), (bx, by)]).buffer(r, quad_segs=32)
    if k == "P":
        g = Polygon(s[2])
        return g.buffer(s[1], quad_segs=32) if s[1] > 0 else g
    if k == "G":
        g = Polygon(s[2][0], s[2][1:])
        if not g.is_valid:
            g = g.buffer(0)
        return g.buffer(s[1], quad_segs=32) if s[1] > 0 else g
    raise ValueError(k)


def pre_near(ctx, rules):
    """SEE (--pre): the copper so far near one array, inside its box grown by PRE_GROW ball pitches.
    vias: placer via entries (pre=True, plane=True, no balls; ViaPlacer.pre_fixed copies them into every placement as
    fixed vias), the padstack as written, the clearances of the via's VIARULE row (class of its net, else class 0, else
    the board rules), occupied layers = its span. tracks: one dict per track (layer, net, class, half width, own
    clearance = max(profile, TRACKRULE row), hole clearance of the row, regions, shapely capsule and centre line, and the
    build_layer sample pieces: points at most half a ball pitch apart, each with its piece of the centre line)."""
    B, b = ctx.B, ctx.b
    rr = b["rules"]
    L0 = ctx.side_layer
    grow = PRE_GROW * ctx.pmin
    bx0, by0, bx1, by1 = ctx.board_box()
    vias, tracks = [], []
    for v in B.pre["vias"]:
        if not ctx.in_fbox(v["x"], v["y"], grow + v["dia"] / 2.0):
            continue
        sid = v["sid"]
        sp = b["spans"][sid]
        net = v["net"]
        ncls = b["nets"][net]["cls"] if net else 0
        regs = rules.regions_of(Point(v["x"], v["y"]).buffer(max(v["dia"] / 2.0, 1.0)), L0)
        vr = viarule(b, ncls, sid, regs) or viarule(b, 0, sid, regs)
        vias.append({"x": v["x"], "y": v["y"], "net": net, "dia": v["dia"], "drill": v["drill"],
                     "h2h": vr["h2h"] if vr else rr.get("hole_to_hole", 0),
                     "clr": vr["clr"] if vr else rr.get("min_clearance", 0),
                     "hclr": vr["hclr"] if vr else rr.get("hole_clearance", 0),
                     "chain": [sid], "occ": list(range(min(sp["top"], sp["bot"]), max(sp["top"], sp["bot"]) + 1)),
                     "balls": [], "inpad": False, "plane": True, "cls": ncls, "regs": regs, "target": None,
                     "site": "pre", "key": (round(v["x"] / 1000.0), round(v["y"] / 1000.0)), "tk": {}, "pre": True})
    step = ctx.pmin / 2.0
    for t in B.pre["tracks"]:
        (ax, ay), (bx_, by_) = t["a"], t["b"]
        hw = t["width"] / 2.0
        m = grow + hw
        if max(ax, bx_) < bx0 - m or min(ax, bx_) > bx1 + m or max(ay, by_) < by0 - m or min(ay, by_) > by1 + m:
            continue
        net = t["net"]
        ncls = b["nets"][net]["cls"] if net else 0
        line = LineString([(ax, ay), (bx_, by_)]) if (ax, ay) != (bx_, by_) else Point(ax, ay)
        regs = rules.regions_of(line.buffer(max(hw, 1.0)), t["layer"])
        tr = trackrule(b, ncls, t["layer"], regs)
        pc = b["profiles"][t["pid"]]["clr"] if 0 <= t["pid"] < len(b["profiles"]) else 0
        ln = math.hypot(bx_ - ax, by_ - ay)
        n = max(1, int(math.ceil(ln / step)))
        pieces = []
        for i in range(n + 1):
            s0, s1, s = max(0.0, (i - 0.5) / n), min(1.0, (i + 0.5) / n), i / float(n)
            p = (ax + s * (bx_ - ax), ay + s * (by_ - ay))
            pa = (ax + s0 * (bx_ - ax), ay + s0 * (by_ - ay))
            pb = (ax + s1 * (bx_ - ax), ay + s1 * (by_ - ay))
            pieces.append((p, LineString([pa, pb]) if ln > 0 else Point(ax, ay)))
            if ln <= 0:
                break
        tracks.append({"layer": t["layer"], "net": net, "cls": ncls, "hw": hw, "a": (ax, ay), "b": (bx_, by_),
                       "clr": max(pc, tr["clr"] if tr else 0), "hclr": tr["hclr"] if tr else rr.get("hole_clearance", 0),
                       "regs": regs, "line": line, "geom": shape_geom(("K", ax, ay, bx_, by_, hw)),
                       "bbox": (min(ax, bx_) - hw, min(ay, by_) - hw, max(ax, bx_) + hw, max(ay, by_) + hw),
                       "pieces": pieces})
    return {"vias": vias, "tracks": tracks}


class StaticSites:
    """Static items near an array (pad copper on every layer, pad holes, mask apertures, V keepouts) for the via
    site test: copper and hole clearance by the A8 pair rule, hole-to-hole, mask-to-copper, via-in-pad. SEE: the
    tracks of the copper so far (pre_near) are copper items too (attr "track": track kinds, no via-in-pad test)."""

    def __init__(self, ctx, rules):
        from shapely.strtree import STRtree
        self.c = ctx
        self.rules = rules
        b = ctx.b
        rr = b["rules"]
        self.mask_clr = rr.get("mask_to_copper", 0) if rr.get("sev_solder_mask_bridge", 2) == 2 else None
        self.sev_hclr = rr.get("sev_hole_clearance", 2) == 2
        self.sev_h2h = rr.get("sev_hole_to_hole", 2) == 2
        grow = 2.0 * ctx.pmin + 1e6
        self.items = []
        geoms = []
        for pid, p in enumerate(b["pads"]):
            if not ctx.in_fbox(p["x"], p["y"], grow):
                continue
            ncls = b["nets"][p["net"]]["cls"] if p["net"] else 0
            vip = bool(b["fps"][p["fp"]]["vip"])
            attr = p["attr"] if p["attr"] in ("smd", "pth", "npth") else "smd"
            for cu in p["cu"]:
                g = shape_geom(cu["shape"])
                self.items.append(("cu", cu["layer"], p["net"], ncls, cu["clr"], cu["hclr"], attr, vip, pid, g))
                geoms.append(g)
            for mk in p.get("mask", []):
                g = shape_geom(mk["shape"])
                self.items.append(("mask", mk["layer"], p["net"], ncls, 0, 0, attr, vip, pid, g))
                geoms.append(g)
        for h in b["holes"]:
            s = h["shape"]
            x, y = (s[1], s[2])
            if not ctx.in_fbox(x, y, grow):
                continue
            g = shape_geom(s)
            self.items.append(("hole", (h["ltop"], h["lbot"]), h["net"], 0, h["hclr"], h.get("h2h", 0), "pth" if h["plated"] else "npth", False, h["pid"], g))
            geoms.append(g)
        for k in b.get("keepouts", []):
            if "V" not in k["flags"]:
                continue
            poly = k["poly"]
            try:
                g = Polygon(poly[0], poly[1:])
                if not g.is_valid:
                    g = g.buffer(0)
            except Exception:
                continue
            self.items.append(("ko", set(k["layers"]), 0, 0, 0, 0, "", False, -1, g))
            geoms.append(g)
        for t in (getattr(ctx, "pre", None) or {}).get("tracks", ()):
            # SEE: a track of the copper so far, copper of its net on its layer
            self.items.append(("cu", t["layer"], t["net"], t["cls"], t["clr"], t["hclr"], "track", False, -1, t["geom"]))
            geoms.append(t["geom"])
        self.tree = STRtree(geoms) if geoms else None
        self.regs = {}
        # bounding boxes, and an upper bound of every clearance the site test can ask for: an item whose box is
        # farther from the via land's box than that cannot refuse the site and is skipped (same answers and the
        # same refusal reasons, without its polygon distances)
        self.bounds = [it[9].bounds for it in self.items]
        vals = [rr.get(k, 0) or 0 for k in ("min_clearance", "hole_clearance", "hole_to_hole", "mask_to_copper")]
        vals += [it[4] for it in self.items] + [it[5] for it in self.items]
        vals += [v for r in b["viarules"] for v in (r["clr"], r["hclr"], r["h2h"])]
        vals += [v for r in b["trackrules"] for v in (r["clr"], r["hclr"])]
        vals += [cr["min"] for cr in b.get("crules", []) if cr.get("min") is not None]
        vals += [pc["clr"] for pc in b.get("pairclr", [])] + [v for v in b.get("class_nc_clr", []) if v is not None]
        self.reach_clr = max(vals) + SITE_MARGIN + 2000

    def _regs(self, i, layer):
        key = (i, layer)
        r = self.regs.get(key)
        if r is None:
            r = self.rules.regions_of(self.items[i][9], layer)
            self.regs[key] = r
        return r

    def via_ok(self, x, y, vs, net, vcls, layers, why, own=None):
        """own (VIPNOFIT): the ball pad the via is centred on with its VIPIN padstack (ViaPlacer._fits); the same-net
        via-in-pad refusal skips that pad only (the checker's grant, Board::vip_grant). None: as before."""
        if self.tree is None:
            return True
        rules = self.rules
        dia, drill = vs["dia"], vs["drill"]
        land = Point(x, y).buffer(dia / 2.0, quad_segs=32)
        hole = Point(x, y).buffer(drill / 2.0, quad_segs=32)
        reach = max(dia / 2.0 + 1.0e6, 0)
        ids = self.tree.query(Point(x, y).buffer(reach))
        lset = set(layers)
        outer = {0, self.c.nl - 1}
        vregs_of = {}
        r_ = dia / 2.0
        lx0, ly0, lx1, ly1 = x - r_, y - r_, x + r_, y + r_
        far = self.reach_clr
        for i in ids:
            ix0, iy0, ix1, iy1 = self.bounds[i]
            gx = max(0.0, ix0 - lx1, lx0 - ix1)
            gy = max(0.0, iy0 - ly1, ly0 - iy1)
            if gx * gx + gy * gy >= far * far:
                continue
            kind, lay, inet, icls, iclr, ihclr, attr, vip, pid, g = self.items[i]
            same = bool(net) and inet == net
            if kind == "cu":
                if lay not in lset:
                    continue
                d = g.distance(land)
                if same:
                    if lay in outer and not vip and d <= 0.0 and attr != "track" and (own is None or pid != own):
                        why["via in pad"] += 1
                        return False
                    continue
                vregs = vregs_of.get(lay)
                if vregs is None:
                    vregs = vregs_of[lay] = rules.regions_of(land, lay)
                c = rules.pair("clearance", lay, (vcls, frozenset({"via"}), vregs, vs["clr"]),
                               (icls, frozenset({"track"}) if attr == "track" else frozenset({"pad", attr}),
                                self._regs(i, lay), iclr))
                if d < c + SITE_MARGIN:
                    why["via-pad clearance" if attr != "track" else "via-track clearance (pre)"] += 1
                    return False
                # via hole vs pad copper (hole clearance)
                if self.sev_hclr:
                    hc = max(vs.get("hclr", 0), ihclr)
                    if g.distance(hole) < hc + SITE_MARGIN:
                        why["hole-pad clearance" if attr != "track" else "hole-track clearance (pre)"] += 1
                        return False
            elif kind == "mask":
                if self.mask_clr is None or lay not in lset or same:
                    continue
                if g.distance(land) < self.mask_clr + SITE_MARGIN:
                    why["mask"] += 1
                    return False
            elif kind == "hole":
                lt, lb = lay
                if not any(lt <= l <= lb for l in lset):
                    continue
                d = g.distance(hole)
                h2h = max(vs.get("h2h", 0), ihclr)
                if self.sev_h2h and d < h2h + SITE_MARGIN:
                    why["hole-to-hole"] += 1
                    return False
                if not same and self.sev_hclr and g.distance(land) < max(vs.get("hclr", 0), iclr) + SITE_MARGIN:
                    why["via-hole clearance"] += 1
                    return False
                if d <= 0.0:
                    why["hole overlap"] += 1
                    return False
            elif kind == "ko":
                if not (lay & lset):
                    continue
                if g.intersection(land).area > 1.0:
                    why["keepout"] += 1
                    return False
        return True

    def stub_ok(self, lines, hw, net, t_cls, t_regs, t_own, t_hown, layer, why):
        """STUB_HOLE: an L0 stub (centre lines, half width hw, track class t_cls) keeps the A8 pair clearance
        from static pad copper of other nets on its layer and the hole clearance from pad holes through the layer"""
        TA = (t_cls, frozenset({"track"}), t_regs, t_own)
        TH = (t_cls, frozenset({"track"}), t_regs, t_hown)
        if self.tree is None or not lines:
            return True
        rules = self.rules
        x0 = min(ln.bounds[0] for ln in lines)
        y0 = min(ln.bounds[1] for ln in lines)
        x1 = max(ln.bounds[2] for ln in lines)
        y1 = max(ln.bounds[3] for ln in lines)
        far = self.reach_clr + hw
        ml = lines[0] if len(lines) == 1 else MultiLineString([list(ln.coords) for ln in lines])
        for i in self.tree.query(sbox(x0 - far, y0 - far, x1 + far, y1 + far)):
            kind, lay, inet, icls, iclr, ihclr, attr, vip, pid, g = self.items[i]
            if net and inet == net:
                continue
            if kind == "cu":
                if lay != layer:
                    continue
                c = rules.pair("clearance", layer, TA, (icls, frozenset({"track"}) if attr == "track"
                                                         else frozenset({"pad", attr}), self._regs(i, layer), iclr))
                if g.distance(ml) < hw + c:
                    why["stub-pad clearance"] += 1
                    return False
            elif kind == "hole":
                lt, lb = lay
                if not (lt <= layer <= lb) or not self.sev_hclr:
                    continue
                c = rules.pair("hole_clearance", layer, TH, (0, frozenset({"pad", attr}), frozenset(), iclr))
                if g.distance(ml) < hw + c:
                    why["stub-hole clearance"] += 1
                    return False
        return True


class ThermalSpokes:
    """Relation 8 near one array, for the via site test: the bare-fill spokes (corridor m..t, radius spoke_w / 2)
    of THERMAL records whose relief keeps >= min_spokes of them. As Checker::thermal_status counts them, with
    knockouts = copper of other nets grown by max(zone clearance, the item's):
      - a spoke's strip is added unless the knockouts close the fill's min-width opening at its test point t
        (sampled: some disc of radius min width / 2 holding t clears the knockouts and the pad's relief);
      - a spoke lives if its strip is added and every cross-section between m and t keeps a free run >= the
        zone's min width (sampled every ~25 um along, 10 um across);
      - KiCad 9's count (`fed`): fill = live spokes when they reach min_spokes, else the added strips over the
        pad outline when some spoke lives, else 0 (the strips are islands); manual spokes = same-net tracks from
        the pad into the fill (here: an array ball of the zone's net whose dogbone via stands in the fill). No
        fill and no island = no starved relief (the pad is left to the router). A knockout that only narrows a
        spoke does not starve a relief."""

    def __init__(self, ctx):
        b = ctx.b
        self.sp = []          # per spoke: dict
        self.need = {}        # relief -> (spokes, min_spokes)
        self.of = defaultdict(list)   # relief -> spoke indices
        self.cell = defaultdict(list)
        self.rel = {}                 # relief -> (pad id, gap, pad copper on the relief's layer)
        for ti, th in enumerate(b.get("thermals", [])):
            p = b["pads"][th["pid"]]
            if not ctx.in_fbox(p["x"], p["y"], 2.0e6):
                continue
            av = [si for si, sp in enumerate(th["spokes"]) if sp["avail"]]
            if len(av) < th["min_spokes"]:
                continue
            z = b["zones"][th["zid"]]
            r = float((th["spoke_w"] + 1) // 2)
            self.need[ti] = (len(av), th["min_spokes"])
            cu = [shape_geom(c["shape"]) for c in p["cu"] if c["layer"] == th["layer"]]
            self.rel[ti] = (th["pid"], th["gap"], unary_union(cu) if cu else Point(p["x"], p["y"]))
            for si in av:
                sp = th["spokes"][si]
                m = np.array(sp["m"], dtype=float)
                t = np.array(sp["t"], dtype=float)
                L = float(np.hypot(*(t - m)))
                ax = (t - m) / L if L > 0 else np.array([1.0, 0.0])
                nx = np.array([-ax[1], ax[0]])
                na = max(3, int(math.ceil(L / 25000.0)) + 1)
                nu = max(5, int(math.ceil(2 * r / 10000.0)) + 1)
                k = len(self.sp)
                self.sp.append({"ti": ti, "layer": th["layer"], "m": m, "t": t, "L": L, "a": ax, "n": nx, "r": r,
                                "s": np.linspace(0.0, L, na), "u": np.linspace(-r, r, nu), "du": 2 * r / (nu - 1),
                                "zclr": z["clr"], "znet": z["net"], "minw": z["min_width"],
                                "rho": z["min_width"] / 2.0 - 1000.0})
                self.of[ti].append(k)
                pad = r + TH_REACH
                for ix in range(int((min(m[0], t[0]) - pad) // 1e6), int((max(m[0], t[0]) + pad) // 1e6) + 1):
                    for iy in range(int((min(m[1], t[1]) - pad) // 1e6), int((max(m[1], t[1]) + pad) // 1e6) + 1):
                        self.cell[(ix, iy)].append(k)

    def _near(self, x, y):
        return self.cell.get((int(x // 1e6), int(y // 1e6)), ())

    def via_kos(self, x, y, R, clr, layers, net):
        out = {}
        for k in self._near(x, y):
            sp = self.sp[k]
            if sp["layer"] not in layers or (sp["znet"] == net and net):
                continue
            K = R + max(sp["zclr"], clr)
            if seg_point_dist(sp["m"], sp["t"], (x, y)) < sp["r"] + K or \
                    math.hypot(x - sp["t"][0], y - sp["t"][1]) < K + 2 * sp["rho"]:
                out.setdefault(k, []).append(((x, y), (x, y), K))
        return out

    def seg_kos(self, a, b, hw, clr, layer, net):
        out = {}
        ks = set(self._near(*a)) | set(self._near(*b))
        for k in ks:
            sp = self.sp[k]
            if sp["layer"] != layer or (sp["znet"] == net and net):
                continue
            K = hw + max(sp["zclr"], clr)
            if seg_seg_dist(sp["m"], sp["t"], a, b) < sp["r"] + K or seg_point_dist(a, b, sp["t"]) < K + 2 * sp["rho"]:
                out.setdefault(k, []).append((tuple(a), tuple(b), K))
        return out

    def added(self, k, kos):
        sp = self.sp[k]
        if not kos:
            return True
        rho = sp["rho"]
        pid, gap, pg = self.rel[sp["ti"]]
        for i in range(17):
            if i == 0:
                c = sp["t"]
            else:
                th_ = 2 * math.pi * (i - 1) / 16.0
                c = sp["t"] + rho * np.array([math.cos(th_), math.sin(th_)])
            if pg.distance(Point(c[0], c[1])) < gap + rho - 1000.0:
                continue
            if all(seg_point_dist(a, b, c) >= K + rho for (a, b, K) in kos):
                return True
        return False

    def alive(self, k, kos):
        """spoke k with these knockouts [(core a, core b, radius)] keeps a free run >= min width on every
        cross-section (its strip added is tested by `added`)"""
        if not kos:
            return True
        sp = self.sp[k]
        # sample points: along s (rows) x across u (columns), board coordinates
        P = sp["m"][None, None, :] + sp["s"][:, None, None] * sp["a"][None, None, :] + \
            sp["u"][None, :, None] * sp["n"][None, None, :]
        cov = np.zeros(P.shape[:2], dtype=bool)
        for (a, b, K) in kos:
            a = np.asarray(a, dtype=float)
            b = np.asarray(b, dtype=float)
            d = b - a
            dd = float(d @ d)
            if dd > 0:
                tt = np.clip(((P - a) @ d) / dd, 0.0, 1.0)
                Q = a + tt[..., None] * d
            else:
                Q = a
            cov |= np.hypot(P[..., 0] - Q[..., 0], P[..., 1] - Q[..., 1]) < K
        need = sp["minw"] - 10000.0
        edge = np.ones((cov.shape[0], 1), dtype=bool)
        for row in np.hstack([edge, cov, edge]):
            idx = np.flatnonzero(row)
            if (np.diff(idx) - 1).max() * sp["du"] < need:      # longest free run of this cross-section
                return False
        return True

    def fed(self, ti, kos_of, manual=0):
        """relief ti, with knockouts kos_of(k) per spoke and `manual` manual spokes, is not starved"""
        n_sp, mn = self.need[ti]
        add = live = 0
        for k in self.of[ti]:
            ko = kos_of(k)
            if self.added(k, ko):
                add += 1
                if self.alive(k, ko):
                    live += 1
        fill = live if live >= mn else (add if live >= 1 else 0)
        island = 0 if live >= 1 else add
        if fill + island == 0 or fill >= mn:
            return True
        n = fill + manual
        if n == 0:
            n = island
        return n >= mn

    def ok(self, vias, kos, manual_of=None):
        """the reliefs the knockouts `kos` reach stay unstarved with the vias already placed"""
        for ti in {self.sp[k]["ti"] for k in kos}:
            def kos_of(k):
                ko = list(kos.get(k, ()))
                for v in vias:
                    ko.extend(v.get("tk", {}).get(k, ()))
                return ko
            if not self.fed(ti, kos_of, manual_of(ti) if manual_of else 0):
                return False
        return True


def seg_point_dist(a, b, p):
    ax, ay = float(a[0]), float(a[1])
    dx, dy = float(b[0]) - ax, float(b[1]) - ay
    px, py = float(p[0]) - ax, float(p[1]) - ay
    dd = dx * dx + dy * dy
    t = 0.0 if dd == 0 else max(0.0, min(1.0, (px * dx + py * dy) / dd))
    return math.hypot(px - t * dx, py - t * dy)


def seg_seg_dist(a, b, c, d):
    """distance between segments ab and cd (0 when they cross)"""
    def orient(p, q, r):
        return (float(q[0]) - p[0]) * (float(r[1]) - p[1]) - (float(q[1]) - p[1]) * (float(r[0]) - p[0])
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if (o1 > 0) != (o2 > 0) and (o3 > 0) != (o4 > 0) and o1 * o2 < 0 and o3 * o4 < 0:
        return 0.0
    return min(seg_point_dist(a, b, c), seg_point_dist(a, b, d), seg_point_dist(c, d, a), seg_point_dist(c, d, b))


class ViaPlacer:
    def __init__(self, ctx, rules, use_inpad, bad_sites=None, vip_last=None):
        self.c = ctx
        self.rules = rules
        self.use_inpad = use_inpad
        # VIPNOFIT: the array's footprint is on the router's no-fit list (BoardData.vipin of its fid, {class: (span,
        # dia, drill)}); a ball's own pad is then its LAST candidate site (VIP_LAST_COST, pulled sites kept), for a
        # through via with the VIPIN padstack only. None / empty: as before.
        self.vip_last = vip_last or None
        self.bad = bad_sites or set()   # (ball pid, site key) pairs excluded by an earlier round
        b = ctx.b
        L0 = ctx.side_layer
        self.L0 = L0
        self.ball = {}
        for q in ctx.pids:
            p = b["pads"][q]
            c = pad_radius_circle([cu for cu in p["cu"] if cu["layer"] == L0])
            if c is None:
                cu = [cu for cu in p["cu"] if cu["layer"] == L0]
                if not cu:
                    continue
                bb = shape_bbox(cu[0]["shape"])
                c = ((bb[0] + bb[2]) / 2.0, (bb[1] + bb[3]) / 2.0, max(bb[2] - bb[0], bb[3] - bb[1]) / 2.0)
            ncls = b["nets"][p["net"]]["cls"] if p["net"] else 0
            regs = rules.regions_of(Point(c[0], c[1]).buffer(c[2]), L0)
            own = [cu["clr"] for cu in p["cu"] if cu["layer"] == L0][0]
            self.ball[q] = (c[0], c[1], c[2], p["net"], ncls, regs, own)
        # every static item near the array on every layer (balls, passives under the array, holes, masks)
        self.statics = StaticSites(ctx, rules)
        self.why = Counter()
        self.spec = Counter()
        self.occ = set(ctx.arr["idx"].values())
        self.site_kind = Counter()
        # relation 8 (THERMAL records): the bare-fill spokes of reliefs near the array (ThermalSpokes). A via and
        # its L0 stub may narrow spokes of a relief of another net, and kill some, only while the relief keeps
        # min_spokes of them; reliefs already short on the bare board are the board's own and left out.
        self.th = ThermalSpokes(ctx) if TH_SITES and b["rules"].get("sev_starved_thermal", 2) == 2 else None
        if self.th is not None and not self.th.sp:
            self.th = None
        # SEE: the copper so far near the array (pre_near), None without --pre
        self.pre = getattr(ctx, "pre", None)
        self.pre_l0 = [t for t in self.pre["tracks"] if t["layer"] == L0] if self.pre is not None else []
        self._pre_reach = {}

    def pre_fixed(self):
        """SEE: fresh copies of the standing vias (fixed entries of a placement, no balls yet); None without --pre"""
        if self.pre is None:
            return None
        return [dict(v, balls=[]) for v in self.pre["vias"]]

    def pre_reaches(self, k):
        """SEE: standing via k joins the ball layer to a zone of its own net (a layer of its span other than L0 where
        the net's zone outline holds the via centre, the test plane_target makes for a ball)"""
        r = self._pre_reach.get(k)
        if r is None:
            v = self.pre["vias"][k]
            pt = Point(v["x"], v["y"])
            r = self.L0 in v["occ"] and bool(v["net"]) and any(
                any(l in lays for l in v["occ"] if l != self.L0) and g.contains(pt)
                for lays, g in self.c.B.zones_of(v["net"]))
            self._pre_reach[k] = r
        return r

    def _pre_stub_ok(self, vias, q, lines, need, with_vias):
        """SEE: ball q's L0 stub (centre lines; need = its half width + own clearance, as stub_free) keeps clear of the
        copper so far of other nets: standing vias in `vias` (with_vias; a placed via is tested by stub_free itself) and
        tracks on L0 (half widths + the A8 pair clearance between the two tracks)"""
        net = self.ball[q][3]
        if with_vias:
            for v in vias:
                if not v.get("pre") or (v["net"] == net and net):
                    continue
                pt = Point(v["x"], v["y"])
                if min(ln.distance(pt) for ln in lines) < v["dia"] / 2.0 + need:
                    self.why["stub near a via (pre)"] += 1
                    return False
        if not self.pre_l0:
            return True
        pr = self.stub_prof(q)
        if pr is None:
            return True
        hw, own, _, tcls = pr
        bregs = self.ball[q][5]
        x0 = min(ln.bounds[0] for ln in lines)
        y0 = min(ln.bounds[1] for ln in lines)
        x1 = max(ln.bounds[2] for ln in lines)
        y1 = max(ln.bounds[3] for ln in lines)
        for t in self.pre_l0:
            if t["net"] == net and net:
                continue
            c = self.rules.pair("clearance", self.L0, (tcls, frozenset({"track"}), bregs, own),
                                (t["cls"], frozenset({"track"}), t["regs"], t["clr"]))
            m = hw + c
            tx0, ty0, tx1, ty1 = t["bbox"]
            if tx0 > x1 + m or tx1 < x0 - m or ty0 > y1 + m or ty1 < y0 - m:
                continue
            if min(ln.distance(t["line"]) for ln in lines) < hw + t["hw"] + c:
                self.why["stub near a track (pre)"] += 1
                return False
        return True

    def plane_target(self, q):
        b = self.c.b
        p = b["pads"][q]
        order = sorted(range(self.c.nl), key=lambda l: abs(l - self.L0))
        for l in order:
            if l == self.L0:
                continue
            for lays, g in self.c.B.zones_of(p["net"]):
                if l in lays and g.contains(Point(p["x"], p["y"])):
                    return l
        return self.c.nl - 1 if self.L0 == 0 else 0

    def site_ok(self, vias, x, y, vs, net, vcls, occ, own=None):
        rules = self.rules
        L0 = self.L0
        dia, drill = vs["dia"], vs["drill"]
        vregs = rules.regions_of(Point(x, y).buffer(dia / 2.0), L0)
        VA = (vcls, frozenset({"via"}), vregs, vs["clr"])
        if not self.statics.via_ok(x, y, vs, net, vcls, occ, self.why, own=own):
            return False
        for (lines, snet, need, sq) in getattr(self, "stubs", ()):
            if snet == net or not lines:
                continue
            d = min(ln.distance(Point(x, y)) for ln in lines)
            if d < dia / 2.0 + need:
                self.why["via near a stub"] += 1
                return False
            if STUB_HOLE and d < dia / 2.0 + need + 1e6 and \
                    d < drill / 2.0 + self.stub_hole_need(sq, vcls, vregs, vs["hclr"]):
                self.why["via hole near a stub"] += 1
                return False
        for v in vias:
            d = math.hypot(x - v["x"], y - v["y"])
            if d > 3 * self.c.pmin:
                continue
            if d < 1.0:
                self.why["site taken"] += 1
                return False
            h2h = rules.pair("hole_to_hole", L0, (vcls, frozenset({"via"}), vregs, vs["h2h"]),
                             (v["cls"], frozenset({"via"}), v["regs"], v["h2h"]))
            if d - drill / 2.0 - v["drill"] / 2.0 < h2h:
                self.why["hole-to-hole"] += 1
                return False
            if v["net"] != net or not net:
                c = rules.pair("clearance", L0, VA, (v["cls"], frozenset({"via"}), v["regs"], v["clr"]))
                if d - dia / 2.0 - v["dia"] / 2.0 < c:
                    self.why["via-via clearance"] += 1
                    return False
        return True

    def options(self, q, tgt, is_plane, nudge=False):
        """(chain options, candidate sites) of ball q, or None. Chains: plane balls the fewest via objects first
        (A1; a through via reaches every plane of the net), then the fewest occupied layers; signal balls the
        fewest occupied layers (inner routing room). Sites (x, y, cost, kind), cheapest first: in-pad, the four
        dogbone diagonals, depopulated grid sites 1 step away, the S2 sites beside them, and (E1) depopulated grid
        sites 2 steps away. nudge (E1, for balls the lattice sites leave without a via): each dogbone diagonal
        also shifted by 25-75 um, as the human does around passives under the array."""
        ctx, b, a = self.c, self.c.b, self.c.arr
        bx, by, br, net, ncls, bregs, bown = self.ball[q]
        opts = []
        skip = ()
        if VIA_SIZE_SKIP:
            if not hasattr(self, "_size_skip"):
                self._size_skip = {}
            skip = self._size_skip.get(ncls)
            if skip is None:
                skip = set()
                for sid in range(len(b["spans"])):
                    vs_ = via_spec(ctx, self.rules, sid, ncls)
                    if vs_ is not None and not via_size_ok(b, sid, vs_):
                        skip.add(sid)
                self._size_skip[ncls] = skip
        for fo in ((True, False) if is_plane else (False,)):
            st = stacks_to(ctx, tgt, fewest_objects=fo, skip=skip)
            if st is None or any(o[0] == st[0] for o in opts):
                continue
            vs_ = via_spec(ctx, self.rules, st[0][0], ncls)
            if vs_ is not None:
                opts.append((st[0], st[1], vs_))
        if not opts:
            return None
        cand = []
        if self.use_inpad and not self.vip_last:
            cand.append((bx, by, -1.0, "inpad"))
        dvx, dvy = ctx.side_dir(q)
        u, v = a["loc"][q]

        def add(du, dv, base, kd):
            x, y = ctx.to_board(u + du * a["px"], v + dv * a["py"])
            if kd not in ("diag", "inpad") and not self.stub_clear(q, (bx, by), (x, y)):
                self.why["stub crosses a ball"] += 1
                return
            dx, dy = x - bx, y - by
            nrm = math.hypot(dx, dy) or 1.0
            cand.append((x, y, base + 1.0 - (dx * dvx + dy * dvy) / nrm, kd))
        for su in (-1, 1):
            for sv in (-1, 1):
                add(su / 2.0, sv / 2.0, 0.0, "diag")
        if PULL_IN and (not self.use_inpad or self.vip_last):
            # E1b: dogbone sites pulled in along the diagonal toward the own ball. The pulled site moves away
            # from the other three balls of the S point (the "via-pad clearance" that refuses most diagonal
            # sites); shortest pull: the via land just clear of the own ball's pad on L0 (no via in pad).
            rv = max(o[2]["dia"] for o in opts) / 2.0
            for su in (-1, 1):
                for sv in (-1, 1):
                    xd, yd = ctx.to_board(u + su * a["px"] / 2.0, v + sv * a["py"] / 2.0)
                    dx, dy = xd - bx, yd - by
                    L = math.hypot(dx, dy)
                    if L <= 0:
                        continue
                    fmin = (br + rv + 2000.0) / L
                    for f in sorted({round(fmin, 4), round((fmin + 1.0) / 2.0, 4)}):
                        if not 0.0 < f < 0.97:
                            continue
                        x, y = bx + int(round(f * dx)), by + int(round(f * dy))
                        if not self.stub_clear(q, (bx, by), (x, y)):
                            self.why["stub crosses a ball"] += 1
                            continue
                        nrm = math.hypot(x - bx, y - by) or 1.0
                        cand.append((x, y, 1.0 + (1.0 - f) + 1.0 - ((x - bx) * dvx + (y - by) * dvy) / nrm, "pull"))
        if nudge:
            for su in (-1, 1):
                for sv in (-1, 1):
                    for d in (25000, 50000, 75000):
                        for (ex, ey) in ((1, 0), (-1, 0), (0, 1), (0, -1)):
                            add(su / 2.0 + ex * d / a["px"], sv / 2.0 + ey * d / a["py"], 3.0 + d / 1e6, "nudge")
        i0, j0 = a["idx"][q]
        ins = lambda i, j: 0 <= i < a["nx"] and 0 <= j < a["ny"]
        for di in (-1, 0, 1):
            for dj in (-1, 0, 1):
                if (di or dj) and ins(i0 + di, j0 + dj) and (i0 + di, j0 + dj) not in self.occ:
                    add(di, dj, 2.0, "depop-B")
        for su in (-1, 1):
            for sv in (-1, 1):
                e1 = [(i0 + su, j0), (i0 + su, j0 + sv)]
                e2 = [(i0, j0 + sv), (i0 + su, j0 + sv)]
                if any(ins(*e) and e not in self.occ for e in e1):
                    add(1.5 * su, 0.5 * sv, 4.0, "depop-S2")
                if any(ins(*e) and e not in self.occ for e in e2):
                    add(0.5 * su, 1.5 * sv, 4.0, "depop-S2")
        for di in (-2, -1, 0, 1, 2):
            for dj in (-2, -1, 0, 1, 2):
                if max(abs(di), abs(dj)) == 2 and (di == 0 or dj == 0 or abs(di) == abs(dj)) \
                        and ins(i0 + di, j0 + dj) and (i0 + di, j0 + dj) not in self.occ:
                    if di % 2 == 0 and dj % 2 == 0 and (i0 + di // 2, j0 + dj // 2) in self.occ:
                        continue    # the stub would cross the ball between
                    add(di, dj, 6.0, "depop-B2")
        if is_plane and self.pre is not None and net:
            # SEE: a standing via of the ball's own net within PRE_REUSE ball pitches that reaches a zone of the net is
            # a site cheaper than every new one (cost -3 .. -2, the nearest first); place() joins it as the fixed via
            # it is (PREVIA) after its stub passes stub_free
            for k, pv in enumerate(self.pre["vias"]):
                if pv["net"] != net:
                    continue
                d = math.hypot(pv["x"] - bx, pv["y"] - by)
                if d < 1.0 or d > PRE_REUSE * ctx.pmin + EPS or not self.pre_reaches(k):
                    continue
                if not self.stub_clear(q, (bx, by), (pv["x"], pv["y"])):
                    self.why["stub crosses a ball"] += 1
                    continue
                cand.append((pv["x"], pv["y"], -3.0 + d / ctx.pmin, "pre"))
        if self.vip_last and self._vip_opts(q, opts):
            # VIPNOFIT: the ball's own pad, after every other site (the ruling: in the pad only where nothing else fits)
            cand.append((bx, by, VIP_LAST_COST, "inpad"))
        cand.sort(key=lambda t: t[2])
        return opts, cand

    def _vip_opts(self, q, opts):
        """VIPNOFIT: the chain options of ball q that may stand on its own pad: the through span of its class's VIPIN
        record alone, with the VIPIN padstack (the VIARULE row's clearances kept; marked "vipin"). [] for a class
        without a VIPIN record."""
        row = (self.vip_last or {}).get(self.ball[q][4])
        if row is None:
            return []
        sid, dia, drill = row
        out = []
        for o in opts:
            if list(o[0]) != [sid]:
                continue
            out.append(o if o[2].get("vipin") else (o[0], o[1], dict(o[2], dia=dia, drill=drill, vipin=True)))
        return out

    def stub_prof(self, q):
        """(half width, own clearance, own hole clearance, class) of ball q's L0 stub, or None. Off: the array's
        reference track profile. STUB_HOLE: the profile escape.rs lays the stub with (seg_eval): the ball net's
        class, its neck profile at the ball's regions if it has one, else the class's default (region 0) profile
        (plane nets: H12's GND stubs are wider than the array's signal neck)"""
        sp = self.__dict__.setdefault("_stub_prof", {})
        if q in sp:
            return sp[q]
        bregs, ncls = self.ball[q][5], self.ball[q][4]
        out = None
        if STUB_HOLE:
            b = self.c.b
            r0 = trackrule(b, ncls, self.L0, frozenset())
            rr = trackrule(b, ncls, self.L0, bregs) or r0
            pid = rr["pid_neck"] if rr is not None and rr["pid_neck"] >= 0 else (r0["pid_opt"] if r0 else -1)
            if pid >= 0:
                prof = b["profiles"][pid]
                out = (prof["width"] / 2.0, max(rr["clr"], prof["clr"]), rr["hclr"], ncls)
        if out is None:
            pr = self.rules.track_profile(self.L0, bregs)
            out = None if pr is None else (pr[0] / 2.0, pr[1], pr[2], self.rules.ref_cls)
        sp[q] = out
        return out

    def stub_clear(self, q, a, bpt):
        """the plan's stub (stub_segments, diagonal first) from ball q to a site keeps track clearance from the
        other array balls of other nets on L0"""
        net = self.ball[q][3]
        pr = self.stub_prof(q)
        if pr is None:
            return True
        hw, own = pr[0], pr[1]
        segs = stub_segments((int(round(a[0])), int(round(a[1]))), (int(round(bpt[0])), int(round(bpt[1]))))
        if not segs:
            return True
        lines = [LineString([sa, sb]) for sa, sb in segs]
        if getattr(self, "at", None) is None:
            self.at = {ij: qq for qq, ij in self.c.arr["idx"].items()}
        i0, j0 = self.c.arr["idx"][q]
        near = [self.at.get((i0 + di, j0 + dj)) for di in range(-2, 3) for dj in range(-2, 3)]
        for q2 in near:
            if q2 is None or q2 == q or q2 not in self.ball:
                continue
            x2, y2, r2, n2, c2, rg2, own2 = self.ball[q2]
            if n2 == net and net:
                continue
            pt = Point(x2, y2)
            need = r2 + max(own, own2) + hw
            if any(ln.distance(pt) < need for ln in lines):
                return False
        return True

    def stub_geom(self, q, x, y):
        bx, by = self.ball[q][0], self.ball[q][1]
        segs = stub_segments((int(round(bx)), int(round(by))), (int(round(x)), int(round(y))))
        pr = self.stub_prof(q)
        need = (pr[0] + pr[1]) if pr else 0.0
        return [LineString([sa, sb]) for sa, sb in segs], need

    def stub_hole_need(self, q, vcls, vregs, vhclr):
        """STUB_HOLE: centre-line keepout of ball q's L0 stub from a via's drill edge: half the stub width plus the
        pair's hole clearance (A8 pair rule, the stub's own class)"""
        pr = self.stub_prof(q)
        if pr is None:
            return 0.0
        return pr[0] + self.rules.pair("hole_clearance", self.L0, (pr[3], frozenset({"track"}), self.ball[q][5], pr[2]),
                                       (vcls, frozenset({"via"}), vregs, vhclr))

    def stub_free(self, vias, q, x, y, kd):
        """an off-diagonal site's stub keeps clear of the vias of other nets already placed. STUB_HOLE: every stub
        but in-pad, and also the vias' hole clearance, the stubs of other nets placed before (track clearance) and
        static pad copper and pad holes (StaticSites.stub_ok), as escape.rs places stubs. SEE: every stub but in-pad
        also keeps clear of the copper so far of other nets (_pre_stub_ok: its vias, its tracks on L0)"""
        if kd == "inpad" or (kd == "diag" and not STUB_HOLE):
            if kd == "diag" and self.pre is not None:
                lines, need = self.stub_geom(q, x, y)
                return not lines or self._pre_stub_ok(vias, q, lines, need, True)
            return True
        lines, need = self.stub_geom(q, x, y)
        if not lines:
            return True
        if self.pre is not None and not self._pre_stub_ok(vias, q, lines, need, False):
            return False
        net = self.ball[q][3]
        for v in vias:
            if v["net"] == net and net:
                continue
            pt = Point(v["x"], v["y"])
            d = min(ln.distance(pt) for ln in lines)
            if d < v["dia"] / 2.0 + need:
                self.why["stub near a via"] += 1
                return False
            if STUB_HOLE and d < v["dia"] / 2.0 + need + 1e6 and \
                    d < v["drill"] / 2.0 + self.stub_hole_need(q, v["cls"], v["regs"], v["hclr"]):
                self.why["stub near a via hole"] += 1
                return False
        if STUB_HOLE:
            pr = self.stub_prof(q)
            if pr is not None:
                hw, own, hown, tcls = pr
                bregs = self.ball[q][5]
                if not self.statics.stub_ok(lines, hw, net, tcls, bregs, own, hown, self.L0, self.why):
                    return False
                x0 = min(ln.bounds[0] for ln in lines)
                y0 = min(ln.bounds[1] for ln in lines)
                x1 = max(ln.bounds[2] for ln in lines)
                y1 = max(ln.bounds[3] for ln in lines)
                for si in self._stub_near(x0, y0, x1, y1):
                    sl, snet, _, sq = self.stubs[si]
                    if (snet == net and net) or not sl:
                        continue
                    ps = self.stub_prof(sq)
                    if ps is None:
                        continue
                    c = self.rules.pair("clearance", self.L0, (tcls, frozenset({"track"}), bregs, own),
                                        (ps[3], frozenset({"track"}), self.ball[sq][5], ps[1]))
                    lim = hw + ps[0] + c
                    if min(a.distance(b_) for a in lines for b_ in sl) < lim:
                        self.why["stub-stub clearance"] += 1
                        return False
        return True

    STUB_CELL = 1_000_000

    def _stub_near(self, x0, y0, x1, y1):
        """STUB_HOLE: indices of registered stubs in the grid cells around a box (1 mm cells, one cell of margin)"""
        g = getattr(self, "_sgrid", None)
        if g is None or getattr(self, "_sgrid_of", None) is not self.stubs or self._sgrid_n > len(self.stubs):
            g = self._sgrid = defaultdict(list)
            self._sgrid_of, self._sgrid_n = self.stubs, 0
        while self._sgrid_n < len(self.stubs):         # index the stubs registered since the last call
            si = self._sgrid_n
            sl = self.stubs[si][0]
            if sl:
                k = self.STUB_CELL
                ax0 = int(min(ln.bounds[0] for ln in sl) // k)
                ay0 = int(min(ln.bounds[1] for ln in sl) // k)
                ax1 = int(max(ln.bounds[2] for ln in sl) // k)
                ay1 = int(max(ln.bounds[3] for ln in sl) // k)
                for cx in range(ax0, ax1 + 1):
                    for cy in range(ay0, ay1 + 1):
                        g[(cx, cy)].append(si)
            self._sgrid_n += 1
        k = self.STUB_CELL
        out = set()
        for cx in range(int(x0 // k) - 1, int(x1 // k) + 2):
            for cy in range(int(y0 // k) - 1, int(y1 // k) + 2):
                out.update(g.get((cx, cy), ()))
        return sorted(out)

    def register_stub(self, q, x, y, kd):
        if kd == "inpad" or (kd == "diag" and not STUB_HOLE):
            return
        lines, need = self.stub_geom(q, x, y)
        self.stubs.append((lines, self.ball[q][3], need, q))

    def _new_via(self, q, x, y, ok, kd, tgt, is_plane):
        bx, by, br, net, ncls, bregs, bown = self.ball[q]
        chain, occ, vs = ok
        vregs = self.rules.regions_of(Point(x, y).buffer(vs["dia"] / 2.0), self.L0)
        v = {"x": x, "y": y, "net": net, "dia": vs["dia"], "drill": vs["drill"], "h2h": vs["h2h"],
             "clr": vs["clr"], "hclr": vs["hclr"], "chain": chain, "occ": occ, "balls": [q],
             "inpad": (x, y) == (bx, by), "plane": is_plane, "cls": ncls, "regs": vregs, "target": tgt,
             "site": kd, "key": (round(x / 1000.0), round(y / 1000.0)),
             "tk": self.th_kos(q, x, y, ok) if self.th is not None else {}}
        if vs.get("vipin"):
            v["vipin"] = (vs["dia"], vs["drill"])     # VIPNOFIT: write_plan's VIAIN record
        return v

    def th_kos(self, q, x, y, o):
        """{spoke: [knockouts]} of the via of chain option o at (x, y) (its land on every layer it occupies) and of
        the L0 stub from ball q, for the spokes of other nets' reliefs they reach"""
        bx, by, br, net, ncls, bregs, bown = self.ball[q]
        vs = o[2]
        out = self.th.via_kos(x, y, vs["dia"] / 2.0, vs["clr"], set(o[1]), net)
        if (x, y) != (bx, by):
            pr = self.rules.track_profile(self.L0, bregs)
            if pr is not None:
                for sa, sb in stub_segments((int(round(bx)), int(round(by))), (int(round(x)), int(round(y)))):
                    for k, ko in self.th.seg_kos(sa, sb, pr[0] / 2.0, pr[1], self.L0, net).items():
                        out.setdefault(k, []).extend(ko)
        return out

    def th_ok(self, vias, kos, q, x, y):
        """every relief that the new item's knockouts reach stays fed (ThermalSpokes), with the knockouts of the
        vias already placed"""
        if not kos:
            return True
        if self.th.ok(vias, kos, lambda ti: self.th_manual(vias, ti)):
            return True
        self.why["thermal spoke"] += 1
        return False

    def th_manual(self, vias, ti):
        """1 when relief ti's pad is an array ball whose dogbone via (of the zone's net) stands in the fill: no
        land of another net's via within reach of a min-width disc at the via"""
        pid = self.th.rel[ti][0]
        if pid not in self.ball:
            return 0
        k0 = self.th.of[ti][0]
        znet, zclr, rho = self.th.sp[k0]["znet"], self.th.sp[k0]["zclr"], self.th.sp[k0]["rho"]
        for v in vias:
            if pid in v["balls"] and not v["inpad"] and v["net"] == znet:
                for w in vias:
                    if w["net"] == znet and znet:
                        continue
                    if math.hypot(w["x"] - v["x"], w["y"] - v["y"]) < w["dia"] / 2.0 + max(zclr, w["clr"]) + 2 * rho:
                        return 0
                return 1
        return 0

    def _fits(self, vias, q, opts, x, y):
        net, ncls = self.ball[q][3], self.ball[q][4]
        own = None
        if self.vip_last and (x, y) == (self.ball[q][0], self.ball[q][1]):
            # VIPNOFIT: on the ball's own pad only the through chain with the VIPIN padstack, the own pad exempt
            opts, own = self._vip_opts(q, opts), q     # q: the ball's pad id
        for o in opts:
            if self.site_ok(vias, x, y, o[2], net, ncls, o[1], own=own):
                if self.th is not None and TH_MODE == "refuse" and \
                        not self.th_ok(vias, self.th_kos(q, x, y, o), q, x, y):
                    continue
                return o
        return None

    def _starved(self, vias, tis):
        """the reliefs of `tis` that the knockouts of `vias` starve"""
        th = self.th
        out = []
        for ti in tis:
            def kos_of(k):
                ko = []
                for v in vias:
                    ko.extend(v.get("tk", {}).get(k, ()))
                return ko
            if not th.fed(ti, kos_of, self.th_manual(vias, ti)):
                out.append(ti)
        return out

    def _th_repair(self, vias, info, site_owner):
        """relation 8, repair mode: for each relief the placed vias starve, move one single-ball via whose
        knockouts reach it to another candidate site of its ball (its own candidate list, cheapest first) where
        the relief is fed and no other relief starves. A via with no such site stays where it is, so the repair
        never removes a via (plan flow and plane service are those of the placement without the test)."""
        th = self.th
        tis = sorted({th.sp[k]["ti"] for v in vias for k in v.get("tk", {})})
        bad = self._starved(vias, tis)
        moved = 0
        for ti in bad:
            if not self._starved(vias, [ti]):
                continue            # fed again by an earlier move
            spokes = set(th.of[ti])
            killers = [vi for vi, v in enumerate(vias) if len(v["balls"]) == 1 and v["balls"][0] in info
                       and spokes & set(v.get("tk", {})) and not v.get("pre")]
            killers.sort(key=lambda vi: (vias[vi]["plane"], vi))
            fixed = False
            for vi in killers:
                old = vias[vi]
                q = old["balls"][0]
                tgt, is_plane, opts, cand = info[q]
                others = vias[:vi] + vias[vi + 1:]
                bx, by = self.ball[q][0], self.ball[q][1]
                shifted = []
                for d in TH_SHIFTS:
                    for (ux, uy) in ((1, 0), (-1, 0), (0, 1), (0, -1), (R2, R2), (-R2, R2), (R2, -R2), (-R2, -R2)):
                        x, y = int(round(old["x"] + d * ux)), int(round(old["y"] + d * uy))
                        if self.stub_clear(q, (bx, by), (x, y)):
                            shifted.append((x, y, 0.0, "thnudge"))
                for (x, y, _, kd) in list(cand) + shifted:
                    key = (round(x / 1000.0), round(y / 1000.0))
                    if key == old["key"] or key in site_owner or (q, key) in self.bad:
                        continue
                    o = None
                    for o_ in opts:
                        if self.site_ok(others, x, y, o_[2], old["net"], old["cls"], o_[1]):
                            o = o_
                            break
                    if o is None or not self.stub_free(others, q, x, y, kd):
                        continue
                    nv = self._new_via(q, x, y, o, kd, tgt, is_plane)
                    trial = others + [nv]
                    reach = sorted({th.sp[k]["ti"] for k in nv["tk"]} | {ti})
                    if self._starved(trial, reach):
                        continue
                    del site_owner[old["key"]]
                    site_owner[key] = vi
                    vias[vi] = nv
                    self.register_stub(q, x, y, kd)
                    self.site_kind["thermal move"] += 1
                    moved += 1
                    fixed = True
                    break
                if fixed:
                    break
            if not fixed:
                self.site_kind["thermal kept"] += 1
        return moved

    def place(self, balls_targets, fixed=None):
        b = self.c.b
        if fixed is None or not getattr(self, "stubs", None):
            self.stubs = []
        vias = list(fixed or [])
        site_owner = {}
        for vi, v in enumerate(vias):
            site_owner[(round(v["x"] / 1000.0), round(v["y"] / 1000.0))] = vi
        unplaced = []
        info = {}
        for (q, tgt, is_plane) in balls_targets:
            if q not in self.ball:
                unplaced.append(q)
                continue
            bx, by, br, net, ncls, bregs, bown = self.ball[q]
            if b["nets"][net]["vcap"] == 0:
                unplaced.append(q)
                continue
            oc = self.options(q, tgt, is_plane)
            if oc is None:
                unplaced.append(q)
                continue
            opts, cand = oc
            info[q] = (tgt, is_plane, opts, cand)
            placed = False
            if is_plane:
                for (x, y, _, kd) in cand:
                    key = (round(x / 1000.0), round(y / 1000.0))
                    if (q, key) in self.bad:
                        continue
                    vi = site_owner.get(key)
                    if vi is not None and vias[vi]["net"] == net and len(vias[vi]["balls"]) < 4 \
                            and (x, y) != (bx, by) and not vias[vi]["inpad"]:
                        if vias[vi].get("pre") and kd != "pre":
                            continue    # SEE: a standing via is joined only through its own vetted site (options)
                        if STUB_HOLE or kd == "pre":
                            # the joining ball's stub is checked and kept like a new via's stub
                            if not self.stub_free(vias, q, x, y, kd):
                                continue
                            self.register_stub(q, x, y, kd)
                        vias[vi]["balls"].append(q)
                        placed = True
                        break
            if not placed:
                for (x, y, _, kd) in cand:
                    key = (round(x / 1000.0), round(y / 1000.0))
                    if key in site_owner or (q, key) in self.bad:
                        continue
                    ok = self._fits(vias, q, opts, x, y)
                    if ok is None or not self.stub_free(vias, q, x, y, kd):
                        continue
                    self.register_stub(q, x, y, kd)
                    self.spec["%s %d/%d" % (b["spans"][ok[0][0]]["kind"], ok[2]["dia"] // 1000, ok[2]["drill"] // 1000)] += 1
                    self.site_kind[kd] += 1
                    site_owner[key] = len(vias)
                    vias.append(self._new_via(q, x, y, ok, kd, tgt, is_plane))
                    placed = True
                    break
            if not placed:
                unplaced.append(q)
        # augmenting paths (greedy order leaves balls whose sites a neighbour took): an unplaced ball takes a site
        # held by a single-ball via whose ball moves on to another site, up to 3 moves deep
        still = []
        budget = AUG_BUDGET
        for q in unplaced:
            if q not in info or budget <= 0:
                still.append(q)
                continue
            self._nudge = None
            self._aug_left = min(AUG_SITES, budget)
            path = self._augment(q, info, vias, site_owner, 3, (), (), set())
            budget -= min(AUG_SITES, budget) - max(self._aug_left, 0)
            if path is None and budget > 0:
                self._nudge = {}
                self._aug_left = min(AUG_SITES, budget)
                path = self._augment(q, info, vias, site_owner, 3, (), (), set())
                budget -= min(AUG_SITES, budget) - max(self._aug_left, 0)
                self._nudge = None
            if path is None:
                still.append(q)
                continue
            moves, removed = path
            for vi in removed:
                del site_owner[vias[vi]["key"]]
            slots = list(removed)
            for k, (qq, x, y, ok, kd) in enumerate(moves):
                tgt_, pl_, _, _ = info[qq]
                nv = self._new_via(qq, x, y, ok, kd, tgt_, pl_)
                self.register_stub(qq, x, y, kd)
                if k == 0:
                    site_owner[nv["key"]] = len(vias)
                    vias.append(nv)
                else:
                    vi = slots[k - 1]
                    vias[vi] = nv
                    site_owner[nv["key"]] = vi
            self.site_kind["augment"] += 1
        if self.th is not None and TH_MODE == "repair":
            self._th_repair(vias, info, site_owner)
        return vias, still

    def _augment(self, q, info, vias, site_owner, depth, removed, pending, seen):
        """moves [(ball, x, y, chain option, kind)] starting with q, and the via indices they vacate, or None."""
        tgt, is_plane, opts, cand = info[q]
        if getattr(self, "_nudge", None) is not None:
            if q not in self._nudge:
                oc = self.options(q, tgt, is_plane, nudge=True)
                self._nudge[q] = oc[1] if oc else cand
            cand = self._nudge[q]
        for (x, y, _, kd) in cand:
            self._aug_left -= 1
            if self._aug_left < 0:
                return None
            key = (round(x / 1000.0), round(y / 1000.0))
            if key in seen or (q, key) in self.bad:
                continue
            vi = site_owner.get(key)
            if vi is not None and vi in removed:
                vi = None           # vacated earlier on this path
            if vi is None:
                cur = [v for i, v in enumerate(vias) if i not in removed] + [m[5] for m in pending]
                ok = self._fits(cur, q, opts, x, y)
                if ok is not None:
                    moves = [(m[0], m[1], m[2], m[3], m[4]) for m in pending] + [(q, x, y, ok, kd)]
                    return self._validate(moves, removed, info, vias)
                continue
            v = vias[vi]
            if depth == 0 or len(v["balls"]) != 1 or v["balls"][0] not in info or v.get("pre"):
                continue
            q2 = v["balls"][0]
            rem2 = removed + (vi,)
            cur = [vv for i, vv in enumerate(vias) if i not in rem2] + [m[5] for m in pending]
            ok = self._fits(cur, q, opts, x, y)
            if ok is None:
                continue
            nv = self._new_via(q, x, y, ok, kd, tgt, is_plane)
            r = self._augment(q2, info, vias, site_owner, depth - 1, rem2, pending + ((q, x, y, ok, kd, nv),),
                              seen | {key})
            if r is not None:
                return r
        return None

    def _validate(self, moves, removed, info, vias):
        """all new vias of a path fit together with the vias that stay"""
        stay = [v for i, v in enumerate(vias) if i not in removed]
        news = []
        for (qq, x, y, ok, kd) in moves:
            tgt_, pl_, _, _ = info[qq]
            news.append(self._new_via(qq, x, y, ok, kd, tgt_, pl_))
        for k, (qq, x, y, ok, kd) in enumerate(moves):
            others = stay + news[:k] + news[k + 1:]
            if self._fits(others, qq, [ok], x, y) is None or not self.stub_free(others, qq, x, y, kd):
                return None
        # the first move is the unplaced ball; the others take over the vacated slots in path order
        order = [moves[0]] + list(moves[1:])
        return order, list(removed)


# ================================================================================================ per-layer flow

def build_layer(ctx, rules, layer, vias, foreign=True):
    b = ctx.b
    L0 = ctx.side_layer
    obs, ball_o, via_o, conn = [], {}, {}, []
    for q in ctx.arr["all_pids"]:
        cores = ball_cores(ctx, rules, q, layer) + hole_cores(ctx, q, layer)
        if not cores:
            continue
        p = b["pads"][q]
        if q in ctx.arr["idx"]:
            ball_o[q] = len(obs)
        obs.append({"pos": (p["x"], p["y"]), "cores": cores, "net": p["net"], "kind": "ball", "ball": q})
    pre = getattr(ctx, "pre", None)
    ring = 0.9 * ctx.pmin       # SEE: copper so far is an obstacle of the tile graph inside its outside ring (box + pmin)
    for vi, v in enumerate(vias):
        if layer not in v["occ"]:
            continue
        if v.get("pre") and not v["balls"] and not ctx.in_fbox(v["x"], v["y"], ring):
            continue
        cores = via_cores(rules, v["x"], v["y"], v["dia"], v["drill"], v["clr"], v["hclr"], v["cls"], layer)
        via_o[vi] = len(obs)
        obs.append({"pos": (v["x"], v["y"]), "cores": cores, "net": v["net"], "kind": "via", "via": vi})
        if layer == L0:
            for q in v["balls"]:
                if q in ball_o:
                    conn.append((ball_o[q], via_o[vi]))
    if pre is not None:
        # SEE: tracks of the copper so far on this layer, as points at most half a ball pitch apart, each with its
        # piece of the centre line as core (the gate between two points of one track has no room)
        for t in pre["tracks"]:
            if t["layer"] != layer:
                continue
            for pos, piece in t["pieces"]:
                if not ctx.in_fbox(pos[0], pos[1], ring):
                    continue
                core = (piece, pos[0], pos[1], t["hw"], "clearance", t["clr"], t["cls"], frozenset({"track"}), t["regs"])
                obs.append({"pos": pos, "cores": [core], "net": t["net"], "kind": "pre"})
    if foreign:
        arr_pids = set(ctx.arr["all_pids"])
        for pid, p in enumerate(b["pads"]):
            if pid in arr_pids or not ctx.in_fbox(p["x"], p["y"]):
                continue
            cores = ball_cores(ctx, rules, pid, layer) + hole_cores(ctx, pid, layer)
            if not cores:
                continue
            obs.append({"pos": (p["x"], p["y"]), "cores": cores, "net": p["net"], "kind": "pad"})
    seen, keep, remap = {}, [], {}
    for k, o in enumerate(obs):
        key = (round(o["pos"][0] / 50.0), round(o["pos"][1] / 50.0))
        if key in seen:
            j = seen[key]
            keep[j] = dict(keep[j], cores=keep[j]["cores"] + o["cores"])
            remap[k] = j
        else:
            seen[key] = len(keep)
            remap[k] = len(keep)
            keep.append(o)
    ball_o = {q: remap[i] for q, i in ball_o.items()}
    via_o = {vi: remap[i] for vi, i in via_o.items()}
    connset = set()
    for (i, j) in conn:
        if remap[i] != remap[j]:
            connset.add(frozenset((remap[i], remap[j])))
    lg = LayerGraph(ctx, rules, layer, keep, connset).build()
    return lg, ball_o, via_o


def joint_flow(layers, sources, decomp=False, layer_caps=None, balls=None):
    """max-flow of the balls (one unit each) through the per-layer tile graphs to the outside. decomp: also
    return per ball (layer index, last tile before the sink) from a path decomposition of the flow. layer_caps
    (A17): per layer, None or the most units that may leave on it (a per-layer sink node before the outside).
    balls: the ball of each source; with NETW the per-net gate model (joint_flow_net) is used."""
    if NET_GATES and balls is not None and layers:
        return joint_flow_net(layers, sources, balls, decomp, layer_caps)
    nb = len(sources)
    off = 2 + nb
    base = []
    for lg in layers:
        base.append(off)
        off += 2 * lg.ntile
    tiles_end = off
    lsink = {}
    for k, c in enumerate(layer_caps or ()):
        if c is not None:
            lsink[k] = off
            off += 1
    n = off
    rows, cols, caps = [], [], []
    for bi, src in enumerate(sources):
        rows.append(0); cols.append(2 + bi); caps.append(1)
        for (k, tiles) in src:
            for T in tiles:
                rows.append(2 + bi); cols.append(base[k] + 2 * T); caps.append(1)
    for k, sk in lsink.items():
        rows.append(sk); cols.append(1); caps.append(int(layer_caps[k]))
    for k, lg in enumerate(layers):
        B = base[k]
        sk = lsink.get(k, 1)
        for T in range(lg.ntile):
            rows.append(B + 2 * T); cols.append(B + 2 * T + 1); caps.append(int(min(lg.cap[T], BIG)))
            if lg.sink[T]:
                rows.append(B + 2 * T + 1); cols.append(sk); caps.append(BIG)
        for (T1, T2, c, _) in lg.arcs:
            rows.append(B + 2 * T1 + 1); cols.append(B + 2 * T2); caps.append(int(min(c, BIG)))
            rows.append(B + 2 * T2 + 1); cols.append(B + 2 * T1); caps.append(int(min(c, BIG)))
    if nb == 0:
        return (0, [0] * len(layers), [], []) if decomp else (0, [0] * len(layers), [])
    M = csr_matrix((np.array(caps, dtype=np.int32), (np.array(rows, dtype=np.int32), np.array(cols, dtype=np.int32))),
                   shape=(n, n))
    M.sum_duplicates()
    M.data = np.minimum(M.data, BIG).astype(np.int32)
    res = maximum_flow(M, 0, 1, method="dinic")
    F = res.flow.tocsr()
    per_layer = [0] * len(layers)
    ball_layer = [-1] * nb
    bases = np.array(base)
    for bi in range(nb):
        u = 2 + bi
        s, e = F.indptr[u], F.indptr[u + 1]
        for v, f in zip(F.indices[s:e], F.data[s:e]):
            if f <= 0:
                continue
            k = int(np.searchsorted(bases, v, side="right") - 1)
            per_layer[k] += int(f)
            ball_layer[bi] = k
    if not decomp:
        return int(res.flow_value), per_layer, ball_layer
    # path decomposition: walk each ball's unit along arcs with remaining positive flow to the sink
    rem = {}
    Fc = F.tocoo()
    for u, v, f in zip(Fc.row, Fc.col, Fc.data):
        if f > 0:
            rem.setdefault(int(u), []).append([int(v), int(f)])
    exits = [None] * nb
    for bi in range(nb):
        if ball_layer[bi] < 0:
            continue
        u = 2 + bi
        last = None
        for _ in range(4 * n):
            nxt = None
            for e in rem.get(u, ()):
                if e[1] > 0:
                    e[1] -= 1
                    nxt = e[0]
                    break
            if nxt is None or nxt == 1:
                break
            if 2 + nb <= nxt < tiles_end:
                last = nxt
            u = nxt
        if last is not None:
            k = int(np.searchsorted(bases, last, side="right") - 1)
            exits[bi] = (k, (last - base[k]) // 2)
    return int(res.flow_value), per_layer, ball_layer, exits


def joint_flow_net(layers, sources, balls, decomp=False, layer_caps=None):
    """NETW: joint_flow with per-net gate capacities. The balls are split into width groups (Rules.group_of);
    one max-flow per group, widest group first (then the larger group), each on the gate room that the groups
    before it left: a unit of group g through a gate takes w_g + c_tt(g) of its room (both diagonal gates of a
    merged tile it crosses). Same return values as joint_flow."""
    nl = len(layers)
    nb = len(sources)
    if nb == 0:
        return (0, [0] * nl, [], []) if decomp else (0, [0] * nl, [])
    rules = layers[0].rules
    gk = [rules.group_of(q) for q in balls]
    cnt = Counter(gk)
    order = sorted(cnt, key=lambda g: (-rules.group_w[g], -cnt[g], rules.group_cls[g]))
    used = [dict() for _ in layers]
    lcap = list(layer_caps) if layer_caps else [None] * nl
    total, per_layer, ball_layer, exits = 0, [0] * nl, [-1] * nb, [None] * nb
    for g in order:
        idx = [i for i in range(nb) if gk[i] == g]
        fv, pl, bl, ex, flows = _flow_group(layers, [sources[i] for i in idx], decomp, lcap, g, used)
        total += fv
        for k in range(nl):
            per_layer[k] += pl[k]
            if lcap[k] is not None:
                lcap[k] = max(0, int(lcap[k]) - pl[k])
        for j, i in enumerate(idx):
            ball_layer[i] = bl[j]
            if decomp:
                exits[i] = ex[j]
        for k, lg in enumerate(layers):
            for gate, f in flows[k].items():
                L, w, ctt = lg.gate_room(gate[0], gate[1], g)
                if L in ("inf", "zero"):
                    continue
                used[k][gate] = used[k].get(gate, 0.0) + f * (w + ctt)
    return (total, per_layer, ball_layer, exits) if decomp else (total, per_layer, ball_layer)


def _flow_group(layers, sources, decomp, layer_caps, g, used):
    """one group's max-flow for joint_flow_net: (flow, per layer, per ball layer, per ball exit or None,
    per layer {gate: units through it})"""
    nl = len(layers)
    nb = len(sources)
    off = 2 + nb
    base = []
    for lg in layers:
        base.append(off)
        off += 2 * lg.ntile
    tiles_end = off
    lsink = {}
    for k, c in enumerate(layer_caps or ()):
        if c is not None:
            lsink[k] = off
            off += 1
    n = off
    rows, cols, caps = [], [], []
    for bi, src in enumerate(sources):
        rows.append(0); cols.append(2 + bi); caps.append(1)
        for (k, tiles) in src:
            for T in tiles:
                rows.append(2 + bi); cols.append(base[k] + 2 * T); caps.append(1)
    for k, sk in lsink.items():
        rows.append(sk); cols.append(1); caps.append(int(layer_caps[k]))
    for k, lg in enumerate(layers):
        B = base[k]
        sk = lsink.get(k, 1)
        u = used[k]
        for T in range(lg.ntile):
            d = lg.diag_of.get(T)
            c = BIG if d is None else min(lg.gate_cap_net(d[0], g, u), lg.gate_cap_net(d[1], g, u))
            rows.append(B + 2 * T); cols.append(B + 2 * T + 1); caps.append(int(min(c, BIG)))
            if lg.sink[T]:
                rows.append(B + 2 * T + 1); cols.append(sk); caps.append(BIG)
        for (T1, T2, gate) in lg.edges:
            c = lg.gate_cap_net(gate, g, u)
            if c > 0:
                rows.append(B + 2 * T1 + 1); cols.append(B + 2 * T2); caps.append(int(min(c, BIG)))
                rows.append(B + 2 * T2 + 1); cols.append(B + 2 * T1); caps.append(int(min(c, BIG)))
    M = csr_matrix((np.array(caps, dtype=np.int32), (np.array(rows, dtype=np.int32), np.array(cols, dtype=np.int32))),
                   shape=(n, n))
    M.sum_duplicates()
    M.data = np.minimum(M.data, BIG).astype(np.int32)
    res = maximum_flow(M, 0, 1, method="dinic")
    F = res.flow.tocsr()
    per_layer = [0] * nl
    ball_layer = [-1] * nb
    bases = np.array(base)
    for bi in range(nb):
        u0 = 2 + bi
        s, e = F.indptr[u0], F.indptr[u0 + 1]
        for v, f in zip(F.indices[s:e], F.data[s:e]):
            if f <= 0:
                continue
            k = int(np.searchsorted(bases, v, side="right") - 1)
            per_layer[k] += int(f)
            ball_layer[bi] = k
    # units through each gate: tile split arcs (both diagonals of a merged tile) and inter-tile arcs
    flows = [defaultdict(int) for _ in layers]
    rem = {}
    Fc = F.tocoo()
    for a, bnode, f in zip(Fc.row, Fc.col, Fc.data):
        if f <= 0:
            continue
        a, bnode, f = int(a), int(bnode), int(f)
        rem.setdefault(a, []).append([bnode, f])
        if not (2 + nb <= a < tiles_end and 2 + nb <= bnode < tiles_end):
            continue
        k = int(np.searchsorted(bases, a, side="right") - 1)
        if not (base[k] <= bnode < base[k] + 2 * layers[k].ntile):
            continue
        ra, rb = a - base[k], bnode - base[k]
        if ra % 2 == 0 and rb == ra + 1:
            d = layers[k].diag_of.get(ra // 2)
            if d is not None:
                flows[k][d[0]] += f
                flows[k][d[1]] += f
        elif ra % 2 == 1 and rb % 2 == 0:
            for gate in layers[k].pair_gates.get((ra // 2, rb // 2), ()):
                flows[k][gate] += f
    exits = [None] * nb
    if decomp:
        for bi in range(nb):
            if ball_layer[bi] < 0:
                continue
            u0 = 2 + bi
            last = None
            for _ in range(4 * n):
                nxt = None
                for e in rem.get(u0, ()):
                    if e[1] > 0:
                        e[1] -= 1
                        nxt = e[0]
                        break
                if nxt is None or nxt == 1:
                    break
                if 2 + nb <= nxt < tiles_end:
                    last = nxt
                u0 = nxt
            if last is not None:
                k = int(np.searchsorted(bases, last, side="right") - 1)
                exits[bi] = (k, (last - base[k]) // 2)
    return int(res.flow_value), per_layer, ball_layer, exits, flows


def peel_flow(ctx, lg, sources, qs, cap=None):
    if not sources:
        return 0, []
    rings = sorted(set(ctx.ring(q) for q in qs))
    routed = []
    lc = [cap]
    for r in rings:
        cand = [i for i, q in enumerate(qs) if ctx.ring(q) == r]
        cur = routed + cand
        fv, _, _ = joint_flow([lg], [sources[i] for i in cur], layer_caps=lc, balls=[qs[i] for i in cur])
        if fv == len(cur):
            routed = cur
            continue
        if fv == len(routed):
            continue
        for i in cand:
            trial = routed + [i]
            fv, _, _ = joint_flow([lg], [sources[j] for j in trial], layer_caps=lc, balls=[qs[j] for j in trial])
            if fv == len(trial):
                routed = trial
    return len(routed), routed


def flow_exits(lgs, sources, balls, out):
    """exit point (board frame) of each ball from a path decomposition of their joint max-flow."""
    if not balls:
        return
    _, _, _, ex = joint_flow(lgs, sources, decomp=True, balls=balls)
    for q, e in zip(balls, ex):
        if e is not None:
            pos = lgs[e[0]].exit_pos.get(e[1])
            if pos is not None:
                out[q] = pos


def layer_key(ctx, rules, l, vias):
    """layers with equal keys have the same tile graph: same vias, pads, regions, custom rules and profile."""
    b = ctx.b
    regs = rules.regions_of(Point(*rules.centre), l)
    prof = rules.track_profile(l, regs)
    vk = tuple(i for i, v in enumerate(vias) if l in v["occ"])
    pk = tuple(pid for pid in ctx.box_pads() if any(cu["layer"] == l for cu in b["pads"][pid]["cu"])
               or (b["pads"][pid]["attr"] in ("pth", "npth")))
    rk = tuple(sorted(rid for rid, (mode, lays, ps) in ctx.B.rpolys.items() if l in lays))
    ck = tuple(k for k, cr in enumerate(b.get("crules", [])) if cr["layers"] is not None and l in cr["layers"])
    pc = tuple(i for i, pc in enumerate(b["pairclr"]) if l in pc["layers"])
    pre = getattr(ctx, "pre", None)
    if pre is not None:   # SEE: the tracks of the copper so far on the layer
        return (vk, pk, rk, ck, pc, prof, l in (0, ctx.nl - 1),
                tuple(i for i, t in enumerate(pre["tracks"]) if t["layer"] == l))
    return (vk, pk, rk, ck, pc, prof, l in (0, ctx.nl - 1))


def deepen_target(P, vi):
    """X1: the next layer of `deep` after the one escape layer via vi's span reaches, that a chain with the same
    number of via objects reaches; None if the span reaches more than one escape layer or no such layer exists."""
    ctx = P["ctx"]
    L0 = ctx.side_layer
    v = P["res"]["vias_list"][vi]
    deep = [l for l in P["h_layers"] if l != L0]
    reach = [l for l in deep if l in v["occ"]]
    if len(reach) != 1:
        return None
    for l in deep[deep.index(reach[0]) + 1:]:
        st = stacks_to(ctx, l)
        if st and len(st[0]) == len(v["chain"]):
            return l
    return None


def ring_peel(ctx, rules, placer, cls, h_layers, R0, force_via=(), deepen=None, layer_caps=None, _depth=0):
    """K4a ring peel (ARCH §2.4 fallback, A9 default). Returns vias, per-ball layer, unplaced. deepen (X1):
    {ball: target layer} for via balls moved to a deeper layer by the re-plan. layer_caps (A17): {layer: most
    escapes on it}. _depth: L0 consistency passes so far (L0_CHECK)."""
    lcap = layer_caps or {}
    t0 = time.time()
    L0 = ctx.side_layer
    b = ctx.b
    sig = list(cls["signal"])
    deep = [l for l in h_layers if l != L0]
    only_through = all(s["kind"] == "through" for s in b["spans"])
    tgt0 = deep[0] if deep else (ctx.nl - 1 - L0)
    fv = set(force_via)
    # P2 reader: a ball whose class is banned from a layer is no source there (on L0: it takes a via)
    ban = lambda q, l: ctx.B.banned(b["pads"][q]["net"], l)
    if ctx.B.class_bans:
        fv |= set(q for q in sig if ban(q, L0))
    dmap = {q: l for q, l in (deepen or {}).items() if l in deep} if not only_through else {}
    plane_t = [(q, placer.plane_target(q), True) for q in sorted(cls["plane"], key=lambda q: (ctx.ring(q), q))]
    sig_v = [(q, dmap.get(q, tgt0), False) for q in sorted(sig, key=lambda q: (ctx.ring(q), q))
             if ctx.ring(q) >= R0 or q in fv]
    no_via = [q for q in sig if ctx.ring(q) < R0 and q not in fv]
    pre_v = placer.pre_fixed()    # SEE: the standing vias, fixed in every placement (None without --pre)
    if pre_v is not None:
        placer.stubs = []
    vias, unpl = placer.place(sig_v + plane_t, fixed=pre_v)
    routed = {}
    lg, bo, vo = build_layer(ctx, rules, L0, vias)
    srcs, qs = [], []
    for q in no_via:
        if q in bo:
            srcs.append([(0, lg.vt[bo[q]])])
            qs.append(q)
    n0, rl = peel_flow(ctx, lg, srcs, qs)
    for i in rl:
        routed[qs[i]] = L0
    exits = {}
    flow_exits([lg], [srcs[i] for i in rl], [qs[i] for i in rl], exits)
    via_of = {}
    for vi, v in enumerate(vias):
        if not v["plane"]:
            for q in v["balls"]:
                via_of[q] = vi
    failed_l0 = [q for q in no_via if q not in routed]
    if failed_l0 and deep:
        vias, unpl2 = placer.place([(q, tgt0, False) for q in failed_l0], fixed=vias)
        unpl = unpl + unpl2
        for vi, v in enumerate(vias):
            if not v["plane"]:
                for q in v["balls"]:
                    via_of[q] = vi
    if only_through and deep:
        # inner layers with the same obstacles and rules share one tile graph
        lgs, maps = [], []
        built = {}
        for l in deep:
            key = layer_key(ctx, rules, l, vias)
            if key not in built:
                built[key] = build_layer(ctx, rules, l, vias)
            lg, bo, vo = built[key]
            lgs.append(lg)
            maps.append(vo)
        rem = [q for q in sig if q not in routed and q in via_of]
        # role-S layers first (A10(5) admits role-P layers; S4.3 keeps signals off them where it can)
        ks = [k for k, l in enumerate(deep) if b["layers"][l]["role"] == "S"]
        bl = None
        if ks and len(ks) < len(deep):
            sub = [lgs[k] for k in ks]
            src = [[(j, sub[j].vt[maps[k][via_of[q]]]) for j, k in enumerate(ks) if via_of[q] in maps[k]
                    and not ban(q, deep[k])] for q in rem]
            fv_, _, bl_, ex_ = joint_flow(sub, src, decomp=True, layer_caps=[lcap.get(deep[k]) for k in ks], balls=rem)
            if fv_ == len(rem):
                bl = [ks[j] if j >= 0 else -1 for j in bl_]
                for q, e in zip(rem, ex_):
                    if e is not None and e[1] in sub[e[0]].exit_pos:
                        exits[q] = sub[e[0]].exit_pos[e[1]]
        if bl is None:
            sources = [[(k, lgs[k].vt[maps[k][via_of[q]]]) for k in range(len(deep)) if via_of[q] in maps[k]
                        and not ban(q, deep[k])] for q in rem]
            _, _, bl, ex_ = joint_flow(lgs, sources, decomp=True, layer_caps=[lcap.get(l) for l in deep], balls=rem)
            for q, e in zip(rem, ex_):
                if e is not None and e[1] in lgs[e[0]].exit_pos:
                    exits[q] = lgs[e[0]].exit_pos[e[1]]
        for q, k in zip(rem, bl):
            if k >= 0:
                routed[q] = deep[k]
    else:
        for li, l in enumerate(deep):
            rem = [q for q in sig if q not in routed and q in via_of]
            # X1: a deepened ball keeps its via and is a source only from its target layer on
            held = set(q for q in rem if q in dmap and deep.index(dmap[q]) >= li)
            if li > 0 and rem:
                keep = [v for v in vias if v["plane"] or any(routed.get(q) is not None or q in held for q in v["balls"])]
                todo = [q for q in rem if q not in held]
                if todo:
                    vias, _ = placer.place([(q, l, False) for q in sorted(todo, key=lambda q: (ctx.ring(q), q))],
                                           fixed=keep)
                else:
                    vias = keep
                via_of = {}
                for vi, v in enumerate(vias):
                    if not v["plane"]:
                        for q in v["balls"]:
                            via_of[q] = vi
                rem = [q for q in rem if q in via_of]
            rem = [q for q in rem if q not in held or dmap[q] == l]
            lg, bo, vo = build_layer(ctx, rules, l, vias)
            srcs, qs = [], []
            for q in rem:
                vi = via_of[q]
                if vi in vo and not ban(q, l):
                    srcs.append([(0, lg.vt[vo[vi]])])
                    qs.append(q)
            n_, rl = peel_flow(ctx, lg, srcs, qs, lcap.get(l))
            for i in rl:
                routed[qs[i]] = l
            flow_exits([lg], [srcs[i] for i in rl], [qs[i] for i in rl], exits)
    if L0_FALLBACK:
        l0_fallback(ctx, rules, sig, vias, via_of, routed, exits)
    sigset = set(sig)
    out = {"R0": R0, "flow": len(routed), "vias_list": vias, "routed": routed, "via_of": via_of, "exit": exits,
           "unplaced_signal": [q for q in unpl if q in sigset], "seconds": round(time.time() - t0, 1)}
    if L0_CHECK and _depth < 2:
        # the L0 set was chosen before the vias of the balls it left over (and the re-stacked vias of the blind
        # branch) were placed; those can close L0 gates. With the final vias, L0 balls the L0 peel no longer takes
        # (outer rings first) are given vias from the start and the peel is run again; the new plan is kept only
        # if its flow is not lower, its L0 shortfall is smaller and it adds at most one via object per moved ball
        short, drop = l0_shortfall(ctx, rules, sig, out)
        if short:
            r2 = ring_peel(ctx, rules, placer, cls, h_layers, R0, fv | drop, deepen, layer_caps, _depth + 1)
            short2, _ = l0_shortfall(ctx, rules, sig, r2)
            nobj = lambda r: sum(len(v["chain"]) for v in r["vias_list"])
            if r2["flow"] >= out["flow"] and short2 < short and nobj(r2) <= nobj(out) + len(drop):
                return r2
    return out


def l0_shortfall(ctx, rules, sig, res):
    """L0 escapes of a ring_peel result that its L0 flow no longer carries with its final vias: (count, balls
    the L0 peel drops, outer rings kept first)."""
    L0 = ctx.side_layer
    lg, bo, _ = build_layer(ctx, rules, L0, res["vias_list"])
    onl0 = sorted((q for q in sig if res["routed"].get(q) == L0 and q in bo), key=lambda q: (ctx.ring(q), q))
    n, rl = peel_flow(ctx, lg, [[(0, lg.vt[bo[q]])] for q in onl0], onl0)
    kept = set(onl0[i] for i in rl)
    return len(onl0) - n, set(q for q in onl0 if q not in kept)


def l0_fallback(ctx, rules, sig, vias, via_of, routed, exits):
    """E1c: signal balls left without a via site (any ring, or a via the re-plan excluded) are tried on L0, in
    the joint L0 flow with the balls already escaping there: one at a time, outer rings first, each kept only
    if the flow of the set rises by one. The exits of all L0 escapes are then taken from the final flow."""
    L0 = ctx.side_layer
    left = sorted((q for q in sig if q not in routed and q not in via_of
                   and not ctx.B.banned(ctx.b["pads"][q]["net"], L0)), key=lambda q: (ctx.ring(q), q))
    if not left:
        return 0
    lg, bo, vo = build_layer(ctx, rules, L0, vias)
    onl0 = [q for q in sig if routed.get(q) == L0 and q in bo]
    src = lambda q: [(0, lg.vt[bo[q]])]
    base, _, _ = joint_flow([lg], [src(q) for q in onl0], balls=onl0)
    cur = list(onl0)
    fv, _, _ = joint_flow([lg], [src(q) for q in cur + [q for q in left if q in bo]],
                          balls=cur + [q for q in left if q in bo])
    if fv == base + len([q for q in left if q in bo]):
        add = [q for q in left if q in bo]
    else:
        add = []
        for q in left:
            if q not in bo:
                continue
            f2, _, _ = joint_flow([lg], [src(x) for x in cur + add + [q]], balls=cur + add + [q])
            if f2 == base + len(add) + 1:
                add.append(q)
    for q in add:
        routed[q] = L0
    if add:
        allq = cur + add
        flow_exits([lg], [src(q) for q in allq], allq, exits)
    return len(add)


def tht_flow(ctx, rules, cls, h_layers, layer_caps=None):
    """PTH arrays: every signal ball escapes from its own barrel on one layer, no vias (joint max-flow)."""
    lgs, maps = [], []
    pre = getattr(ctx, "pre", None)
    pre_v = [dict(v, balls=[]) for v in pre["vias"]] if pre is not None else []   # SEE: standing vias as obstacles
    for l in h_layers:
        lg, bo, vo = build_layer(ctx, rules, l, pre_v)
        lgs.append(lg)
        maps.append(bo)
    sig = list(cls["signal"])
    sources = [[(k, lgs[k].vt[maps[k][q]]) for k in range(len(h_layers)) if q in maps[k]
                and not ctx.B.banned(ctx.b["pads"][q]["net"], h_layers[k])] for q in sig]
    _, _, bl, ex = joint_flow(lgs, sources, decomp=True,
                              layer_caps=[(layer_caps or {}).get(l) for l in h_layers], balls=sig)
    routed = {q: h_layers[k] for q, k in zip(sig, bl) if k >= 0}
    exits = {q: lgs[e[0]].exit_pos[e[1]] for q, e in zip(sig, ex) if e is not None and e[1] in lgs[e[0]].exit_pos}
    return {"R0": 0, "flow": len(routed), "vias_list": [], "routed": routed, "via_of": {}, "unplaced_signal": [],
            "exit": exits, "seconds": 0.0}


# ================================================================================================ planning

def human_vias_in_box(ctx, r):
    return [vi for vi, v in enumerate(r["vias"]) if ctx.in_fbox(v["x"], v["y"])]


def escape_viapads(ctx, r):
    """A10(2): per span, the smallest DRC-legal (dia, drill) the human uses in the box."""
    b = ctx.b
    rr = b["rules"]
    per_span = defaultdict(Counter)
    for v in r["vias"]:
        if ctx.in_fbox(v["x"], v["y"]):
            per_span[v["sid"]][(v["dia"], v["drill"])] += 1
    legal = {}
    for sid, c in per_span.items():
        kind = b["spans"][sid]["kind"]
        dmin = rr.get("min_uvia_diameter" if kind == "micro" else "min_via_diameter", 0)
        drmin = rr.get("min_uvia_drill" if kind == "micro" else "min_through_drill", 0)
        amin = rr.get("min_annular", 0)
        ok = [(d, dr) for (d, dr), n in c.most_common() if d >= dmin and dr >= drmin and (d - dr) / 2.0 >= amin - 1]
        if ok:
            legal[sid] = min(ok)
    return legal


def gcd(a, b):
    while b:
        a, b = b, a % b
    return a


def choose_lattice(ctx, rules, h_layers):
    """Array-local lattice: pitch g dividing both half pitches (dogbone sites and gate midlines on nodes) and
    <= (w + c_tt) / 2 of the finest escape profile; fallback: floor_5um((w + c) / 2) through a ball centre."""
    b = ctx.b
    wc = None
    for l in h_layers:
        regs = rules.regions_of(Point(*rules.centre), l)
        pr = rules.track_profile(l, regs)
        if pr is None:
            continue
        ctt = rules.clr("clearance", l, regs, pr[1], rules.ref_cls, frozenset({"track"}), regs, pr[1])
        v = pr[0] + ctt
        wc = v if wc is None else min(wc, v)
    if wc is None:
        wc = 200000
    target = max(20000, wc // 2)
    # origin: the ball nearest the array centre
    cx, cy = rules.centre
    q0 = min(ctx.pids, key=lambda q: (b["pads"][q]["x"] - cx) ** 2 + (b["pads"][q]["y"] - cy) ** 2)
    ox, oy = b["pads"][q0]["x"], b["pads"][q0]["y"]
    rot = ctx.fp["rot_mdeg"] % 360000
    px, py = int(ctx.arr["px"]), int(ctx.arr["py"])
    g = None
    mode = "fallback"
    x0, y0, x1, y1 = ctx.board_box()
    nodes = lambda gg: ((x1 - x0) / gg + 3) * ((y1 - y0) / gg + 3) * len(h_layers)
    if rot % 90000 == 0 and px % 2 == 0 and py % 2 == 0:
        # divisors of the half pitches in [wc/4, wc/2]: the one whose lane spacing ceil(wc/g)*g wastes least
        # (parallel tracks sit ceil(wc/g) nodes apart), ties to the coarser lattice; <= 1.5 M nodes
        G = gcd(px // 2, py // 2)
        best = None
        for k in range(1, 400):
            if G % k:
                continue
            gg = G // k
            if gg > target:
                continue
            if gg < max(20000, wc // 4):
                break
            if nodes(gg) > 1.5e6:
                continue
            waste = math.ceil(wc / gg) * gg / float(wc)
            if best is None or waste < best[0] - 1e-9:
                best = (waste, gg)
        if best is not None:
            g = best[1]
        if g is not None:
            on = sum(1 for q in ctx.pids if (b["pads"][q]["x"] - ox) % g == 0 and (b["pads"][q]["y"] - oy) % g == 0)
            if on >= 0.9 * len(ctx.pids):
                mode = "aligned"
            else:
                g = None
    if g is None and LAT_PITCH and rot % 90000 == 0 and px == py:
        r = pitch_lattice(ctx, wc, nodes)
        if r is not None:
            return r
    # the fallback lattice (below), computed first so that the one-axis lattice is used only where it is not
    # coarser (box T7: H15 IC1 0.65 x 0.8 mm took 81.25 um instead of the fallback's 50 um, sigma 0 -> 10)
    g_fb = max(20000, (wc // 2) // 5000 * 5000)
    if nodes(max(20000, (g_fb // 2) // 5000 * 5000)) <= 400000:
        g_fb = max(20000, (g_fb // 2) // 5000 * 5000)
    if g is None and LAT_AXIS and rot % 90000 == 0 and min(px, py) % 2 == 0:
        # one axis only: a divisor of the tighter half pitch (same choice rule), aligned through the ball nearest
        # the centre along that axis; along the other, looser axis the balls sit off the lattice and are reached by
        # access stubs (A5). H41 U9 (0.5 x 0.865 mm), H11 U1 / U3, H43 J_SOM240: all balls on the tight-axis lines.
        # Not coarser than the fallback lattice.
        pt = min(px, py)
        bx_axis = (px <= py) == (rot in (0, 180000))      # the tight axis is board x
        best = None
        G = pt // 2
        for k in range(1, 400):
            if G % k:
                continue
            gg = G // k
            if gg > target:
                continue
            if gg < max(20000, wc // 4):
                break
            if nodes(gg) > 1.5e6:
                continue
            waste = math.ceil(wc / gg) * gg / float(wc)
            if best is None or waste < best[0] - 1e-9:
                best = (waste, gg)
        if best is not None and best[1] <= g_fb:
            gg = best[1]
            on = sum(1 for q in ctx.pids
                     if ((b["pads"][q]["x"] - ox) if bx_axis else (b["pads"][q]["y"] - oy)) % gg == 0)
            if on >= 0.9 * len(ctx.pids):
                return ox, oy, gg, "axis"
    if g is None:
        # floor_5um((w + c) / 2); off-lattice pins reach the lattice by short access stubs: a finer lattice where
        # it stays small
        g = g_fb
    return ox, oy, g, mode


def pitch_lattice(ctx, wc, nodes, tol=2000):
    """Lattice aligned to the ball pitch for arrays the exact test refuses (H03 U15: pads alternate by 1 um):
    pitch g = round(p / n) (the integer-nm rounding drifts <= 0.5 um over the array) with 2 or more lattice steps
    per track lane (g < w + c_tt), the least lane waste ceil(wc / g) * g / wc, <= 1.5 M nodes. Odd n: origin on
    the dogbone site (S point) of the ball nearest the centre, so the S points and the gate midlines and lanes
    are nodes and the ball centres sit half a step off (reached by a short access stub, A5); even n: origin on
    that ball. Used only when >= 90 % of the balls lie within `tol` (+ drift) of their nominal position."""
    b, a = ctx.b, ctx.arr
    p = int(a["px"])
    cx, cy = ctx.to_board((ctx.fbox[0] + ctx.fbox[2]) / 2.0, (ctx.fbox[1] + ctx.fbox[3]) / 2.0)
    q0 = min(ctx.pids, key=lambda q: (b["pads"][q]["x"] - cx) ** 2 + (b["pads"][q]["y"] - cy) ** 2)
    i0, j0 = a["idx"][q0]
    span = max(max(abs(i - i0), abs(j - j0)) for (i, j) in a["idx"].values()) + 1
    best = None
    for n in range(2, 200):
        g = int(round(p / float(n)))
        if g >= wc:
            continue
        if g < max(20000, wc // 4):
            break
        if span * abs(n * g - p) > 500 or nodes(g) > 1.5e6:
            continue
        waste = math.ceil(wc / float(g)) * g / float(wc)
        if best is None or waste < best[0] - 1e-9:
            best = (waste, g, n)
    if best is None:
        return None
    _, g, n = best
    bx, by = b["pads"][q0]["x"], b["pads"][q0]["y"]
    # nominal grid through q0 in the footprint frame (rotation a multiple of 90 deg: axes map to axes)
    u0, v0 = a["loc"][q0]
    on = 0
    for q in ctx.pids:
        i, j = a["idx"][q]
        u, v = a["loc"][q]
        du = u - (u0 + (i - i0) * p)
        dv = v - (v0 + (j - j0) * p)
        if abs(du) <= tol + 500 and abs(dv) <= tol + 500:
            on += 1
    if on < 0.9 * len(ctx.pids):
        return None
    if n % 2:
        ox, oy = ctx.to_board(u0 + p / 2.0, v0 + p / 2.0)
        ox, oy = int(round(ox)), int(round(oy))
    else:
        ox, oy = bx, by
    return ox, oy, g, "pitch"


def snap(v, o, g):
    return o + int(round((v - o) / g)) * g


def stub_segments(a, bpt):
    """octilinear 1-2 segment path from a to b (diagonal first)."""
    dx, dy = bpt[0] - a[0], bpt[1] - a[1]
    if dx == 0 and dy == 0:
        return []
    if dx == 0 or dy == 0 or abs(dx) == abs(dy):
        return [(a, bpt)]
    m = min(abs(dx), abs(dy))
    mid = (a[0] + (m if dx > 0 else -m), a[1] + (m if dy > 0 else -m))
    return [(a, mid), (mid, bpt)]


def plan_array(B, arr, variant, excl, force_via, log, r0=None, deepen=None):
    """Ring peel for one array. Returns a dict with everything the plan file and the table need. r0: keep this
    R0 (re-plan rounds change only the failed pins). deepen (X1): {fid: {ball: target layer}}."""
    t0 = time.time()
    ctx = Ctx(B, arr)
    b = ctx.b
    cls = ctx.classify()
    rules = Rules(ctx)
    if B.pre is not None:
        ctx.pre = pre_near(ctx, rules)    # SEE: the copper so far near the array
    L0 = ctx.side_layer
    h_layers = B.escape_layers()
    if L0 not in h_layers:
        h_layers = [L0] + h_layers
    # role-S layers first, then the role-P layers A10(5) admits, each by distance from L0
    h_layers = sorted(h_layers, key=lambda l: (l != L0 and b["layers"][l]["role"] != "S", abs(l - L0)))
    a17 = {}
    if A17:
        rcl = B.role_changed()
        if rcl is None:
            log("  A17: no ingest_report.json, no caps")
        elif B.r is None:
            log("  A17: no human.routes, no caps")
        elif rcl:
            sig_nets = set(b["pads"][q]["net"] for q in cls["signal"])
            hc = B.a17_copper(*ctx.board_box(), layers=set(l for l in rcl if l in h_layers and l != L0))
            a17 = {l: (len(n & sig_nets), ln) for l, (n, ln) in hc.items()}
            h_layers = [l for l in h_layers if l not in a17 or a17[l][0] > 0]
    layer_caps = {l: c for l, (c, _) in a17.items() if c > 0}
    hv = None
    if HUMAN_REF and B.r is not None:
        # measurement only: A10(2) padstacks and the in-pad choice from the human's vias in the box
        rules.via_override = escape_viapads(ctx, B.r)
        hv = human_vias_in_box(ctx, B.r)
        inpad_h = 0
        for vi in hv:
            v = B.r["vias"][vi]
            for q in ctx.pids:
                p = b["pads"][q]
                c = pad_radius_circle([cu for cu in p["cu"] if cu["layer"] == L0])
                if c and math.hypot(v["x"] - c[0], v["y"] - c[1]) < c[2]:
                    inpad_h += 1
                    break
        use_inpad = bool(arr["vip"]) and inpad_h >= 0.5 * max(1, len(hv))
    else:
        rules.via_override = {}
        use_inpad = bool(arr["vip"])
    # VIPNOFIT: a footprint with VIPIN records and no declared vip is on the router's no-fit list; its balls get their
    # own pad as the last site (ViaPlacer vip_last). None on every other array (the plan as before)
    vip_last = B.vipin.get(arr["fid"]) if not arr["vip"] else None
    if vip_last:
        use_inpad = True
    res = None
    if ctx.tht:
        res = tht_flow(ctx, rules, cls, h_layers, layer_caps)
        placer = None
    else:
        placer = ViaPlacer(ctx, rules, use_inpad, excl.get(arr["fid"], set()), vip_last=vip_last)
        maxring = max(ctx.ring(q) for q in ctx.pids)
        fv = force_via.get(arr["fid"], set())
        nobj = lambda r: sum(len(v["chain"]) for v in r["vias_list"] if not v.get("pre"))
        if R0_POLICY == "minvia":
            # A1 objective at sigma = 0: the R0 with full flow and the fewest via objects
            for R0 in [r for r in (1, 2, 3, 4, 5) if r <= maxring + 1]:
                r_ = ring_peel(ctx, rules, placer, cls, h_layers, R0, fv, (deepen or {}).get(arr["fid"]), layer_caps)
                if res is None or r_["flow"] > res["flow"] or (r_["flow"] == res["flow"] and nobj(r_) < nobj(res)):
                    res = r_
                if r_["flow"] < len(cls["signal"]) and res["flow"] >= len(cls["signal"]):
                    break
        else:
            # K4a order: two rings on L0 first; the first R0 with full flow (L0 keeps slack for the realisation)
            for R0 in ([r0] if r0 is not None else [r for r in (2, 1, 3, 4) if r <= maxring + 1]):
                r_ = ring_peel(ctx, rules, placer, cls, h_layers, R0, fv, (deepen or {}).get(arr["fid"]), layer_caps)
                if res is None or r_["flow"] > res["flow"] or (r_["flow"] == res["flow"] and nobj(r_) < nobj(res)):
                    res = r_
                if r_["flow"] >= len(cls["signal"]):
                    break
    ox, oy, g, lmode = choose_lattice(ctx, rules, h_layers)
    out = {"ctx": ctx, "rules": rules, "cls": cls, "h_layers": h_layers, "res": res, "lattice": (ox, oy, g, lmode),
           "a17": a17, "layer_caps": layer_caps,
           "use_inpad": use_inpad, "human_vias": None if hv is None else len(hv), "viapads": rules.via_override,
           "tht": ctx.tht, "seconds": time.time() - t0, "site_rejects": dict(placer.why) if placer else {},
           "site_kinds": dict(placer.site_kind) if placer else {}}
    log("  %s %s balls=%d sig=%d plane=%d flow=%d R0=%s vias=%d (plane %d)%s lattice=%d(%s) %.1fs" % (
        b["fps"][arr["fid"]]["ref"], "tht" if ctx.tht else ("inpad" if use_inpad else "dogbone"), arr["n"],
        len(cls["signal"]), len(cls["plane"]), res["flow"], res["R0"],
        sum(len(v["chain"]) for v in res["vias_list"] if not v.get("pre")),
        sum(len(v["chain"]) for v in res["vias_list"] if v["plane"] and not v.get("pre")),
        "" if hv is None else " human_vias=%d" % len(hv), g, lmode, out["seconds"]))
    if vip_last and res is not None:
        # VIPNOFIT read-out (listed arrays only): planned vias on their own ball with the VIPIN padstack
        vv = [v for v in res["vias_list"] if v.get("vipin") and not v.get("pre")]
        out["vip_nofit"] = {"signal": sum(1 for v in vv if not v["plane"]), "plane": sum(1 for v in vv if v["plane"]),
                            "padstack": {str(c): [d, dr] for c, (_, d, dr) in sorted(vip_last.items())}}
        log("    VIPNOFIT in-pad vias (last site, VIPIN padstack): signal %d plane %d; padstack %s" % (
            out["vip_nofit"]["signal"], out["vip_nofit"]["plane"],
            " ".join("cls%s %d/%d" % (c, d // 1000, dr // 1000) for c, (d, dr) in out["vip_nofit"]["padstack"].items())))
    if B.pre is not None:
        pv = [v for v in res["vias_list"] if v.get("pre")]
        out["pre"] = {"vias": len(ctx.pre["vias"]), "tracks": len(ctx.pre["tracks"]),
                      "vias_used": sum(1 for v in pv if v["balls"]), "balls": sum(len(v["balls"]) for v in pv)}
        log("    SEE copper so far near the array: %d vias, %d tracks; %d standing vias reused by %d plane balls" % (
            out["pre"]["vias"], out["pre"]["tracks"], out["pre"]["vias_used"], out["pre"]["balls"]))
    if a17:
        log("    A17 caps (human escapes, human mm) %s" % ", ".join(
            "%s %d %.1f" % (b["layers"][l]["name"], c, hl / 1e6) for l, (c, hl) in sorted(a17.items())))
    if NET_GATES:
        # per width group: signal balls and those the plan's flow carries (predicted shortfall = the difference)
        gs = {}
        for q in cls["signal"]:
            g = rules.group_of(q)
            e = gs.setdefault(g, [0, 0])
            e[0] += 1
            e[1] += 1 if q in res["routed"] else 0
        out["netw"] = {"%dum:cls%d" % (round(rules.group_w[g] / 1000.0), rules.group_cls[g]): v
                       for g, v in sorted(gs.items(), key=lambda x: (-rules.group_w[x[0]], rules.group_cls[x[0]]))}
        log("    NETW groups (in-array width, class: signal/planned) %s; predicted shortfall %d" % (
            " ".join("%s %d/%d" % (k, v[0], v[1]) for k, v in out["netw"].items()), len(cls["signal"]) - res["flow"]))
    return out


def vip_centred_vias(B, vias, fids=None):
    """VIPNOFIT read-out: the indices of `vias` (read_routes via dicts) centred on a same-net ball of a footprint with
    a VIPIN record (nofit_list.centred_vias; fids: only these). [] on a board without VIPIN records (not imported)."""
    if not B.vipin:
        return []
    import nofit_list
    return nofit_list.centred_vias(B.b, vias, fids)


def exit_tok(res, q):
    e = res.get("exit", {}).get(q)
    return "" if e is None else " %d %d" % (int(round(e[0])), int(round(e[1])))


def dest_zone(P, others):
    """PCBR_ESC_DEST: the DZONE values of one planned array P. others: the board boxes (x0, y0, x1, y1) of the board's
    other arrays (the facing rule, D8: a side whose outer face looks at another array's box across a gap under
    2 x DEST_LAND + 2 x DEST_AHEAD, the projections overlapping within 2 x DEST_LAND, gets depth g; the rule is
    symmetric, so both arrays get it whichever is escaped first). Returns (record values (x0, y0, x1, y1, a1, a2,
    cside), info {"depth": [W, N, E, S] nm, "facing": [..], "capped": bool, "nodes": [today's, grown]})."""
    ctx = P["ctx"]
    ox, oy, g = (int(v) for v in P["lattice"][:3])    # as the ARRAY record writes them (%d)
    x0, y0, x1, y1 = ctx.board_box()
    cside = int(round(DEST_SIDEPEN * min(ctx.arr["px"], ctx.arr["py"]))) if "side" in DEST_PARTS else 0
    nx = max(3, (x1 - ox) // g - (-((ox - x0) // g)) + 3)   # escape.rs: ixb - ixa + 3, ixa = ceil((x0 - ox) / g)
    ny = max(3, (y1 - oy) // g - (-((oy - y0) // g)) + 3)
    if "zone" not in DEST_PARTS:
        return (x0 - g, y0 - g, x1 + g, y1 + g, 0, 0, cside), {"depth": [g] * 4, "facing": [False] * 4,
                                                               "capped": False, "nodes": [nx * ny, nx * ny]}
    gap_max = 2 * DEST_LAND + 2 * DEST_AHEAD
    m = 2 * DEST_LAND
    facing = [False] * 4        # W, N, E, S (N = the low-y side, as escape.rs names it)
    for (u0, v0, u1, v1) in others:
        if v0 < y1 + m and y0 - m < v1:
            facing[0] |= u1 <= x0 and x0 - u1 < gap_max
            facing[2] |= u0 >= x1 and u0 - x1 < gap_max
        if u0 < x1 + m and x0 - m < u1:
            facing[1] |= v1 <= y0 and y0 - v1 < gap_max
            facing[3] |= v0 >= y1 and v0 - y1 < gap_max
    ks = [1 if f else max(1, DEST_LAND // g) for f in facing]

    def nodes(k):
        return (nx + k[0] - 1 + k[2] - 1) * (ny + k[1] - 1 + k[3] - 1)
    capped = nodes(ks) > DEST_NODE_CAP * nx * ny
    if capped:
        base = list(ks)
        for t in range(99, -1, -1):
            ks = [max(1, b_ * t // 100) for b_ in base]
            if nodes(ks) <= DEST_NODE_CAP * nx * ny:
                break
    d = [k * g for k in ks]
    return (x0 - d[0], y0 - d[1], x1 + d[2], y1 + d[3], DEST_AHEAD, DEST_A2, cside), {
        "depth": d, "facing": facing, "capped": capped, "nodes": [nx * ny, nodes(ks)]}


def dest_side(B, ctx, q):
    """PCBR_ESC_DEST side: the target of signal ball q, the centre of the nearest pad of its net outside the array
    (any layer; ties to the lower pad id), or None for a net of kind Z (its target is the plane, D14) or one whose
    pads all lie in the array."""
    b = B.b
    p = b["pads"][q]
    n = p["net"]
    if not n or b["nets"][n]["kind"] == "Z":
        return None
    best = None
    for x in B.net_pads[n]:
        px_, py_ = b["pads"][x]["x"], b["pads"][x]["y"]
        if ctx.in_fbox(px_, py_):
            continue
        k = ((px_ - p["x"]) ** 2 + (py_ - p["y"]) ** 2, x)
        if best is None or k < best[0]:
            best = (k, (int(px_), int(py_)))
    return None if best is None else best[1]


def write_plan(path, B, plans, arrays=None):
    """plans: list of (aid, plan_array result). Returns the escape table {(aid, eid): (pid, ball info)}.
    arrays (PCBR_ESC_DEST only): every array of the board (find_arrays), for DZONE's facing rule; None = the planned
    ones. Each P then gets P["dest"] = dest_zone's info plus the DSIDE count."""
    b = B.b
    others_all = None
    if DEST_PARTS:
        others_all = [(a["fid"], Ctx(B, a).board_box()) for a in (arrays if arrays is not None
                                                                   else [P["ctx"].arr for _, P in plans])]
    L = ["PCBR-ESCPLAN 1", "SOURCE %s" % B.hash]
    vp = {}
    for aid, P in plans:
        ctx = P["ctx"]
        ncls = set(b["nets"][b["pads"][q]["net"]]["cls"] for q in ctx.pids if b["pads"][q]["net"])
        for sid, (d, dr) in P["viapads"].items():
            for c in ncls:
                key = (c, sid)
                old = vp.get(key)
                vp[key] = (d, dr) if old is None else (min(old[0], d), min(old[1], dr))
    for (c, sid), (d, dr) in sorted(vp.items()):
        L.append("VIAPAD %d %d %d %d" % (c, sid, d, dr))
    esc_map = {}
    for aid, P in plans:
        ctx = P["ctx"]
        res = P["res"]
        ox, oy, g, _ = P["lattice"]
        x0, y0, x1, y1 = ctx.board_box()
        lays = sorted(P["h_layers"])
        L.append("ARRAY %d %d %d %d %d %d %d %d %d %s %d %d" % (aid, ctx.arr["fid"], x0, y0, x1, y1, ox, oy, g,
                                                             ",".join(str(l) for l in lays), ctx.arr["px"], ctx.arr["py"]))
        if DEST_PARTS:
            zv, zi = dest_zone(P, [bx for fid, bx in others_all if fid != ctx.arr["fid"]])
            L.append("DZONE %d %d %d %d %d %d %d %d" % ((aid,) + zv))
            P["dest"] = dict(zi, dside=0)
        L0 = ctx.side_layer
        for l in P["h_layers"]:
            if l != L0 and b["layers"][l]["role"] != "S":
                L.append("LCOST %d %d %s" % (aid, l, ROLE_P_COST))
        # PCBR_BGA_MINVIA: the array's escape via padstack per (class, span), from the VIAMIN rows (escape.rs applies
        # it to this array only)
        for (c, sid), (d, dr) in sorted(P["rules"].minvia_used.items()):
            L.append("AVIAPAD %d %d %d %d %d" % (aid, c, sid, d, dr))
        vid_of = {}
        site_xy = {}
        for vi, v in enumerate(res["vias_list"]):
            if v.get("pre"):
                # SEE: a standing via of the copper so far that serves plane balls (its exact centre, never snapped);
                # one that serves none is not written
                if v["balls"]:
                    site_xy[vi] = (int(v["x"]), int(v["y"]))
                    vid_of[vi] = vi
                    L.append("PREVIA %d %d %d %d %d" % (aid, vi, v["net"], int(v["x"]), int(v["y"])))
                continue
            x, y = int(round(v["x"])), int(round(v["y"]))
            sx, sy = snap(x, ox, g), snap(y, oy, g)
            if abs(sx - x) <= 2000 and abs(sy - y) <= 2000 and not v.get("vipin"):
                x, y = sx, sy       # VIPNOFIT: a VIAIN via keeps its ball's centre (the grant's window is 2 um)
            site_xy[vi] = (x, y)
            vid_of[vi] = vi
            L.append("VIA %d %d %d %d %d %s" % (aid, vi, v["net"], x, y, ",".join(str(s) for s in v["chain"])))
            if v.get("vipin"):
                # VIPNOFIT (FORMAT.md Change 2026-11-22): this via stands on its own ball of a listed footprint; its
                # through object takes the VIPIN padstack
                L.append("VIAIN %d %d %d %d" % (aid, vi, v["vipin"][0], v["vipin"][1]))
        eid = 0
        via_ball = {}
        for vi, v in enumerate(res["vias_list"]):
            for q in v["balls"]:
                via_ball[q] = vi
        sig = set(ctx.cls["signal"])
        # stubs (plane and signal balls with a via that is not in pad)
        ball_eid = {}
        for q in ctx.cls["signal"]:
            ball_eid[q] = eid
            eid += 1
        for q, vi in sorted(via_ball.items()):
            p = b["pads"][q]
            a = (p["x"], p["y"])
            s = site_xy[vi]
            if q not in ball_eid:
                L.append("PLANE %d %d %d" % (aid, vi, q))
            for (pa, pb) in stub_segments(a, s):
                L.append("STUB %d %d %d %d %d %d %d %d %d" % (aid, vi, ball_eid.get(q, -1), p["net"], L0, pa[0], pa[1],
                                                              pb[0], pb[1]))
        for q in ctx.cls["signal"]:
            p = b["pads"][q]
            e = ball_eid[q]
            vi = via_ball.get(q)
            lay = res["routed"].get(q)
            if ctx.tht:
                lc = P.get("layer_caps") or {}
                pl = [l for l in sorted(P["h_layers"]) if any(cu["layer"] == l for cu in p["cu"])
                      and (l not in lc or l == lay) and not B.banned(p["net"], l)]
                pref = lay if lay is not None else (pl[0] if pl else L0)
                L.append("ESC %d %d -1 %d %d %d %d %d %s%s" % (aid, e, p["net"], q, p["x"], p["y"], pref,
                                                              ",".join(str(l) for l in pl) or "-", exit_tok(res, q)))
                esc_map[(aid, e)] = q
                continue
            if vi is None:
                L.append("ESC %d %d -1 %d %d %d %d %d %s%s" % (aid, e, p["net"], q, p["x"], p["y"], L0,
                                                              "-" if B.banned(p["net"], L0) else str(L0),
                                                              exit_tok(res, q)))
            else:
                v = res["vias_list"][vi]
                # A17: a capped layer is listed only for the escapes the plan put on it
                lc = P.get("layer_caps") or {}
                reach = [l for l in P["h_layers"] if l in v["occ"] and l != L0 and (l not in lc or l == lay)
                         and not B.banned(p["net"], l)]
                pref = lay if (lay is not None and lay in reach) else (reach[0] if reach else L0)
                x, y = site_xy[vi]
                L.append("ESC %d %d %d %d %d %d %d %d %s%s" % (aid, e, vi, p["net"], q, x, y, pref,
                                                              ",".join(str(l) for l in sorted(reach)) or "-",
                                                              exit_tok(res, q)))
            esc_map[(aid, e)] = q
        if "side" in DEST_PARTS:
            for q in ctx.cls["signal"]:
                t = dest_side(B, ctx, q)
                if t is not None:
                    L.append("DSIDE %d %d %d %d" % (aid, ball_eid[q], t[0], t[1]))
                    P["dest"]["dside"] += 1
        P["ball_eid"] = ball_eid
        P["site_xy"] = site_xy
    L.append("END")
    with open(path, "w", newline="\n", encoding="ascii") as f:
        f.write("\n".join(L) + "\n")
    return esc_map


def read_report(path):
    rep = {"arrays": {}, "esc": {}, "via": {}, "result": None}
    for line in open(path, encoding="ascii"):
        t = line.split()
        if not t:
            continue
        if t[0] == "ARRAY":
            d = {k: v for k, v in (x.split("=", 1) for x in t[2:])}
            rep["arrays"][int(t[1])] = d
        elif t[0] == "ESC":
            rep["esc"][(int(t[1]), int(t[2]))] = (t[3], t[4], int(t[5]))
        elif t[0] == "VIA":
            rep["via"][(int(t[1]), int(t[2]))] = t[3]
        elif t[0] == "RESULT":
            rep["result"] = line.strip()
    return rep


# ================================================================================================ run

def run_child(cmd, log, mem_limit_gb=6.0, timeout=900):
    """run a child process, polling its working set; kill it above mem_limit_gb. Returns (rc, out, peak bytes)."""
    t0 = time.time()
    proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    peak = 0
    out = []

    def reader():
        for line in proc.stdout:
            out.append(line.decode("utf-8", "replace"))
    th = threading.Thread(target=reader, daemon=True)
    th.start()
    h = wt.HANDLE(int(proc._handle)) if IS_WIN else proc.pid
    while proc.poll() is None:
        ws, pk = mem_info(h)
        peak = max(peak, pk, ws)
        if ws > mem_limit_gb * (1 << 30):
            log("  child above %.1f GB, killed" % mem_limit_gb)
            proc.kill()
            break
        if time.time() - t0 > timeout:
            log("  child timeout, killed")
            proc.kill()
            break
        time.sleep(0.2)
    try:
        _, pk = mem_info(h) if IS_WIN else (0, 0)   # POSIX: VmHWM is gone once the child is reaped
        peak = max(peak, pk)
    except Exception:
        pass
    proc.wait()
    th.join(5)
    return proc.returncode, "".join(out), peak


def array_of_point(plans, x, y):
    for aid, P in plans:
        if P["ctx"].in_fbox(x, y):
            return aid
    return None


def kl_json(path, obj):
    """PCBR_S1E_KEEPLAST: write a small JSON file atomically (a temp name, then os.replace): a reader never sees it
    partly written."""
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(obj, f, indent=1)
    os.replace(tmp, path)
    return path


def kl_seal(kl_d, n, out_dir, rec):
    """PCBR_S1E_KEEPLAST: seal child-finished round `n`. The live KL_FILES of `out_dir` are copied to kl\\r<n>\\, their
    [size, FNV-1a 64] taken from the copies go into rec["files"], then kl\\r<n>.json (rec) is written atomically, last:
    a kill before the rename leaves no marker for round n. Only after that is kl\\r<n-1>\\ removed (its marker stays as a
    timing record). Returns the marker path."""
    rd = os.path.join(kl_d, "r%d" % n)
    os.makedirs(rd, exist_ok=True)
    files = {}
    for name in KL_FILES:
        dst = os.path.join(rd, name)
        shutil.copyfile(os.path.join(out_dir, name), dst)
        files[name] = [os.path.getsize(dst), pcbr_io.fnv1a64_file(dst)]
    rec = dict(rec, files=files)
    mp = kl_json(os.path.join(kl_d, "r%d.json" % n), rec)
    if n > 1:
        shutil.rmtree(os.path.join(kl_d, "r%d" % (n - 1)), ignore_errors=True)
    return mp


def _kl_int(x):
    """An ARRAY token's integer value; None when absent or not an integer."""
    try:
        return int(x)
    except (TypeError, ValueError):
        return None


def _kl_sum(arrs, key):
    """The sum of an ARRAY token over the report's ARRAY lines; None when a line lacks it."""
    v = [_kl_int(a.get(key)) for a in arrs]
    return sum(v) if v and all(x is not None for x in v) else None


def kl_round_rec(n, rnd_row, rep, plans, t_s):
    """PCBR_S1E_KEEPLAST: the marker of round n (design §2.3) from its rounds[] entry, its report and the plans.
    work_s / work_share_s: the ARRAY lines' work / work_share in seconds of ESC_WORK_PER_S; wall_stop: the sum of the
    ARRAY wall_stop values; escapes / ok: ESC records / ESC ok; iters / searches / repaired: the sums of those ARRAY
    tokens (the stage plans one array per child: its own values; None without the token).
    limit_hit (review 乙-3): true whenever some ARRAY's realisation stopped on its work budget: work > work_share (the
    repair's stop at the share), or limit_hit_early. limit_hit_early: an ARRAY with work <= work_share whose
    negotiation may have taken its early work stop (escape.rs: it breaks when work > soft_w = w + 3/4 (share - w), w =
    the work after its first searches, so the final work is then > 3/4 share; never in its first iteration, where the
    work is w, so not with iters 1). It is true whenever that stop happened; it can also be true when the negotiation
    ended on its own and later steps carried the work past 3/4 share: the report does not tell these apart (an exact
    flag needs an escape.rs token). Record only: nothing reads either flag."""
    arrs = list(rep["arrays"].values())
    wk = [float(a.get("work", 0)) for a in arrs]
    sh = [float(a.get("work_share", 0)) for a in arrs]
    it = [_kl_int(a.get("iters")) for a in arrs]
    early = any(w <= s and 4 * w > 3 * s and (i is None or i >= 2) for w, s, i in zip(wk, sh, it))
    fails = Counter(a_ for (a_, e), v in rep["esc"].items() if v[0] == "fail")
    return {"kl": 1, "round": n, "plan_s": rnd_row["plan_s"], "rust_s": rnd_row["rust_s"], "peak_mb": rnd_row["peak_mb"],
            "failed": rnd_row["failed"], "work_s": round(sum(wk) / ESC_WORK_PER_S, 1),
            "work_share_s": round(sum(sh) / ESC_WORK_PER_S, 1),
            "limit_hit": early or any(w > s for w, s in zip(wk, sh)), "limit_hit_early": early,
            "iters": _kl_sum(arrs, "iters"), "searches": _kl_sum(arrs, "searches"), "repaired": _kl_sum(arrs, "repaired"),
            "wall_stop": sum(int(a.get("wall_stop", 0) or 0) for a in arrs),
            "escapes": len(rep["esc"]), "ok": sum(1 for v in rep["esc"].values() if v[0] == "ok"),
            "t_end_s": round(t_s, 2),
            "rows": [{"aid": aid, "ref": P["ctx"].fp["ref"], "sigma": fails.get(aid, 0)} for aid, P in plans]}


def run_board(board_dir, out_dir, variant="strict", exe=None, time_limit=280.0, max_rounds=3, only=None, pre=None,
              keeplast=None):
    """pre (SEE, `--pre`): a routes file of the copper so far; the plan sees it (pre_near) and every realisation gets
    `--pre` with it, so the kept round's escape.routes holds that copper + the escapes; the check's baseline is the
    check of the pre file itself. None: as before.
    keeplast (PCBR_S1E_KEEPLAST, `--keeplast`: the child's deadline in epoch seconds; None: as before): <out>\\kl\\ is
    made empty; each round writes kl\\r<N>.start.json at its start and kl\\r<N>.realise.json after its plan; each
    child-finished round is sealed (kl_seal); after a round that will be followed by another, the next one is not started
    when now + KL_FRAC x this round's realise seconds > keeplast (stop "no-room", kl\\skip.json); summary.keeplast =
    {stop "natural" | "no-room", frac, left_s, skipped: {round, now_s, est_s, deadline_s} or None}."""
    os.makedirs(out_dir, exist_ok=True)
    logf = open(os.path.join(out_dir, "plan_escape.log"), "a", encoding="utf-8")

    def log(s):
        print(s, flush=True)
        logf.write(s + "\n")
        logf.flush()
    t_board = time.time()
    B = BoardData(board_dir, out_dir)
    log("== %s (%s) %s" % (B.name, variant, time.strftime("%H:%M:%S")))
    if pre is not None:
        B.pre = pcbr_io.read_routes(pre)
        log("  SEE: copper so far %s: %d tracks, %d vias" % (pre, len(B.pre["tracks"]), len(B.pre["vias"])))
    arrs = find_arrays(B.b)
    all_arrs = arrs if DEST_PARTS else None      # PCBR_ESC_DEST: DZONE's facing rule sees every array of the board
    if only:
        arrs = [a for a in arrs if a["ref"] in only]
    excl = defaultdict(set)
    force_via = defaultdict(set)
    deepen = defaultdict(dict)      # X1: fid -> {ball: deeper target layer}
    rounds = []
    plans = None
    rep = None
    route_path = os.path.join(out_dir, "escape.routes")
    cache = {}
    r0_of = {}
    plan_time = Counter()
    kept = []                       # ROUNDS=auto: (round, failed, failed per array, plans, rep, esc_map)
    work_s = 0.0                    # realisation work of all rounds so far, in WORK_PER_S seconds
    n_rounds = max(max_rounds, ROUNDS_MAX) if ROUNDS_AUTO else max_rounds
    kl_d, kl_stop, kl_skip = None, "natural", None
    if keeplast is not None:        # PCBR_S1E_KEEPLAST: the sealed rounds' directory, made empty
        kl_d = os.path.join(out_dir, KL_DIR)
        shutil.rmtree(kl_d, ignore_errors=True)
        os.makedirs(kl_d)
    for rnd in range(n_rounds):
        if kl_d is not None:
            kl_json(os.path.join(kl_d, "r%d.start.json" % (rnd + 1)), {"round": rnd + 1, "t_s": round(time.time() - t_board, 2)})
        tp = time.time()
        plans = []
        for aid, a in enumerate(arrs):
            fid = a["fid"]
            key = (frozenset(excl[fid]), frozenset(force_via[fid]), frozenset(deepen[fid].items()))
            if fid in cache and cache[fid][0] == key:
                P = cache[fid][1]       # nothing changed for this array: keep its plan
            else:
                P = plan_array(B, a, variant, excl, force_via, log, r0_of.get(fid), deepen)
                cache[fid] = (key, P)
                r0_of.setdefault(fid, P["res"]["R0"])
                plan_time[fid] += P["seconds"]
            plans.append((aid, P))
        plan_s = time.time() - tp
        plan_path = os.path.join(out_dir, "escape_plan.txt")
        esc_map = write_plan(plan_path, B, plans, **({"arrays": all_arrs} if DEST_PARTS else {}))
        if kl_d is not None:
            kl_json(os.path.join(kl_d, "r%d.realise.json" % (rnd + 1)),
                    {"round": rnd + 1, "t_s": round(time.time() - t_board, 2), "plan_s": round(plan_s, 1)})
        rep_path = os.path.join(out_dir, "escape_report.txt")
        exe_ = exe or DEFAULT_EXE
        if os.path.basename(exe_).lower().startswith("escdrv"):
            cmd = [exe_, os.path.join(board_dir, "board.pcbr"), plan_path, route_path, "--report", rep_path,
                   "--time-limit", str(time_limit)]
        else:
            cmd = [exe_, "escape", os.path.join(board_dir, "board.pcbr"), plan_path, route_path, "--report", rep_path,
                   "--time-limit", str(time_limit)]
        if pre is not None:
            cmd += ["--pre", pre]
        tr = time.time()
        rc, out, peak = run_child(cmd, log)
        rust_s = time.time() - tr
        if rc not in (0, 1):
            log("  realisation failed rc=%s: %s" % (rc, out[-2000:]))
            return None
        rep = read_report(rep_path)
        nfail = sum(1 for v in rep["esc"].values() if v[0] == "fail")
        rw = sum(float(a.get("work", 0)) for a in rep["arrays"].values()) / ESC_WORK_PER_S
        work_s += rw
        rounds.append({"round": rnd + 1, "plan_s": round(plan_s, 1), "rust_s": round(rust_s, 1),
                       "peak_mb": round(peak / 2 ** 20), "failed": nfail, "work_s": round(rw, 1)})
        if kl_d is not None:        # PCBR_S1E_KEEPLAST: the round is child-finished: copy, then seal
            kl_seal(kl_d, rnd + 1, out_dir, kl_round_rec(rnd + 1, rounds[-1], rep, plans, time.time() - t_board))
        log("  round %d: plan %.1fs, realise %.1fs (peak %d MB), failed escapes %d; %s" % (
            rnd + 1, plan_s, rust_s, peak / 2 ** 20, nfail, rep["result"]))
        if ROUNDS_AUTO:
            per = Counter(a_ for (a_, e), v in rep["esc"].items() if v[0] == "fail")
            for src in (plan_path, rep_path, route_path):
                shutil.copyfile(src, "%s.r%d" % (src, rnd + 1))
            kept.append((rnd + 1, nfail, per, plans, rep, esc_map))
            best_before = min([k[1] for k in kept[:-1]] or [nfail + 1])
            if nfail == 0:
                break
            # past the usual rounds only while every round beats all before it and the realisation work stays
            # in budget (work units, so the number of rounds does not depend on the machine)
            if rnd + 1 >= max_rounds and (nfail >= best_before or work_s + rw > ROUNDS_WORK_S
                                          or rnd + 1 >= n_rounds):
                break
        elif nfail == 0 or rnd == max_rounds - 1:
            break
        # re-plan the failed pins (§2.5 item 4, §2.7 E1): L0 pins get vias, failed sites are excluded
        changed = 0
        for (aid, e), (st, why, _) in rep["esc"].items():
            if st != "fail":
                continue
            P = plans[aid][1]
            fid = P["ctx"].arr["fid"]
            q = esc_map[(aid, e)]
            vi = P["res"]["via_of"].get(q)
            if vi is None:
                if q not in force_via[fid]:
                    force_via[fid].add(q)
                    changed += 1
            else:
                if DEEPEN and why in ("congestion", "route"):
                    t = deepen_target(P, vi)
                    if t is not None:
                        if deepen[fid].get(q) != t:
                            deepen[fid][q] = t
                            changed += 1
                        continue
                key = P["res"]["vias_list"][vi]["key"]
                if (q, key) not in excl[fid]:
                    excl[fid].add((q, key))
                    changed += 1
        for (aid, vi), st in rep["via"].items():
            if st == "fail":
                P = plans[aid][1]
                v = P["res"]["vias_list"][vi]
                for q in v["balls"]:
                    excl[P["ctx"].arr["fid"]].add((q, v["key"]))
                    changed += 1
        if not changed:
            break
        if kl_d is not None and time.time() + KL_FRAC * rust_s > keeplast:
            # PCBR_S1E_KEEPLAST, stop rule A: the next round cannot finish (its realisation alone takes at least
            # KL_FRAC x this one's); the last round stays the kept one, as at a natural end
            now = time.time()
            kl_stop = "no-room"
            kl_skip = {"round": rnd + 2, "now_s": round(now - t_board, 2), "est_s": round(KL_FRAC * rust_s, 2),
                       "deadline_s": round(keeplast - t_board, 2)}
            kl_json(os.path.join(kl_d, "skip.json"), kl_skip)
            log("  keeplast: round %d not started (now %.1fs + %.1fs > deadline %.1fs)" % (
                kl_skip["round"], kl_skip["now_s"], kl_skip["est_s"], kl_skip["deadline_s"]))
            break
    kept_round = len(rounds)
    if ROUNDS_AUTO and kept:
        # the round with the fewest failed escapes among those where no array fails more than in the round the
        # fixed count would have ended on (round max_rounds, or the last one); ties to the later round
        ref = kept[min(max_rounds, len(kept)) - 1][2]
        ok = [k for k in kept if all(k[2].get(a_, 0) <= ref.get(a_, 0) for a_ in set(k[2]) | set(ref))]
        best = min(ok, key=lambda k: (k[1], -k[0]))
        if best[0] != kept[-1][0]:
            for src in (plan_path, rep_path, route_path):
                shutil.copyfile("%s.r%d" % (src, best[0]), src)
            plans, rep, esc_map = best[3], best[4], best[5]
            log("  keeping round %d (failed escapes %d; last round %d)" % (best[0], best[1], kept[-1][1]))
        kept_round = best[0]
        for k in kept:
            for src in (plan_path, rep_path, route_path):
                try:
                    os.remove("%s.r%d" % (src, k[0]))
                except OSError:
                    pass
    # exact check of the realised copper (B's checker, `pcbr check`)
    chk_path = os.path.join(out_dir, "escape_check.txt")
    rc, out, _ = run_child([PCBR_EXE, "check", os.path.join(board_dir, "board.pcbr"), route_path, "--report", chk_path],
                           log)
    viol = []
    if os.path.exists(chk_path):
        for line in open(chk_path, encoding="ascii", errors="replace"):
            t = line.split()
            if t and t[0] == "VIOL":
                viol.append(t[1:])
    ours = pcbr_io.read_routes(route_path)
    # baseline: the same check on no copper at all (violations of the bare board, e.g. a relief that only the
    # human's own track makes whole); those are not the escape's
    base = Counter()
    if viol:
        e_path = os.path.join(out_dir, "empty.routes")
        e_chk = os.path.join(out_dir, "empty_check.txt")
        if pre is not None:
            # SEE: the realised file holds the copper so far first (same labels), so its own check is the baseline
            e_path, e_chk = pre, os.path.join(out_dir, "pre_check.txt")
        else:
            with open(e_path, "w", encoding="ascii", newline="\n") as f:
                f.write("PCBR-ROUTES 1\nSTAGE escape\nEND\n")
        run_child([PCBR_EXE, "check", os.path.join(board_dir, "board.pcbr"), e_path, "--report", e_chk], log)
        if os.path.exists(e_chk):
            for line in open(e_chk, encoding="ascii", errors="replace"):
                t = line.split()
                if t and t[0] == "VIOL":
                    base[tuple(t[1:])] += 1
    nbase = 0
    left = []
    for vv in viol:
        if base[tuple(vv)] > 0:
            base[tuple(vv)] -= 1
            nbase += 1
        else:
            left.append(vv)
    log("  check rc=%d violations=%d (bare board %d)" % (rc, len(viol), nbase))
    # per array rows
    def item_xy(lbl):
        if lbl.startswith("T"):
            t = ours["tracks"][int(lbl[1:])]
            return t["a"]
        if lbl.startswith("V"):
            v = ours["vias"][int(lbl[1:])]
            return (v["x"], v["y"])
        if lbl.startswith("PAD"):
            p = B.b["pads"][int(lbl[3:])]
            return (p["x"], p["y"])
        return None
    viol_arr = Counter()
    viol_kinds = defaultdict(Counter)
    for vv in left:
        rel, a, bb = vv[0], vv[1], vv[2]
        xy = item_xy(a) or item_xy(bb)
        aid = array_of_point(plans, *xy) if xy else None
        viol_arr[aid] += 1
        viol_kinds[aid][rel] += 1
    rows = []
    b = B.b
    for aid, P in plans:
        ctx = P["ctx"]
        ar = rep["arrays"].get(aid, {})
        es = [(e, v) for (a_, e), v in rep["esc"].items() if a_ == aid]
        sig_n = len(ctx.cls["signal"])
        failed = [e for e, v in es if v[0] == "fail"]
        lay_used = Counter(int(v[1]) for e, v in es if v[0] == "ok" and int(v[1]) >= 0)
        lay_len = Counter()
        for e, v in es:
            if v[0] == "ok" and int(v[1]) >= 0:
                lay_len[int(v[1])] += v[2]
        # A17: per formerly-plane layer [cap (human escapes), human mm, our escapes, our mm]
        a17_row = {b["layers"][l]["name"]: [c, round(hl / 1e6, 2), lay_used.get(l, 0), round(lay_len.get(l, 0) / 1e6, 2)]
                   for l, (c, hl) in sorted((P.get("a17") or {}).items())}
        ours_v = sum(1 for v in ours["vias"] if ctx.in_fbox(v["x"], v["y"]))
        rows.append({
            "board": B.name, "variant": variant, "aid": aid, "ref": ctx.fp["ref"], "balls": ctx.arr["n"],
            "grid": "%dx%d" % (ctx.arr["nx"], ctx.arr["ny"]), "pitch_mm": [ctx.arr["px"] / 1e6, ctx.arr["py"] / 1e6],
            "style": "tht" if P["tht"] else ("inpad" if P["use_inpad"] else "dogbone"),
            "signal": sig_n, "plane": len(ctx.cls["plane"]), "local": len(ctx.cls["local"]), "nc": len(ctx.cls["nc"]),
            "flow": P["res"]["flow"], "sigma": len(failed),
            "fail_reasons": dict(Counter(v[1] for e, v in es if v[0] == "fail")),
            "layers_used": {b["layers"][l]["name"]: n for l, n in sorted(lay_used.items())},
            "vias_ours": ours_v, "vias_human": P["human_vias"],
            "violations": viol_arr.get(aid, 0), "violation_kinds": dict(viol_kinds.get(aid, {})),
            "lattice_um": P["lattice"][2] / 1000.0, "lattice_mode": P["lattice"][3],
            "plan_s": round(plan_time[ctx.arr["fid"]], 1), "realise_s": float(ar.get("seconds", 0.0)),
            "iters": int(ar.get("iters", 0)), "searches": int(ar.get("searches", 0)),
            "a17": a17_row,
        })
        if NET_GATES:
            rows[-1]["netw"] = P.get("netw")
        if DEST_PARTS:
            # PCBR_ESC_DEST: the plan's zone (depths, facing sides, node cap, DSIDE records) and the realiser's
            # ARRAY tokens of pass Z / SIDE (escape.rs, B7 + D11), as reported
            rows[-1]["dest"] = dict({k: v for k, v in (P.get("dest") or {}).items()},
                                    report={k: v for k, v in ar.items() if k in DEST_REPORT_KEYS})
        if pre is not None:
            # SEE: the realised file also holds the copper so far; count only the vias the escape added
            rows[-1]["vias_ours"] = ours_v - sum(1 for v in B.pre["vias"] if ctx.in_fbox(v["x"], v["y"]))
            rows[-1]["pre"] = P.get("pre")
        if P.get("vip_nofit") is not None:
            # VIPNOFIT (listed arrays only): planned in-pad vias, the realiser's VIAIN count (ARRAY vip_vias /
            # vip_vias_ok) and, by geometry, the vias of the realised file centred on this footprint's balls
            rows[-1]["vip_nofit"] = dict(P["vip_nofit"], realised=int(ar.get("vip_vias_ok", 0)),
                                         planned_viain=int(ar.get("vip_vias", 0)),
                                         centred=len(vip_centred_vias(B, ours["vias"], fids={ctx.arr["fid"]})))
    other = viol_arr.get(None, 0)
    summary = {"board": B.name, "variant": variant, "arrays": len(plans), "rounds": rounds, "kept_round": kept_round,
               "violations_total": len(viol), "violations_bare_board": nbase, "violations_outside_arrays": other,
               "wall_s": round(time.time() - t_board, 1), "check_rc": rc}
    if pre is not None:
        summary["pre"] = {"file": pre, "tracks": len(B.pre["tracks"]), "vias": len(B.pre["vias"])}
    if DEST_PARTS:
        summary["dest"] = {"parts": sorted(DEST_PARTS), "land": DEST_LAND, "ahead": DEST_AHEAD, "a2": DEST_A2,
                           "sidepen": DEST_SIDEPEN, "node_cap": DEST_NODE_CAP}
    if kl_d is not None:
        summary["keeplast"] = {"stop": kl_stop, "frac": KL_FRAC, "left_s": round(keeplast - time.time(), 2),
                               "skipped": kl_skip}
    vr = [r["vip_nofit"] for r in rows if "vip_nofit" in r]
    if B.vipin and vr:
        # VIPNOFIT (a run that planned a listed array only, so that an unlisted array's rows.json stays as it was on
        # a list board): the listed arrays planned here and the realised file's vias centred on listed balls
        summary["vip_nofit"] = {"arrays": len(vr), "planned": sum(r["signal"] + r["plane"] for r in vr),
                                "realised": sum(r["realised"] for r in vr),
                                "centred": len(vip_centred_vias(B, ours["vias"]))}
    with open(os.path.join(out_dir, "rows.json"), "w", encoding="utf-8") as f:
        json.dump({"summary": summary, "rows": rows}, f, indent=1)
    log("  done %.1fs" % summary["wall_s"])
    return summary, rows


PCBR_EXE = os.environ.get("PCBR_CHECK_EXE", os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "rs",
                                                         "target", "release", "pcbr" + plat.EXE))
DEFAULT_EXE = os.environ.get("PCBR_ESCAPE_EXE", PCBR_EXE)


# ================================================================================================ judge

def judge_board(board_dir, out_dir):
    """Judge side, run after `run` as its own step: the human's via objects inside each array box
    (human_vias_in_box on the same board.pcbr; arrays matched to rows.json by ref) written into rows.json as
    vias_human. Reads human.routes, so it never runs inside the router; its parse cache is a fresh directory."""
    import tempfile
    p = os.path.join(out_dir, "rows.json")
    j = json.load(open(p, encoding="utf-8"))
    cache = tempfile.mkdtemp(prefix="pe_judge_")
    try:
        B = BoardData(board_dir, cache, human=True)
        if B.r is None:
            print("judge: no human.routes in %s" % board_dir)
            return 1
        by_ref = {}
        for a in find_arrays(B.b, robust=False):   # the judge side: the rule as before, whatever PCBR_ARRAYS_ROBUST
            by_ref.setdefault(B.b["fps"][a["fid"]]["ref"], a)
        for r in j["rows"]:
            a = by_ref.get(r["ref"])
            r["vias_human"] = None if a is None else len(human_vias_in_box(Ctx(B, a), B.r))
        j["summary"]["judge"] = {"human_routes": pcbr_io.fnv1a64_file(os.path.join(board_dir, "human.routes"))}
    finally:
        shutil.rmtree(cache, ignore_errors=True)
    with open(p, "w", encoding="utf-8") as f:
        json.dump(j, f, indent=1)
    return 0


# ================================================================================================ table

def write_table(root, out_md):
    rows, sums = [], []
    for d in sorted(os.listdir(root)):
        p = os.path.join(root, d, "rows.json")
        if os.path.exists(p):
            j = json.load(open(p, encoding="utf-8"))
            rows.extend(j["rows"])
            sums.append(j["summary"])
    L = ["| board | array | balls | style | signal | layers used | σ | vias ours / human | checker viol. | time s |",
         "|---|---|---|---|---|---|---|---|---|---|"]
    for r in rows:
        lay = " ".join("%s:%d" % (k, v) for k, v in r["layers_used"].items())
        L.append("| %s | %s | %d | %s | %d | %s | %d | %d / %s | %d | %.1f |" % (
            r["board"][:3], r["ref"], r["balls"], r["style"], r["signal"], lay or "-", r["sigma"], r["vias_ours"],
            "-" if r.get("vias_human") is None else r["vias_human"], r["violations"], r["plan_s"] + r["realise_s"]))
    with open(out_md, "w", encoding="utf-8") as f:
        f.write("\n".join(L) + "\n")
    return rows, sums


def main(argv):
    start_watchdog()
    os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
    os.environ.setdefault("OMP_NUM_THREADS", "1")
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd = argv[1]
    opts = {}
    pos = []
    i = 2
    while i < len(argv):
        if argv[i].startswith("--"):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            pos.append(argv[i])
            i += 1
    if cmd == "plan":
        B = BoardData(pos[0], pos[1])
        arrs = find_arrays(B.b)
        plans = [(aid, plan_array(B, a, opts.get("variant", "strict"), {}, {}, print)) for aid, a in enumerate(arrs)]
        write_plan(os.path.join(pos[1], "escape_plan.txt"), B, plans)
        return 0
    if cmd == "run":
        only = set(opts["arrays"].split(",")) if "arrays" in opts else None
        r = run_board(pos[0], pos[1], opts.get("variant", "strict"), opts.get("exe"),
                      float(opts.get("time-limit", "90")), int(opts.get("rounds", "3")), only,
                      **({"pre": opts["pre"]} if "pre" in opts else {}),
                      **({"keeplast": float(opts["keeplast"])} if "keeplast" in opts else {}))
        return 0 if r else 1
    if cmd == "arrays":
        array_list(pos[0], pos[1])
        return 0
    if cmd == "judge":
        return judge_board(pos[0], pos[1])
    if cmd == "table":
        write_table(pos[0], pos[1])
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
