"""ESCFIRST (step 3 of the ladder, switch PCBR_S1E=1): pin arrays escaped before S3, slots as S3's pins.

Spec: design\\NEXT_DIRECTION_MERGED_FABLE.md §3.3 with §2c (leak), §2d (S5 and fixed copper), rulings R4 and R9.
Build logs: design\\ESCFIRST_BUILD_LOG.md (the module), design\\LADDER_BUILD_LOG.md (its pipeline block, branch
`ladder`). New lines only; nothing is imported from groups_first.py (ruling R4).

pipeline.py: one guarded block after S1p and before S3 (PCBR_S1E=1, hard tier, >= 1 array: REGION) calls run_stage();
every `pcbr detail` run then reads copy_for() of its board with s3_args() (--pre = plane copper + kept escapes,
PCBR_ONLY = the merged list); restore_source() runs after every S3 run on a copy; the vcap rerun gets a copy made from
board_v.pcbr; S5 and the sign-off run on the real board.

Per array (S0's `REGION ... array:<ref>` records, smallest footprint first; with PCBR_S1E_UNITS=planner the planner's
own list, `plan_escape.py arrays`, see UNITS_MODES; with PCBR_ARRAYS_ROBUST=1 the robust-only arrays after the others and
the stage limit ROBUST_STAGE_LIMIT_S when one runs, see ROBUST_*); STAGE_LIMIT_S is a backstop only (ruling 1, see the
constants):
  1. plan    `plan_escape.py run <in> <out> --arrays <ref>` in its own process, as written (its own re-plan rounds,
             realisations and check included). Its environment has PCBR_HUMAN_REF, PCBR_ESC_A17 and every
             judge-side key removed (child_env); its board dir holds a copy of board.pcbr and nothing else. Its
             `judge` step is never called (leak_guard refuses any planner step but `run` and `arrays`).
  2. realise `pcbr escape <board> <plan> <out> --pre <copper so far> --report <rep>`; the output holds the copper
             so far plus the new escapes (escape.rs:1905-1915, check.rs:715); the new items are the difference.
  3. check   `pcbr check` on (copper so far + new escapes) against `pcbr check` on the copper so far: a violation
             counts when it is not in the baseline (multiset; the copper so far is written first, so its labels
             are the same in both files).
  Keep rule (B's, ruling R9): an array is kept only when σ (its failed escapes in the realise report) = 0, the
  check adds no violation, every child ended (none killed at the backstop), and every slot lies on a role-S layer
  (S3 routes only there, board.rs:1985). Any other array falls back alone: S3 routes it as today.
  A kept array's escapes join the copper so far, so later arrays are realised and checked against them.

Hand-over (A's slots_as_pins): on a copy of the board for S3 only (board_s3.pcbr), each escaped ball of a kept
array is replaced as S3's pin by a pad at its slot: PAD of the ball's net at the slot point on the slot's layer,
copper `C x y SLOT_PAD_R`, clearances 0, owned by one synthetic footprint per kept array with vip 1. SERVED
(plane) balls leave their zone net's ONLY line. The pin lists go to S3 by PCBR_ONLY (`ONLY <net> <pid> ...`).
When the step-2 (S1p) list was edited, its anchor invariant is checked again on the merged list with this module's
own code (anchor_invariant, LADDER 丙-D6): every zone net in the list but not listed whole keeps a listed pad the plane
planner verified joined, on an S layer. A net that violates it gets its step-2 line back, the rest of the hand-over
stays (invariant_restore, 丙-F1); if the invariant still fails, or cannot be checked, run_stage hands nothing over
(fallback "invariant").
  - SLOT_PAD_R = 1000 nm = detail.rs INSIDE_MARGIN (:69). S3's access to a pad is a lattice node inside the pad
    copper by that margin (cost 0, no stub) or a dogleg stub from the pad centre (detail.rs:2343-2395). With this
    radius only a node exactly at the slot is inside, so S3's copper starts exactly at the slot point, which is
    exactly the escape track's end (stored M6: 2772 of 2772 slots). On the real board the two meet end to end,
    the joint opt's topology accepts (FORMAT.md §2 connectivity).
  - Clearances 0: the pad lies inside the fixed escape track's end cap, whose own clearances already bind; the
    real board has no pad there, so the copy adds no rule of its own beyond the ones the escape copper carries.
  - vip 1: a same-net pad on an outer layer whose footprint has vip 0 forbids a via touching it (check.rs:1721);
    the real board has only track copper there, so the copy must not forbid it either.

One source hash (the hard part, §3.3 "Build"):
  - The copy is the real board's bytes with three kinds of added lines only: one comment line after the header,
    `# S3COPY base=<hash of the real board> fps=<F> pads=<P> slots=<k>`; FP lines with fid >= F; PAD and `CU P`
    lines with pid >= P. Readers skip '#' lines (board.rs:930, pcbr_io._lines). strip_copy() removes exactly those
    lines and must give back the real board byte for byte; make_s3_board() asserts it when it writes the copy.
  - Every routes file that enters S3 (the --pre copper) carries the real board's hash. S3 on the copy writes the
    copy's hash. restore_source() then rewrites that one SOURCE line to the real board's hash, after checking:
    the file's SOURCE is the copy's hash; the copy strips to the real board (hash equal); the real board's hash is
    the base the copy names. Routes records carry net, layer, span and profile ids only (FORMAT.md §2; T's 4th
    field is a profile id), and every one of those records is byte-equal in the copy and the real board (the strip
    proof), so S3's routes mean the same on both. Pad and footprint ids, the only ids the copy adds, never appear.
  - So S5 and the sign-off read routes whose SOURCE is the board they run on, and the copy's hash never leaves S3.
  - The copy is derived from whatever file S3 would otherwise read: board.pcbr for the strict run, board_v.pcbr
    for the vcap rerun (pipeline.py:1669-1683). make_s3_board(real, slots.json) takes the slot set from the stage
    and checks that the real board has the same footprint and pad counts and the same balls (net, position).

Usage (stand-alone):
  python s1_escape.py run <workdir> [--board F] [--exe pcbr.exe] [--pre F] [--only F] [--out D] [--arrays R1,R2]
                          [--stage-limit S] [--units planner]   (PCBR_ARRAYS_ROBUST=1 in the environment: robust)
  python s1_escape.py control <workdir> --array REF [--exe pcbr.exe] [--out D] [--backstop S]   (ruling 1's control)
  python s1_escape.py copy <real_board> <slots.json> <out_board_s3>
  python s1_escape.py restore <routes> <board_s3> <real_board>
"""
import json
import math
import os
import re
import shutil
import subprocess
import sys
import time
from collections import Counter

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402  (read / write routes, FNV-1a 64; used as is)

# ------------------------------------------------------------------------------------------------ constants
# Time (director's ruling 1, 11-18 13:3x): time never decides the keep rule in normal operation. STAGE_LIMIT_S and the
# per-array backstop only bound a stuck stage; the box timing step must show zero time cuts on all 33 HT boards, and if
# a board needs more, these are raised inside the hour budget (H37 total <= 3240 s). A time cut that still happens is
# marked on the array's row (time_cut, reason "time-cut") and gets one alone-rerun control (control_rerun, diagnostic).
STAGE_LIMIT_S = 300.0     # wall-s backstop of the whole stage (§3.3, est. from CAMPAIGN.md:134)
ARRAY_BACKSTOP_S = None   # per-array backstop, wall-s; None = all the stage room left, so an array that finishes while
                          # the stage has room is never cut (ruling 1)
CONTROL_BACKSTOP_S = 3600.0   # the alone-rerun control's backstop (diagnostic, not on the scored path)
ESC_TIME_LIMIT_S = 90.0   # `pcbr escape --time-limit` (work-s, deterministic), the planner's CLI default (plan_escape.py:3485)
PLAN_ROUNDS = 3           # the planner's re-plan rounds, its default (plan_escape.py:3485)
PLAN_VARIANT = "strict"   # the planner's default variant
MIN_START_S = 5.0         # an array with less stage room than this is not started (a time cut, marked)
# Wall stops (code check 甲-1, director 11-18 16:4x): `pcbr escape` stops negotiation / repair at a wall backstop of
# 2 x --time-limit (escape.rs:1833), so the copper and σ of a realisation that reaches it depend on the machine. Every
# realisation is looked at: each of the planner's rounds (rows.json summary.rounds[].rust_s >= WALL_FACTOR x
# ESC_TIME_LIMIT_S: the round's wall seconds include process start and board load, so a wall stop always passes it,
# and a round that ends just under the backstop is counted too) plus the kept round's report, and the stage's own
# realisation (its report's ARRAY wall_stop=1, or its wall seconds against the same bound). An array with a wall stop,
# and every later array of the board (they are planned, realised and checked against the copper so far), is a time
# cut with reason "wall"; the keep decision itself is unchanged. The record counts them (time_cuts, wall_stops).
WALL_FACTOR = 2.0
# Rung G switch 3 (PCBR_S1E_SERVED=1, G_SYNTH_20261120.md): an array that failed only on its signal escapes (keep-rule
# reasons within SERVED_REASONS: σ, the union check, slot layers; no error, no time cut, a realisation) still hands over
# its served power balls: the items of `esc_new.routes` on zone nets (kind Z) with a SERVED ball in the array and no
# SLOT there, kept only when (copper so far + those items) has zero new violations in its own `pcbr check` (child step
# "check-served"). Its signal escapes are not kept (row kept stays False, its signal balls stay S3's pins).
SERVED_REASONS = {"sigma", "check", "slot-layer"}
# Rung H switch 2 (PCBR_S1E_BALL=1, H_SYNTH_20261120.md row 2; H_DIRECTION_A_FABLE.md §3.4; H_CROSS_B_on_A.md §5.1, §2.6):
# σ is no reason to drop an array. An array whose only keep-rule reason is σ (no error, no time cut, a clean union check,
# every slot on a role-S layer) hands over its realised signal escapes (_ball_try): the SLOTs of nets that are not zone
# nets (kind Z) and the items of `esc_new.routes` on those nets. Its failed balls stay S3's pins with no copper (the
# items of a signal net with no SLOT in the array are left out: no via pins); a zone net's copper and its SLOTs are not
# handed over by BALL, only by G's own rule: with PCBR_S1E_SERVED the served balls go along exactly as _served_try picks
# them. The items handed over get their own `pcbr check` (child step "check-ball") unless they are all of the union's
# new items. The row's `kept` keeps its meaning (σ 0 and clean); a BALL array has ball_kept.
# Rung H, PCBR_S1E_KEEPLAST=1 (design\H_KEEPLAST_DESIGN_20261121.md; with SEE and no PAIRFIRST planner board only): a cut
# array hands its last finished round to the keep rule. The planner child gets `--keeplast <dl_child>` and is killed at
# dl_child = deadline - min(KL_RESERVE_S, KL_RESERVE_FRAC x the array's room), so the stage keeps that much for its own
# union check; the child does not start a round that cannot finish (stop rule A, plan_escape.KL_FRAC) and seals every
# finished round in <plan>\kl\r<N>\ + kl\r<N>.json (written last, atomically, with the files' hashes). After a kill the
# stage reads only the highest sealed round whose files verify (kl_read, stop rule B), never the live files; then
# today's code runs unchanged (union check, keep rule, SERVED, BALL, slots_as_pins). Every array row gets `kl`.
# The 20 s reserve can kill an array that is uncut today (review 乙-2): H01 IC14, the arm's control, has 5.1 s of margin
# to dl_child on HINT (interim roles) and 7.0 s on HROLES; in the KEEPLAST arm (33ce2b5) it was unaffected (σ 217 as on
# HROLES, both rounds finished, no kill).
KL_RESERVE_S = 20.0
KL_RESERVE_FRAC = 0.25
# After a kill of the planner child (review 乙-1) its sealed round is salvaged only when the kill left the stage room for
# its checks: deadline - now >= min(KL_POST_MIN_S, KL_POST_FRAC x the reserve) when the child returned. A fast kill
# (Linux: os.killpg, at once) leaves the whole reserve, so this never binds on the box; a slow one (Windows: taskkill and
# wait, up to ~60 s) takes the plain cut path at once (kl.error "no post room ...") instead of starting checks that would
# be killed too. With the switch on no child is started once its room is gone: it is cut as a killed child, without a
# process (kl.not_started). kl.kill_s = how long past dl_child the killed planner child took to return.
KL_POST_MIN_S = 5.0
KL_POST_FRAC = 0.5
KL_DIR = "kl"
KL_FILES = ("escape_plan.txt", "escape_report.txt", "escape.routes")   # = plan_escape.KL_FILES
STAGE_DIR = "s1e"         # the stage's directory in the board's work dir
PLANES_JSON = "planes.json"   # the plane planner's --json (plan_planes.py), next to the step-2 ONLY file (丙-D6)
SLOT_PAD_R = 1000         # nm, = detail.rs INSIDE_MARGIN (:69): only a lattice node exactly at the slot is inside
SLOT_PAD_CLR = 0          # nm, own clearance and hole clearance of a slot pad (the escape copper's rules bind)
SLOT_FP_VIP = 1           # the slot pads' footprint allows via-in-pad (check.rs:1721), as the real board does
SLOT_FP_REF = "ESCSLOT:"  # + the array's ref: the synthetic footprint of one kept array's slot pads
COPY_TAG = b"# S3COPY "
PLANNER = os.path.join(HERE, "plan_escape.py")
PLANNER_STEPS = ("run", "arrays")  # the only plan_escape.py steps this stage calls (never `judge`, §2c); `arrays` reads
                                   # board.pcbr only (rung H, PCBR_S1E_UNITS=planner)
# Rung H, PCBR_S1E_UNITS=planner (H_SYNTH_20261120.md row 5; H_DIRECTION_B_FABLE.md §3.5): the stage's unit list is the
# planner's own array list (`plan_escape.py arrays` on the planner's board dir, find_arrays), not S0's `REGION array:`
# records, so an array without an S0 region gets the stage too. S0 writes those regions with the same detector, but only on
# a board with neck rows (ingest.py, A10(1)): H10 (U3, U1) has none. triggers() then runs the stage on every hard-tier
# board; array_units(scan, planner=...) keeps the order (pads, then S0's rid, an array with no region after those with
# one); rid is only recorded (None without a region). The record gets `units`: the planner's list, S0's, the arrays added,
# region-only refs, and the rejected footprints of ARRAY_LIST_MIN_PADS pads or more with their test (a read-out). When the
# step fails the stage takes S0's regions (units ok false). The added arrays run under the same keep and hand-over rules.
# Off (unset, empty or 0): nothing of this is reached, and every record and signature is as before.
UNITS_MODES = ("planner",)
UNITS_ENV = "PCBR_S1E_UNITS"
ARRAYS_DIR = "arrays"     # the `arrays` step's out dir in the stage dir (arrays.json, the planner's board cache)
# Rung H ARRAYS_ROBUST order (PCBR_ARRAYS_ROBUST=1; the UROB ladder, 11-21: on H16 and H17 the robust-only arrays, smaller,
# ran first and used the stage room, so U1 was killed at the backstop with 87 / 61 s left). The robust-only arrays are the
# `arrays` step's robust_only ones (plan_escape.array_list: find_arrays(robust=False) does not return the footprint); the
# step runs under PCBR_S1E_UNITS=planner already and, with this switch, without it too (its board cache becomes the first
# array's planner cache, as under UNITS). robust_order: the units the rule as before also finds run first, in their order
# as before (the units' order rule keeps their relative order: pads, then rid / the planner's order); the robust-only
# units after them, in the same order rule among themselves. When S1e runs at least one robust-only unit, the stage
# backstop is ROBUST_STAGE_LIMIT_S instead of STAGE_LIMIT_S (ruling 1: raised inside the hour budget; at most 240 s more
# on such a board, taken from S3R's room, avail = HT_TIMEOUT - S3R_RESERVE - elapsed); else STAGE_LIMIT_S. When the step
# fails the order and the limit are as before (record robust ok false). The record gets `robust`; S1e's signature
# ROBUST_SIG. Off: none of this is reached, every record and signature as before.
ROBUST_ENV = "PCBR_ARRAYS_ROBUST"
ROBUST_STAGE_LIMIT_S = 540.0
ROBUST_SIG = "|rorder"
HUMAN_KEYS = ("PCBR_HUMAN_REF", "PCBR_ESC_A17")             # removed from every child (§2c)
JUDGE_KEYS = ("PCBR_TARGETS",)                              # ingest.JUDGE_ENV
JUDGE_WORDS = ("HUMAN", "JUDGE", "EXCESS", "ALL4", "VERDICT")  # ingest.JUDGE_ENV_WORDS, applied with no exemption
# Rung H, PCBR_S1E_DEST=1 (design\H_DEST_DESIGN_20261121.md B1, B4, B7 with Part C; review H_DEST_REVIEW_FABLE.md D11,
# D13): where each escape ends. The planner writes DZONE / DSIDE records (plan_escape.py DEST_*), the realiser extends
# each routed escape outward to a zone end in its pass Z and prefers the arc facing the net's other end (escape.rs).
# The stage's part: dest_config (PCBR_S1E_DEST, the mask PCBR_S1E_DEST_PARTS = zone, side or zone,side, default both, and
# the tuning keys DEST_TUNE_KEYS) sets PCBR_ESC_DEST=<parts> and the tuning keys in its children's environment;
# child_env strips every hand-set PCBR_ESC_DEST* key (D13), so only the stage switches the planner. Read-outs: per
# array the realiser's DEST tokens and DEND lines (read_dest_report), per board the sums, the ends handed over by class
# and dest_corridor_cut_later (a handed-over slot's corridor that a later array's handed-over copper of another net
# enters). Off: none of this is reached and every record is as before.
DEST_PARTS_ALL = ("zone", "side")
DEST_ENV_PREFIX = "PCBR_ESC_DEST"
DEST_TUNE_KEYS = ("PCBR_ESC_DEST_LAND", "PCBR_ESC_DEST_AHEAD", "PCBR_ESC_DEST_SIDEPEN")
DEST_SUM_KEYS = ("zone_ends", "zone2_ends", "legacy_ends", "side_on", "side_off", "side_none", "audit_cut", "zone_peeled",
                 "zone_thermal", "zone_sides_closed", "zone_work", "zone_cap", "zone_stop", "zone_searches", "zone_iters",
                 "zone_nodes", "legacy_nodes", "pops")
DEST_END_COLS = ("pad", "class", "side", "arc", "audit", "why", "x", "y", "cx", "cy", "band")


class LeakError(Exception):
    pass


class SourceError(Exception):
    pass


# ------------------------------------------------------------------------------------------------ leak rule

def child_env(exe=None, base=None):
    """The environment of every child of this stage: the caller's, minus the human keys (PCBR_HUMAN_REF,
    PCBR_ESC_A17) and every judge-side key (ingest's list and words, PCBR_ROLE_HUMAN included); one BLAS thread."""
    env = dict(os.environ if base is None else base)
    for k in list(env):
        ku = k.upper()
        if ku in HUMAN_KEYS or ku in JUDGE_KEYS or any(w in ku for w in JUDGE_WORDS) or ku.startswith(DEST_ENV_PREFIX):
            del env[k]
    env["OPENBLAS_NUM_THREADS"] = "1"
    env["OMP_NUM_THREADS"] = "1"
    if exe:
        env["PCBR_CHECK_EXE"] = exe      # the planner's own `pcbr check` (plan_escape.py:3402)
        env["PCBR_ESCAPE_EXE"] = exe
    return env


def dest_config(env):
    """PCBR_S1E_DEST: None when the switch is off (PCBR_S1E_DEST != "1"), else {"parts": "zone,side" | "zone" | "side"
    (PCBR_S1E_DEST_PARTS, default both), "tune": {tuning key: value} for the DEST_TUNE_KEYS that are set}. A bad mask or a
    tuning value that is not a number raises ValueError."""
    if (env.get("PCBR_S1E_DEST") or "").strip() != "1":
        return None
    v = (env.get("PCBR_S1E_DEST_PARTS") or "").strip() or ",".join(DEST_PARTS_ALL)
    ps = {p.strip() for p in v.split(",") if p.strip()}
    if not ps or not ps <= set(DEST_PARTS_ALL):
        raise ValueError("PCBR_S1E_DEST_PARTS must be zone, side or zone,side, not %r" % v)
    tune = {}
    for k in DEST_TUNE_KEYS:
        x = (env.get(k) or "").strip()
        if x:
            float(x)
            tune[k] = x
    return {"parts": ",".join(p for p in DEST_PARTS_ALL if p in ps), "tune": tune}


def dest_sig(dest):
    """S1e's signature part of PCBR_S1E_DEST ('' when off): `|dest`, `|dest:zone` or `|dest:side` under the mask, then
    `|<key>=<value>` for each tuning key set (land, ahead, sidepen)."""
    if not dest:
        return ""
    s = "|dest" if dest["parts"] == ",".join(DEST_PARTS_ALL) else "|dest:" + dest["parts"]
    return s + "".join("|%s=%s" % (k[len(DEST_ENV_PREFIX) + 1:].lower(), v) for k, v in sorted(dest["tune"].items()))


def dest_env(env, dest):
    """The children's environment under DEST: PCBR_ESC_DEST=<parts> and the tuning keys (child_env stripped any)."""
    env = dict(env)
    env["PCBR_ESC_DEST"] = dest["parts"]
    env.update(dest["tune"])
    return env


def units_config(env):
    """PCBR_S1E_UNITS: None when off (unset, empty or 0), else the mode ("planner"). Any other value raises ValueError."""
    v = (env.get(UNITS_ENV) or "").strip()
    if v in ("", "0"):
        return None
    if v not in UNITS_MODES:
        raise ValueError("%s must be one of %s (or unset / 0), not %r" % (UNITS_ENV, ", ".join(UNITS_MODES), v))
    return v


def units_sig(units):
    """S1e's signature part of PCBR_S1E_UNITS ('' when off): `|units`."""
    return "|units" if units else ""


def robust_config(env):
    """PCBR_ARRAYS_ROBUST=1 (stripped), as plan_escape._arrays_robust and pipeline._arrays_robust_on read it: True; unset
    or any other value: False."""
    return (env.get(ROBUST_ENV) or "").strip() == "1"


def robust_sig(on):
    """S1e's signature part of the ARRAYS_ROBUST order and stage limit ('' when off): ROBUST_SIG."""
    return ROBUST_SIG if on else ""


def robust_order(units, lst):
    """PCBR_ARRAYS_ROBUST: (units in run order, refs of the robust-only units in that order). lst: the `arrays` step's
    dict (arrays.json; "robust": true and each array's robust_only). A unit is robust-only when its ref is listed and
    every listed array of that ref is robust_only; every other unit (a ref the rule as before finds, or one the step does
    not list) runs first, in its order in `units`, the robust-only units after them, in their order in `units`."""
    ro, old = set(), set()
    for a in lst.get("arrays", []):
        (ro if a.get("robust_only") else old).add(a["ref"])
    ro -= old
    first = [u for u in units if u["ref"] not in ro]
    last = [u for u in units if u["ref"] in ro]
    return first + last, [u["ref"] for u in last]


def read_dest_report(path):
    """PCBR_S1E_DEST: the realiser's DEST read-out of a `pcbr escape --report` file: the ARRAY tokens of pass Z / SIDE
    summed over the arrays that have them (DEST_SUM_KEYS; ring_why and zone_split merged; zone_depth, zone_a1, zone_a2,
    zone_p3, zone_cside per array) and one row per DEND line (DEST_END_COLS). None when the file has no DEST tokens."""
    if not path or not os.path.exists(path):
        return None
    sums, why, split, per, ends = Counter(), Counter(), {}, [], []
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t[:1] == ["DEND"] and len(t) >= 14:
                ends.append([int(t[3]), t[4], t[5], t[6], t[7], t[8]] + [int(x) for x in t[9:14]])
            elif t[:1] == ["ARRAY"] and len(t) >= 2:
                kv = dict(x.split("=", 1) for x in t[2:] if "=" in x)
                if "zone_ends" not in kv:
                    continue
                for k in DEST_SUM_KEYS:
                    sums[k] += int(kv.get(k) or 0)
                for x in (kv.get("ring_why") or "-").split(","):
                    if ":" in x:
                        why[x.split(":")[0]] += int(x.split(":")[1])
                for x in (kv.get("zone_split") or "-").split(","):
                    if ":" in x:
                        k_, v_ = x.split(":")
                        s_ = split.setdefault(k_, [0, 0, 0])
                        for i, n in enumerate(v_.split("/")):
                            s_[i] += int(n)
                per.append({"aid": int(t[1]), "depth": [int(x) for x in kv["zone_depth"].split(",")],
                            "a1": int(kv["zone_a1"]), "a2": int(kv["zone_a2"]), "p3": int(kv["zone_p3"]),
                            "cside": int(kv["zone_cside"])})
    if not per:
        return None
    return dict({k: sums[k] for k in DEST_SUM_KEYS}, ring_why=dict(sorted(why.items())), split=dict(sorted(split.items())),
                arrays=per, ends=ends)


def _seg_seg(a, b, c, d):
    """Distance between segments ab and cd (nm)."""
    def orient(p, q, r):
        v = (q[0] - p[0]) * (r[1] - p[1]) - (q[1] - p[1]) * (r[0] - p[0])
        return (v > 0) - (v < 0)
    o1, o2, o3, o4 = orient(a, b, c), orient(a, b, d), orient(c, d, a), orient(c, d, b)
    if o1 * o2 < 0 and o3 * o4 < 0:
        return 0.0
    return min(pcbr_io._seg_dist(c[0], c[1], a[0], a[1], b[0], b[1]), pcbr_io._seg_dist(d[0], d[1], a[0], a[1], b[0], b[1]),
               pcbr_io._seg_dist(a[0], a[1], c[0], c[1], d[0], d[1]), pcbr_io._seg_dist(b[0], b[1], c[0], c[1], d[0], d[1]))


def dest_corridor_audit(hand):
    """PCBR_S1E_DEST, stage side (B4, count only): hand = [(row, slots handed over, routes handed over)] in the order
    the arrays were escaped. A handed-over slot with a DEND corridor (x y -> cx cy, half-width band) is cut later when
    a track of another net on its layer, or a via of another net (on every layer: the stage does not read spans),
    handed over by a later array comes closer to the corridor than band + its own half width. Sets row["dest"]
    ["cut_later"] and ["handed"] (slots handed over by end class); returns (cut, checked, handed by class)."""
    cut, checked, handed = 0, 0, Counter()
    for i, (row, slots, _) in enumerate(hand):
        d = row.get("dest")
        if not d:
            continue
        by_pad = {e[0]: e for e in d.get("ends") or []}
        later_t = [t for _, _, r in hand[i + 1:] for t in r["tracks"]]
        later_v = [v for _, _, r in hand[i + 1:] for v in r["vias"]]
        n_cut, h = 0, Counter()
        for s in slots:
            e = by_pad.get(s["ball"])
            if e is None:
                continue
            h[e[1]] += 1
            a, b, band = (e[6], e[7]), (e[8], e[9]), e[10]
            hit = any(t["net"] != s["net"] and t["layer"] == s["layer"]
                      and _seg_seg(a, b, tuple(t["a"]), tuple(t["b"])) < band + t["width"] / 2.0 for t in later_t) \
                or any(v["net"] != s["net"] and pcbr_io._seg_dist(v["x"], v["y"], a[0], a[1], b[0], b[1]) < band + v["dia"] / 2.0
                       for v in later_v)
            n_cut += 1 if hit else 0
        d["cut_later"], d["handed"] = n_cut, dict(sorted(h.items()))
        cut += n_cut
        checked += sum(h.values())
        handed.update(h)
    return cut, checked, dict(sorted(handed.items()))


_INGEST = []


def leak_guard(argv, env):
    """Refuse a child that could read judge-side data: a human / judge key in its environment, a planner step other
    than `run`, a --judge-dir argument; then A's structural guard (ingest.check_router_call) when importable."""
    for k in env:
        ku = k.upper()
        if ku in HUMAN_KEYS or ku in JUDGE_KEYS or any(w in ku for w in JUDGE_WORDS):
            raise LeakError("child env carries %s" % k)
    if any(str(a).lower() in ("--judge-dir", "judge") for a in argv[1:]):
        raise LeakError("judge step or judge dir in %r" % (argv,))
    if any(os.path.basename(str(a)).lower() == "plan_escape.py" for a in argv):
        i = [os.path.basename(str(a)).lower() for a in argv].index("plan_escape.py")
        if i + 1 >= len(argv) or argv[i + 1] not in PLANNER_STEPS:
            raise LeakError("planner step %r is not one of %s" % (argv[i + 1:i + 2], PLANNER_STEPS))
    if not _INGEST:
        try:
            import ingest
            _INGEST.append(ingest)
        except Exception:  # noqa: BLE001  (the guard below is A's; ours above already holds)
            _INGEST.append(None)
    if _INGEST[0] is not None:
        try:
            _INGEST[0].check_router_call(list(argv[1:]), env, own=())
        except _INGEST[0].LeakError as e:
            raise LeakError(str(e))


def _kill_tree(p):
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(p.pid)], capture_output=True, timeout=30)
        else:
            import signal
            os.killpg(p.pid, signal.SIGKILL)
    except Exception:  # noqa: BLE001
        pass
    try:
        p.kill()
    except Exception:  # noqa: BLE001
        pass
    try:
        p.wait(30)
    except Exception:  # noqa: BLE001
        pass


def run_child(cmd, env, timeout, log_path):
    """Run one child (the leak guard first), output appended to log_path; on timeout kill its whole tree (the
    planner's own pcbr children too). Returns (rc, seconds, timed_out)."""
    leak_guard(cmd, env)
    t0 = time.time()
    kw = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    with open(log_path, "ab") as f:
        f.write(("$ %s\n" % " ".join(str(c) for c in cmd)).encode("utf-8", "replace"))
        f.flush()
        p = subprocess.Popen([str(c) for c in cmd], stdout=f, stderr=subprocess.STDOUT, env=env, **kw)
        try:
            rc = p.wait(timeout=max(0.1, timeout))
            out = False
        except subprocess.TimeoutExpired:
            _kill_tree(p)
            rc, out = -9, True
    return rc, time.time() - t0, out


# ------------------------------------------------------------------------------------------------ board scan

def _eol(data):
    return b"\r\n" if b"\r\n" in data[:4096] else b"\n"


def scan_board(path=None, data=None):
    """Light line scan of a board.pcbr (only what this stage needs). Returns a dict: hash, layers {idx: role},
    nets {nid: kind}, fps {fid: {...}}, pads {pid: {...}}, arrays [(rid, ref)], line positions."""
    if data is None:
        with open(path, "rb") as f:
            data = f.read()
    s = {"hash": pcbr_io.fnv1a64_bytes(data), "layers": {}, "nets": {}, "fps": {}, "pads": {}, "arrays": [],
         "header": -1, "last_fp": -1, "last_pad": -1, "eol": _eol(data), "has_tag": False}
    for i, raw in enumerate(data.splitlines(True)):
        t = raw.split()
        if not t:
            continue
        if t[0].startswith(b"#"):
            if raw.startswith(COPY_TAG):
                s["has_tag"] = True
            continue
        kw = t[0]
        if s["header"] < 0:
            s["header"] = i
        elif kw == b"LAYER":
            s["layers"][int(t[1])] = t[5].decode("ascii") if len(t) > 5 else "S"
        elif kw == b"NET":
            s["nets"][int(t[1])] = t[5].decode("ascii") if len(t) > 5 else "S"
        elif kw == b"REGION":
            name = pcbr_io.dec(t[4].decode("ascii")) if len(t) > 4 else ""
            if name.startswith("array:"):
                s["arrays"].append((int(t[1]), name[len("array:"):]))
        elif kw == b"FP":
            s["fps"][int(t[1])] = {"ref_tok": t[2].decode("ascii"), "ref": pcbr_io.dec(t[2].decode("ascii")),
                                   "x": int(t[3]), "y": int(t[4]), "side": t[6].decode("ascii"), "vip": int(t[7])}
            s["last_fp"] = i
        elif kw == b"PAD":
            s["pads"][int(t[1])] = {"fid": int(t[2]), "num": t[3].decode("ascii"), "net": int(t[4]),
                                    "x": int(t[5]), "y": int(t[6]), "attr": t[7].decode("ascii")}
            s["last_pad"] = i
        elif (kw == b"CU" and len(t) > 1 and t[1] == b"P") or kw in (b"MASK", b"DIE", b"FREEPAD"):
            s["last_pad"] = max(s["last_pad"], i)
        elif kw == b"VIPIN":
            # VIPNOFIT (FORMAT.md Change 2026-11-22): [fid, cls, sid, dia, drill]; the key only with such records
            s.setdefault("vipin", []).append([int(x) for x in t[1:6]])
    return s


def vip_centres(c):
    """VIPNOFIT: the stage's listed ball centres (nofit_list.listed_ball_centres of the board), once per stage; {}
    without VIPIN records (then never read from the file)."""
    if "vip_centres" not in c:
        c["vip_centres"] = {}
        if c["scan"].get("vipin"):
            import nofit_list
            c["vip_centres"] = nofit_list.listed_ball_centres(c["board"])
    return c["vip_centres"]


def vip_count(c, vias):
    """VIPNOFIT: how many of `vias` (routes via dicts) are centred on a listed ball"""
    import nofit_list
    return len(nofit_list.centred_list(vip_centres(c), vias))


def array_units(scan, planner=None):
    """S0's arrays, one unit per distinct ref, ordered by the footprint's pad count (smallest first), then rid.
    planner (PCBR_S1E_UNITS=planner: the refs of the `arrays` step, find_arrays' order; None = as before): one unit per
    distinct planner ref instead, rid = S0's region of that ref or None; order: pads, then the arrays with a region by
    rid, then those without one in the planner's order (so a board whose arrays all have a region keeps its order).
    Returns [{"ref", "rid", "fids", "pads"}]."""
    by_ref = {}
    for rid, ref in scan["arrays"]:
        by_ref.setdefault(ref, rid)
    npads = Counter(p["fid"] for p in scan["pads"].values())
    if planner is not None:
        refs = []
        for ref in planner:
            if ref not in refs:
                refs.append(ref)
        units = []
        for k, ref in enumerate(refs):
            fids = [f for f, fp in scan["fps"].items() if fp["ref"] == ref]
            rid = by_ref.get(ref)
            units.append({"ref": ref, "rid": rid, "fids": fids, "pads": sum(npads[f] for f in fids),
                          "_key": (rid is None, rid if rid is not None else k)})
        units.sort(key=lambda u: (u["pads"], u["_key"]))
        for u in units:
            del u["_key"]
        return units
    units = []
    for ref, rid in by_ref.items():
        fids = [f for f, fp in scan["fps"].items() if fp["ref"] == ref]
        units.append({"ref": ref, "rid": rid, "fids": fids, "pads": sum(npads[f] for f in fids)})
    units.sort(key=lambda u: (u["pads"], u["rid"]))
    return units


def planner_arrays(c, out, deadline):
    """PCBR_S1E_UNITS=planner: the planner's own array list, `plan_escape.py arrays <planner board dir> <out>\\arrays` in
    its own process (child_env, leak_guard; killed at the stage backstop). Returns (arrays.json's dict or None, seconds,
    error or None). Its board cache (cache_board.pkl) becomes the first array's planner cache (the planner checks its key)."""
    ad = os.path.join(out, ARRAYS_DIR)
    os.makedirs(ad, exist_ok=True)
    cmd = [c["py"], "-I", PLANNER, "arrays", c["in_dir"], ad]
    c.setdefault("children", []).append({"ref": None, "step": "arrays", "argv": [str(x) for x in cmd],
                                         "env_keys": sorted(c["env"])})
    rc, dt, to = run_child(cmd, c["env"], max(0.1, deadline - time.time()), os.path.join(ad, "children.log"))
    p = os.path.join(ad, "arrays.json")
    if to or rc != 0 or not os.path.exists(p):
        return None, dt, ("killed at the backstop" if to else "rc %s%s" % (rc, "" if os.path.exists(p) else ", no arrays.json"))
    with open(p, encoding="utf-8") as f:
        lst = json.load(f)
    if lst.get("hash") != c["scan_in_hash"]:
        return None, dt, "arrays.json is of board %s, the planner's board is %s" % (lst.get("hash"), c["scan_in_hash"])
    if not c.get("cache_pkl") and os.path.exists(os.path.join(ad, "cache_board.pkl")):
        c["cache_pkl"] = os.path.join(ad, "cache_board.pkl")
    return lst, dt, None


# ------------------------------------------------------------------------------------------------ routes helpers

def _tkey(t):
    a, b = tuple(t["a"]), tuple(t["b"])
    if b < a:
        a, b = b, a
    return ("T", t["net"], t["layer"], t["pid"], t["width"], t["flags"], a, b)


def _vkey(v):
    return ("V", v["net"], v["sid"], v["x"], v["y"], v["dia"], v["drill"], v["flags"])


def routes_minus(out, pre):
    """Items of `out` that are not in `pre` (multisets). Returns (tracks, vias, missing): missing counts pre items
    that `out` lacks (a realiser that changed the copper so far)."""
    cnt = Counter([_tkey(t) for t in pre["tracks"]] + [_vkey(v) for v in pre["vias"]])
    nt, nv = [], []
    for t in out["tracks"]:
        k = _tkey(t)
        if cnt[k] > 0:
            cnt[k] -= 1
        else:
            nt.append(t)
    for v in out["vias"]:
        k = _vkey(v)
        if cnt[k] > 0:
            cnt[k] -= 1
        else:
            nv.append(v)
    return nt, nv, sum(cnt.values())


def empty_routes():
    return {"stage": "", "tracks": [], "vias": [], "open": [], "stats": {}}


def merge_routes(parts, stage):
    """Copper of several routes dicts in order (ARC records shifted to their tracks). Opens and stats dropped."""
    r = {"stage": stage, "tracks": [], "vias": [], "arcs": [], "open": [], "stats": {}}
    for p in parts:
        off = len(r["tracks"])
        r["tracks"].extend(p["tracks"])
        r["vias"].extend(p["vias"])
        for a in p.get("arcs", []):
            r["arcs"].append(dict(a, t0=a["t0"] + off))
    if not r["arcs"]:
        del r["arcs"]
    return r


def merge_routes_files(paths, out_path, source_hash, stage="pre"):
    """For the pipeline: join pre files (e.g. planes.routes and this stage's kept escapes) into one --pre file."""
    parts = [pcbr_io.read_routes(p) for p in paths if p and os.path.exists(p)]
    pcbr_io.write_routes(out_path, merge_routes(parts, stage), source_hash)
    return out_path


def handover_lines(path):
    """The hand-over records of a `pcbr escape` output: ARRAY, SLOT, SERVED, NOESC (escape.rs:1766-1798)."""
    ho = {"array": [], "slots": [], "served": [], "noesc": []}
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if not t:
                continue
            if t[0] == "SLOT" and len(t) >= 9:
                ho["slots"].append({"ball": int(t[1]), "net": int(t[2]), "layer": int(t[3]), "x": int(t[4]),
                                    "y": int(t[5]), "fid": int(t[6]), "side": t[7], "order": int(t[8])})
            elif t[0] == "SERVED":
                ho["served"].append(int(t[1]))
            elif t[0] == "NOESC":
                ho["noesc"].append([int(t[1]), t[2] if len(t) > 2 else "-"])
            elif t[0] == "ARRAY":
                ho["array"].append(ln.strip())
    return ho


def read_esc_report(path):
    """σ per planner array of a `pcbr escape --report` file: failed ESC lines; wall stops; RESULT."""
    rep = {"sigma": Counter(), "escapes": Counter(), "wall_stop": 0, "result": None, "arrays": set()}
    if not os.path.exists(path):
        return None
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if not t:
                continue
            if t[0] == "ESC" and len(t) >= 4:
                rep["escapes"][int(t[1])] += 1
                rep["arrays"].add(int(t[1]))
                if t[3] == "fail":
                    rep["sigma"][int(t[1])] += 1
            elif t[0] == "ARRAY" and len(t) >= 2:
                rep["arrays"].add(int(t[1]))
                for kv in t[2:]:
                    if kv == "wall_stop=1":
                        rep["wall_stop"] += 1
            elif t[0] == "RESULT":
                rep["result"] = ln.strip()
    return rep


def read_viol(path):
    """VIOL records of a `pcbr check --report` file as a multiset of (rel, a, b, layer)."""
    c = Counter()
    if path and os.path.exists(path):
        with open(path, encoding="ascii", errors="replace") as f:
            for ln in f:
                t = ln.split()
                if t and t[0] == "VIOL":
                    c[tuple(t[1:])] += 1
    return c


def new_violations(union, base):
    """Violations of (copper so far + new escapes) that the copper so far alone does not have."""
    d = union - base
    return sum(d.values()), d


# ------------------------------------------------------------------------------------------------ keep rule

def keep_rule(sigma, new_viol, ok=True, in_time=True, slots_ok=True):
    """B's keep rule (ruling R9): σ = 0 and a clean check; plus the stage's own conditions (every child ended,
    slots on role-S layers). `in_time` is False only when a child was killed at the backstop (ruling 1: a time cut,
    never an array's wall seconds against a share). Returns (kept, reasons)."""
    why = []
    if not ok:
        why.append("error")
    if not in_time:
        why.append("time-cut")
    if sigma is None:
        why.append("no-array")
    elif sigma != 0:
        why.append("sigma")
    if new_viol is None or new_viol != 0:
        why.append("check")
    if not slots_ok:
        why.append("slot-layer")
    return (not why), why


def keep_rule_stored_rows(rows):
    """The keep rule on a stored planner rows.json (plan_escape.py run without --pre): σ = `sigma`, the check =
    `violations` (the escape violations the planner attributes to the array, bare-board ones taken out)."""
    return {r["ref"]: keep_rule(r["sigma"], r["violations"]) for r in rows}


# ------------------------------------------------------------------------------------------------ slots as pins

def slot_set(scan, kept):
    """The added records of the S3 copy for the kept arrays (`kept`: [{"ref", "slots", "served"}] in stage order).
    Returns a JSON-able dict: base counts, the balls (to re-check on another board file), FP / PAD / CU lines,
    slot_of {ball: slot pid}, served [(net, ball)]."""
    nf, npd = len(scan["fps"]), len(scan["pads"])
    if sorted(scan["fps"]) != list(range(nf)) or sorted(scan["pads"]) != list(range(npd)):
        raise ValueError("footprint / pad ids are not dense")
    ss = {"base_hash": scan["hash"], "fps": nf, "pads": npd, "fp_lines": [], "pad_lines": [], "slot_of": {},
          "balls": {}, "served": [], "served_kept_as_pins": [], "slots_by_array": {}}
    fid = nf
    pid = npd
    for arr in kept:
        if arr["slots"]:
            f0 = scan["pads"][arr["slots"][0]["ball"]]["fid"]
            fp = scan["fps"][f0]
            ss["fp_lines"].append("FP %d %s %d %d 0 %s %d" % (fid, pcbr_io.enc(SLOT_FP_REF + arr["ref"]), fp["x"], fp["y"],
                                                          fp["side"], SLOT_FP_VIP))
            for s in sorted(arr["slots"], key=lambda s: s["ball"]):
                ball = s["ball"]
                bp = scan["pads"].get(ball)
                if bp is None or bp["net"] != s["net"]:
                    raise ValueError("SLOT %d: ball not on the board or of another net" % ball)
                if str(ball) in ss["slot_of"]:
                    raise ValueError("ball %d has two slots" % ball)
                if scan["layers"].get(s["layer"]) != "S":
                    raise ValueError("SLOT %d on layer %d, role %s" % (ball, s["layer"], scan["layers"].get(s["layer"])))
                ss["pad_lines"].append("PAD %d %d %s %d %d %d smd %d" % (pid, fid, bp["num"], s["net"], s["x"], s["y"],
                                                                        s["layer"]))
                ss["pad_lines"].append("CU P %d %d %d %d %d C %d %d %d" % (pid, s["layer"], s["net"], SLOT_PAD_CLR,
                                                                          SLOT_PAD_CLR, s["x"], s["y"], SLOT_PAD_R))
                ss["slot_of"][str(ball)] = pid
                ss["balls"][str(ball)] = [bp["net"], bp["x"], bp["y"]]
                pid += 1
            fid += 1
        ss["slots_by_array"][arr["ref"]] = len(arr["slots"])
        for ball in arr["served"]:
            bp = scan["pads"].get(ball)
            if bp is None:
                raise ValueError("SERVED %d: no such pad" % ball)
            if scan["nets"].get(bp["net"]) == "Z":
                ss["served"].append([bp["net"], ball])
                ss["balls"][str(ball)] = [bp["net"], bp["x"], bp["y"]]
            else:
                ss["served_kept_as_pins"].append([bp["net"], ball])
    return ss


def make_s3_board(real_board, ss, out_path):
    """Write the S3 copy of `real_board` (board.pcbr, or board_v.pcbr for the vcap rerun) with the slot set `ss`.
    Checks the real board's counts and balls against the set, and that strip_copy() gives the real board back byte
    for byte. Returns (copy hash, real board hash)."""
    with open(real_board, "rb") as f:
        data = f.read()
    sc = scan_board(data=data)
    if sc["has_tag"]:
        raise SourceError("%s is itself an S3 copy" % real_board)
    if len(sc["fps"]) != ss["fps"] or len(sc["pads"]) != ss["pads"]:
        raise SourceError("%s: %d footprints / %d pads, the slot set was made for %d / %d"
                          % (real_board, len(sc["fps"]), len(sc["pads"]), ss["fps"], ss["pads"]))
    for b, (net, x, y) in ss["balls"].items():
        p = sc["pads"][int(b)]
        if (p["net"], p["x"], p["y"]) != (net, x, y):
            raise SourceError("ball %s differs on %s" % (b, real_board))
    eol = sc["eol"]
    lines = data.splitlines(True)
    if sc["header"] < 0 or not lines[-1].endswith(b"\n"):
        raise SourceError("%s: no header or no final newline" % real_board)
    tag = COPY_TAG + ("base=%s fps=%d pads=%d slots=%d" % (sc["hash"], ss["fps"], ss["pads"],
                                                          len(ss["slot_of"]))).encode("ascii") + eol
    # the tag right after the header; new FPs after the last FP (fids dense); new PADs with their CU after the last
    # pad record and after the new FPs (references only backwards, board.rs:1128-1149)
    at_fp = max(sc["last_fp"], sc["header"]) + 1
    at_pad = max(sc["last_pad"], sc["last_fp"], sc["header"]) + 1
    ins = {}
    ins.setdefault(sc["header"] + 1, []).append(tag)
    ins.setdefault(at_fp, []).extend(l.encode("ascii") + eol for l in ss["fp_lines"])
    ins.setdefault(at_pad, []).extend(l.encode("ascii") + eol for l in ss["pad_lines"])
    out = []
    for i, ln in enumerate(lines):
        out.extend(ins.get(i, []))
        out.append(ln)
    out.extend(ins.get(len(lines), []))
    copy = b"".join(out)
    if strip_copy(copy) != data:
        raise SourceError("strip_copy does not give the real board back")
    tmp = out_path + ".tmp"
    with open(tmp, "wb") as f:
        f.write(copy)
    os.replace(tmp, out_path)
    return pcbr_io.fnv1a64_bytes(copy), sc["hash"]


def _copy_tag(copy):
    for ln in copy.splitlines(True):
        if ln.startswith(COPY_TAG):
            kv = dict(x.split("=", 1) for x in ln[len(COPY_TAG):].decode("ascii").split())
            return {"base": kv["base"], "fps": int(kv["fps"]), "pads": int(kv["pads"]), "slots": int(kv["slots"])}
    return None


def strip_copy(copy):
    """The real board's bytes from an S3 copy: drop the tag line, FP lines with fid >= fps, PAD / CU P lines with
    pid >= pads (the counts the tag names)."""
    tag = _copy_tag(copy)
    if tag is None:
        raise SourceError("not an S3 copy (no %s line)" % COPY_TAG.decode())
    out = []
    for ln in copy.splitlines(True):
        if ln.startswith(COPY_TAG):
            continue
        t = ln.split()
        if len(t) >= 2:
            if t[0] == b"FP" and int(t[1]) >= tag["fps"]:
                continue
            if t[0] == b"PAD" and int(t[1]) >= tag["pads"]:
                continue
            if t[0] == b"CU" and len(t) >= 3 and t[1] == b"P" and int(t[2]) >= tag["pads"]:
                continue
        out.append(ln)
    return b"".join(out)


def restore_source(routes_path, s3_board, real_board):
    """Rewrite the SOURCE of a routes file S3 wrote on `s3_board` to `real_board`'s hash (the one source hash rule).
    Idempotent. Raises SourceError unless: the copy strips to the real board, the real board is the base the copy
    names, and the file's SOURCE is the copy's hash (or already the real board's)."""
    with open(s3_board, "rb") as f:
        copy = f.read()
    with open(real_board, "rb") as f:
        real = f.read()
    tag = _copy_tag(copy)
    if tag is None:
        raise SourceError("%s is not an S3 copy" % s3_board)
    h_real, h_copy = pcbr_io.fnv1a64_bytes(real), pcbr_io.fnv1a64_bytes(copy)
    if tag["base"] != h_real:
        raise SourceError("copy names base %s, %s is %s" % (tag["base"], real_board, h_real))
    if strip_copy(copy) != real:
        raise SourceError("%s does not strip to %s" % (s3_board, real_board))
    with open(routes_path, "rb") as f:
        data = f.read()
    lines = data.splitlines(True)
    for i, ln in enumerate(lines):
        t = ln.split()
        if t and t[0] == b"SOURCE":
            src = t[1].decode("ascii").lower() if len(t) > 1 else ""
            if src == h_real:
                return {"from": src, "to": h_real, "changed": False}
            if src != h_copy:
                raise SourceError("%s: SOURCE %s is neither the copy's %s nor the board's %s" % (routes_path, src, h_copy,
                                                                                             h_real))
            eol = ln[len(ln.rstrip(b"\r\n")):]
            lines[i] = b"SOURCE " + h_real.encode("ascii") + eol
            tmp = routes_path + ".tmp"
            with open(tmp, "wb") as f:
                f.write(b"".join(lines))
            os.replace(tmp, routes_path)
            return {"from": src, "to": h_real, "changed": True}
    raise SourceError("%s has no SOURCE line" % routes_path)


def open_nets_with_escapes(routes_path, slots_path):
    """For the row (§2d, ruling R9): the OPEN nets of an S3 / S5 routes file that carry kept escape copper (a ball
    with a slot, or a served plane ball). S5's open passes skip exactly these nets (opt\\mod.rs:241-244), so S3 is
    their last chance. Returns the sorted net ids."""
    with open(slots_path, encoding="utf-8") as f:
        ss = json.load(f)
    esc_nets = set(v[0] for v in ss["balls"].values())
    opened = set()
    with open(routes_path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if len(t) >= 2 and t[0] == "OPEN":
                opened.add(int(t[1]))
    return sorted(opened & esc_nets)


# ------------------------------------------------------------------------------------------------ ONLY list

def read_only(path):
    """An ONLY file (detail.rs:4875) as {net: [pid, ...]} in file order."""
    m = {}
    with open(path, encoding="ascii") as f:
        for ln in f:
            t = ln.split()
            if not t or t[0].startswith("#"):
                continue
            if t[0] != "ONLY":
                raise ValueError("%s: %r" % (path, ln))
            e = m.setdefault(int(t[1]), [])
            for s in t[2:]:
                if int(s) not in e:
                    e.append(int(s))
    return m


def only_full(scan):
    """Every net with >= 2 pads, all its pads (the identity list of §2e)."""
    m = {}
    for pid in sorted(scan["pads"]):
        n = scan["pads"][pid]["net"]
        if n:
            m.setdefault(n, []).append(pid)
    return {n: v for n, v in m.items() if len(v) >= 2}


def only_edits(ss, planetgt=False):
    """The ONLY-list edits of a slot set: replace [net, ball, slot]; drop [net, ball] (plane-served balls).
    planetgt (rung H, PCBR_S3_PLANETGT=1, P9): no drop; a served ball stays S3's pin, whose fixed stub and via S3 finds
    on the plane (or joins to it)."""
    rep = []
    for b, slot in sorted(ss["slot_of"].items(), key=lambda kv: int(kv[0])):
        rep.append([ss["balls"][b][0], int(b), slot])
    return {"replace": rep, "drop": [] if planetgt else [list(x) for x in ss["served"]]}


def apply_only_edits(only, edits):
    """Apply the edits to an ONLY dict (a copy). A replaced ball becomes its slot in the same place; a dropped ball
    leaves its line; a line left with fewer than 2 pads goes (S3 skips such a net anyway, detail.rs:1886).
    Returns (new dict, stats)."""
    m = {n: list(v) for n, v in only.items()}
    st = {"replaced": 0, "dropped": 0, "unlisted": 0, "lines_removed": 0}
    for net, ball, slot in edits["replace"]:
        line = m.get(net)
        if line is None or ball not in line:
            st["unlisted"] += 1
            continue
        line[line.index(ball)] = slot
        st["replaced"] += 1
    for net, ball in edits["drop"]:
        line = m.get(net)
        if line is None or ball not in line:
            st["unlisted"] += 1
            continue
        line.remove(ball)
        st["dropped"] += 1
    for n in [n for n, v in m.items() if len(v) < 2]:
        del m[n]
        st["lines_removed"] += 1
    return m, st


def write_only(path, only, note=""):
    with open(path, "w", encoding="ascii", newline="\n") as f:
        f.write("# ONLY list for S3%s\n" % ((" (" + note + ")") if note else ""))
        for n in sorted(only):
            if len(only[n]) >= 2:
                f.write("ONLY %d %s\n" % (n, " ".join(str(p) for p in only[n])))
    return path


def anchor_invariant(board_file, step2, edits, planes_json):
    """S1p's anchor invariant, re-established on the list S3 reads (LADDER diff check 丙-D6 / 丙-E1, director 11-18
    18:3x / 19:1x). Every zone net of the step-2 list `step2` ({net: [pid, ...]}, S1p's list as read, before this
    stage's `edits` {"replace": [[net, ball, slot]], "drop": [[net, ball]]}) is checked on its line after the edits:
    - two or more pins left (the line S3 reads): listed whole, or at least one listed pad that the plane planner
      verified joined, on a signal-role layer (pcbr drops a pad with no S layer as a pin, detail.rs:1878). A SERVED drop
      can remove the only such pad of its net (丙-D6);
    - fewer than two left: apply_only_edits deletes the line, so S3 routes nothing to the pad left on it; that pad must
      itself be verified joined (丙-E1: a line of one ball and its anchor, the ball dropped as served, deleted), on any
      layer: it gets no S3 route, only the plane's join matters (丙-F2).
    This module's own code (nothing of s1_chain is imported or called): it reads the plane planner's planes.json and
    the real board. Verified joined = not NPTH, not a planner ball, not in the residual list, a pad_status that names a
    root plane (not missing / ball / no_root_net), not inside a non-module planner array box. A slot pad stands for its
    ball: the kept escape copper joins the two. Only zone nets with two or more non-NPTH pads count (S3 routes no net of
    one pin).
    -> {"checked": True, "zone_nets": nets looked at, "violations": [{"net", "name", "listed", "case"}]} with case
    "anchor" (a line S3 reads, no verified anchor) or "alone" (a deleted line's pad, not verified)"""
    b = pcbr_io.read_board(board_file)
    with open(planes_json, encoding="utf-8") as f:
        pj = json.load(f)
    pads, nets, fps = b["pads"], b["nets"], b["fps"]
    sig = {L for L, la in enumerate(b["layers"]) if la["role"] == "S"}
    resid = {k for r in ((pj.get("residual") or {}).get("list") or []) for k in (r.get("pads") or [])}
    balls = {s.replace("\t", ".", 1) for s in (pj.get("balls") or [])}
    boxes = [a["bbox"] for a in (pj.get("arrays") or []) if not a.get("module")]
    status = pj.get("pad_status") or {}

    def verified(i, s_layer=True):
        p = pads[i]
        k = "%s.%s" % (fps[p["fp"]]["ref"], p["num"])
        return (p["attr"] != "npth" and k not in balls and k not in resid
                and status.get(k) not in (None, "ball", "no_root_net")
                and not any(x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1 for x0, y0, x1, y1 in boxes)
                and (not s_layer or bool(sig.intersection(p["layers"]))))
    by = {}
    for i, p in enumerate(pads):
        if p["net"] > 0 and nets[p["net"]]["kind"] == "Z" and p["attr"] != "npth":
            by.setdefault(p["net"], []).append(i)
    # each step-2 line after the edits, as apply_only_edits makes it but before it deletes a line of fewer than 2 pins
    after = {n: list(v) for n, v in step2.items()}
    for net, ball, slot in edits.get("replace") or []:
        line = after.get(net)
        if line is not None and ball in line:
            line[line.index(ball)] = slot
    for net, ball in edits.get("drop") or []:
        line = after.get(net)
        if line is not None and ball in line:
            line.remove(ball)
    slot_ball = {slot: ball for _, ball, slot in edits.get("replace") or []}
    ok_pad = lambda i, s_layer=True: 0 <= i < len(pads) and verified(i, s_layer)  # noqa: E731
    out = {"checked": True, "zone_nets": 0, "violations": []}
    for n in sorted(step2):
        if len(by.get(n, ())) < 2:
            continue
        out["zone_nets"] += 1
        line = after[n]
        real = {slot_ball.get(i, i) for i in line}
        if len(line) >= 2:
            if all(i in real for i in by[n]):
                continue   # listed whole: S3 routes the net as one
            if not any(ok_pad(i) for i in real):
                out["violations"].append({"net": n, "name": nets[n]["name"], "listed": len(line), "case": "anchor"})
        elif not all(ok_pad(i, False) for i in real):
            # 丙-F2: a lone pad gets no S3 route, so only the plane's join matters here: no signal-layer clause
            out["violations"].append({"net": n, "name": nets[n]["name"], "listed": len(line), "case": "alone"})
    return out


def invariant_restore(board_file, step2, edits, planes_json):
    """丙-F1 (LADDER diff check of f0c5ef4, director 11-18 19:4x): the invariant per net instead of per board. Each
    zone net of the step-2 list that violates anchor_invariant (case anchor or alone) gets back its step-2 line exactly:
    every edit of this stage on that net (its slot replacements and served drops) is reverted; every other net's edits
    and the whole hand-over (slots, the S3 copy, pre_s3 with the restored balls' own escape copper) stay. Then the
    invariant runs again on the final list and must hold.
    -> (record, applied edits, reverted edits). record: anchor_invariant's first result (checked, zone_nets,
    violations) + restored [{net, name, case, balls}] + final_violations + action "holds" | "restored" | "fallback" +
    fallback_case (None, "not established: ...", "violated after the restore", "recheck error: ...").
    On "fallback" the caller hands nothing over (run_stage), and applied / reverted are None."""
    none = {"replace": [], "drop": []}
    try:
        rec = anchor_invariant(board_file, step2, edits, planes_json)
    except (OSError, ValueError, KeyError) as e:   # no readable planes.json: the invariant is not established
        return ({"checked": False, "error": repr(e), "violations": [], "restored": [], "final_violations": None,
                 "action": "fallback", "fallback_case": "not established: %r" % (e,)}, None, None)
    bad = {v["net"] for v in rec["violations"]}
    if not bad:
        rec.update(restored=[], final_violations=[], action="holds", fallback_case=None)
        return rec, edits, none
    applied = {"replace": [e for e in edits.get("replace") or [] if e[0] not in bad],
               "drop": [e for e in edits.get("drop") or [] if e[0] not in bad]}
    reverted = {"replace": [e for e in edits.get("replace") or [] if e[0] in bad],
                "drop": [e for e in edits.get("drop") or [] if e[0] in bad]}
    # balls: the net's balls whose edit is reverted and that the step-2 line lists (an edit of an unlisted ball changes
    # nothing either way)
    rec["restored"] = [{"net": v["net"], "name": v["name"], "case": v["case"],
                        "balls": sorted({e[1] for e in reverted["replace"] + reverted["drop"]
                                         if e[0] == v["net"] and e[1] in step2.get(v["net"], ())})}
                       for v in rec["violations"]]
    try:
        again = anchor_invariant(board_file, step2, applied, planes_json)
    except (OSError, ValueError, KeyError) as e:
        rec.update(final_violations=None, action="fallback", fallback_case="recheck error: %r" % (e,))
        return rec, None, None
    rec["final_violations"] = again["violations"]
    if again["violations"]:
        rec.update(action="fallback", fallback_case="violated after the restore")
        return rec, None, None
    rec.update(action="restored", fallback_case=None)
    return rec, applied, reverted


def slots_as_pins(real_board, kept, out_dir, only=None, scan=None, planetgt=False):
    """A's hand-over for the kept arrays: the slot set (slots.json), the S3 copy (board_s3.pcbr, only when there is
    at least one slot) and the ONLY list with the edits applied (s3.only.txt; `only` = the step-2 list as a dict, or
    None for the full list). planetgt (PCBR_S3_PLANETGT=1): only_edits drops no served ball (stats served_dropped 0,
    served_listed = the served balls left on the list). Returns a dict of paths, the edits and the stats."""
    scan = scan or scan_board(real_board)
    ss = slot_set(scan, kept)
    os.makedirs(out_dir, exist_ok=True)
    p_ss = os.path.join(out_dir, "slots.json")
    with open(p_ss, "w", encoding="utf-8") as f:
        json.dump(ss, f, indent=1)
    s3 = None
    h_copy = None
    if ss["slot_of"]:
        s3 = os.path.join(out_dir, "board_s3.pcbr")
        h_copy, _ = make_s3_board(real_board, ss, s3)
    base = only if only is not None else only_full(scan)
    edits = only_edits(ss, planetgt=True) if planetgt else only_edits(ss)
    new, st = apply_only_edits(base, edits)
    pins_before = sum(len(v) for v in base.values())
    pins_after = sum(len(v) for v in new.values())
    st.update({"pins_before": pins_before, "pins_after": pins_after, "slots": len(ss["slot_of"]),
               "served_dropped": 0 if planetgt else len(ss["served"]), "served_kept_as_pins": len(ss["served_kept_as_pins"])})
    if planetgt:
        st["served_listed"] = len(ss["served"])
    p_only = None
    if edits["replace"] or edits["drop"]:
        p_only = write_only(os.path.join(out_dir, "s3.only.txt"), new, "ESCFIRST: %d slots, %d plane balls dropped"
                            % (st["replaced"], st["dropped"]))
    return {"slots": p_ss, "s3_board": s3, "s3_hash": h_copy, "base_hash": scan["hash"], "only_file": p_only,
            "edits": edits, "only": new, "stats": st}


# ------------------------------------------------------------------------------------------------ the stage

def _write_pre(path, copper, source):
    pcbr_io.write_routes(path, copper, source)
    return path


# ------------------------------------------------------------------------------------------------ OWNPWR
# PCBR_S1E_OWNPWR=1 (12-07): S1p plans the power-ball fanout inside a BGA array before S1e, blind to the signal
# escapes, and its vias and tracks take the via sites and channels the escapes need. Lane replay of the planner on
# EFRMD's 18 failing arrays (each array's own pre.routes; s1ex_1207): sigma 608 with the pre copper, 357 with the
# zone-net items inside the array's pad box (+OWN_MARGIN) taken out of it (H31 U1 33 -> 0, H02 U1 33 -> 3, H06 U1
# 28 -> 3, H11 U13 110 -> 56), but worse on 3 (H14 U20 23 -> 46). So per array: A = as before; when A is not kept
# (and not cut) and the box holds S1p zone-net copper, B = the same array on the copper so far minus that copper
# (own_strip). The stripped items go back by connected group (own_groups) unless the group meets B's copper in a
# `pcbr check` of (copper after B + the groups) (own_restore: new violations name the group's items, T<i> / V<i>);
# a group left out loses the zone balls it touches unless B's handed-over copper reaches them (own_lost; a group
# touching no ball counts 1). B is taken when its handed-over slots minus those losses beat A's slots. Then the
# stripped-and-not-restored items leave the plane copper for good: the stage's pre_own.routes (pre minus them) is
# what pre_s3.routes is made of (run_stage), and the copper so far is rebuilt as (pre_own + the kept items). Arrays
# kept by A, cut, or with no stripped copper run as before. The stage backstop is raised by OWN_EXTRA_S. Off: none of
# this is reached; records and signatures as before.
OWN_ENV = "PCBR_S1E_OWNPWR"
# PCBR_S1E_OWN_MARGIN_UM (12-07; default 500): the box margin in um. A wider box takes the decoupling caps around the
# array's edge into B as well (lane: with S1p giving them no fanout, H31 S1e failures 17 -> 1, H06 17 -> 3); B is still
# taken only when it beats A, each stripped cap group counting 1 against it.
_OWN_MARGIN_UM = int((os.environ.get("PCBR_S1E_OWN_MARGIN_UM") or "500").strip())
OWN_SIG = "|own" + ("" if _OWN_MARGIN_UM == 500 else "m%d" % _OWN_MARGIN_UM)
OWN_MARGIN = _OWN_MARGIN_UM * 1000     # nm around the array's pads
# PCBR_S1E_OWN_LOSTW (12-07; default 1): the cost of a dropped group that touches no zone ball (a decoupling cap's
# fanout; its pads go on S3's ONLY list and S3 PLANETGT joins them). At 1, B won 1 of 48 tried arrays (VMPOWNR) though
# it handed over more slots on 30 (H02 U1 +31, H11 U13 +28, H06 U1 +25): 9..168 cap groups each outweighed them. In the
# ARRCAP s3 arm S3 left 20 more zone nets open over thousands of caps it joined. sig: |own...w<value>.
OWN_LOSTW = float((os.environ.get("PCBR_S1E_OWN_LOSTW") or "1").strip())
if OWN_LOSTW != 1.0:
    OWN_SIG += "w%g" % OWN_LOSTW
# PCBR_S1E_OWN_REFAN=<rounds> (12-08; default 0 = off): own_restore puts a stripped group back whole or not at all;
# MNK2 (ownab.sh): of 2261 stripped groups 1197 were not restored, almost all decoupling-cap fanouts (pad -> track ->
# via, or two caps sharing one via) whose via or track met B's escape copper. With rounds > 0 a dropped group of one
# via and tracks touching 1..OWN_REFAN_MAXPADS pads of its net is placed again (own_refan): first with no via of its
# own, each pad joining a standing same-net via within OWN_REFAN_JOIN (v2 lane: moved vias placed 17 of 365 groups,
# the area under a BGA is full of B's vias and tracks; caps under a BGA share its plane vias); then the via moved (one pad:
# around the pad first, the original vector turned 45..180 degrees or lengthened by OWN_REFAN_STEP; then around its
# own spot, OWN_REFAN_RING) with an octilinear path from each pad centre (octi_path), one candidate per group per
# round, the round's candidates checked as own_restore checks a restore; the groups placed count as restored.
# sig: |own...rf<rounds>.
OWN_REFAN = int((os.environ.get("PCBR_S1E_OWN_REFAN") or "0").strip() or "0")
if OWN_REFAN > 0:
    OWN_SIG += "rf%d" % OWN_REFAN
OWN_REFAN_STEP = 250_000   # nm a candidate via may move farther out than the original
OWN_REFAN_RING = (200_000, 350_000, 500_000)   # nm: then around the via's own spot, 8 directions each
OWN_REFAN_MAXPADS = 3
OWN_REFAN_JOIN = 1_200_000   # nm: a pad may join a standing same-net via this close (no via of its own)
OWN_REFAN_JOINS = 3          # the nearest standing vias tried first, one per round
OWN_REFAN_ORDER = [(0, 1), (45, 0), (-45, 0), (45, 1), (-45, 1), (90, 0), (-90, 0), (90, 1), (-90, 1), (135, 0),
                   (-135, 0), (180, 0), (135, 1), (-135, 1), (180, 1)]   # (turn in degrees, steps out), tried in order


def own_cost(lost, lost_balls):
    """B's cost: each lost zone ball 1, each other lost group (a ball-less cap fanout) OWN_LOSTW."""
    nb = len(lost_balls or ())
    return nb + OWN_LOSTW * max(0, lost - nb)
OWN_TOUCH = 50_000       # nm: an item end / via centre this close to a zone ball's centre touches it
OWN_EXTRA_S = 240.0      # s added to the stage backstop (ruling 1: raised inside the hour budget, from S3R's room)


def own_config(env):
    return (env.get(OWN_ENV) or "").strip() == "1"


def own_box(scan, fids, margin=OWN_MARGIN):
    """The pad box of the array's footprints (+margin), or None."""
    fs = set(fids)
    ps = [p for p in scan["pads"].values() if p["fid"] in fs]
    if not ps:
        return None
    return (min(p["x"] for p in ps) - margin, min(p["y"] for p in ps) - margin,
            max(p["x"] for p in ps) + margin, max(p["y"] for p in ps) + margin)


def own_strip(routes, scan, box):
    """(kept, stripped): routes split into the zone-net items inside `box` (a via centre inside, a track with an end
    inside) and the rest, each in its order. None when routes has ARC records (not supported: nothing stripped)."""
    if routes.get("arcs") or box is None:
        return None
    x0, y0, x1, y1 = box
    inb = lambda p: x0 <= p[0] <= x1 and y0 <= p[1] <= y1   # noqa: E731
    zone = lambda n: scan["nets"].get(n) == "Z"               # noqa: E731
    sv = [v for v in routes["vias"] if zone(v["net"]) and inb((v["x"], v["y"]))]
    st = [t for t in routes["tracks"] if zone(t["net"]) and (inb(t["a"]) or inb(t["b"]))]
    sv_i, st_i = {id(v) for v in sv}, {id(t) for t in st}
    kept = dict(empty_routes(), stage=routes.get("stage", ""),
                tracks=[t for t in routes["tracks"] if id(t) not in st_i],
                vias=[v for v in routes["vias"] if id(v) not in sv_i])
    return kept, dict(empty_routes(), stage=routes.get("stage", ""), tracks=st, vias=sv)


def own_groups(stripped):
    """Connected groups of the stripped items (same net, a shared track end or via centre): [{"net", "tracks": [i],
    "vias": [i], "pts": set of points}] in first-item order."""
    par = {}

    def find(x):
        while par.setdefault(x, x) != x:
            par[x] = par[par[x]]
            x = par[x]
        return x

    def join(a, b):
        ra, rb = find(a), find(b)
        if ra != rb:
            par[rb] = ra
    items = [("T", i, t["net"], [tuple(t["a"]), tuple(t["b"])]) for i, t in enumerate(stripped["tracks"])] + \
            [("V", i, v["net"], [(v["x"], v["y"])]) for i, v in enumerate(stripped["vias"])]
    for kind, i, net, pts in items:
        for p in pts:
            join((kind, i), ("P", net, p))
    groups, order = {}, []
    for kind, i, net, pts in items:
        r = find((kind, i))
        if r not in groups:
            groups[r] = {"net": net, "tracks": [], "vias": [], "pts": set()}
            order.append(r)
        groups[r]["tracks" if kind == "T" else "vias"].append(i)
        groups[r]["pts"].update(pts)
    return [groups[r] for r in order]


def own_balls(scan, fids):
    """The array's zone-net balls: {pid: (net, x, y)}."""
    fs = set(fids)
    return {pid: (p["net"], p["x"], p["y"]) for pid, p in scan["pads"].items()
            if p["fid"] in fs and scan["nets"].get(p["net"]) == "Z"}


def _touch(balls, net, pts, r=OWN_TOUCH):
    r2 = r * r
    return {pid for pid, (n, x, y) in balls.items() if n == net
            and any((px - x) ** 2 + (py - y) ** 2 <= r2 for px, py in pts)}


def own_lost(groups, dropped, balls, handed, served=()):
    """Zone balls the dropped groups touched that B does not serve (its handed-over SERVED balls, `served`) and its
    handed-over copper does not touch, plus 1 for each dropped group touching no ball. -> (count, sorted pids).
    (ownrep_1207 v1, H02 U1: by touch alone 142 of the balls B served counted lost: B's plane copper need not come
    within OWN_TOUCH of the ball centre.)"""
    served = set(served)
    hpts = {}
    for t in handed["tracks"]:
        hpts.setdefault(t["net"], []).extend([tuple(t["a"]), tuple(t["b"])])
    for v in handed["vias"]:
        hpts.setdefault(v["net"], []).append((v["x"], v["y"]))
    lost, n_free = set(), 0
    for gi in dropped:
        g = groups[gi]
        tb = _touch(balls, g["net"], g["pts"])
        if not tb:
            n_free += 1
            continue
        lost |= tb - served - _touch(balls, g["net"], hpts.get(g["net"], ()))
    return len(lost) + n_free, sorted(lost)


def own_touched_pads(scan, groups, idx, r=OWN_TOUCH):
    """Every pad (any footprint) of a group's net within r of one of its points, over the groups `idx`."""
    by = {}
    for pid, p in scan["pads"].items():
        if p["net"]:
            by.setdefault(p["net"], []).append((pid, p["x"], p["y"]))
    r2 = r * r
    out = set()
    for gi in idx:
        g = groups[gi]
        for pid, x, y in by.get(g["net"], ()):
            if any((px - x) ** 2 + (py - y) ** 2 <= r2 for px, py in g["pts"]):
                out.add(pid)
    return out


def own_unserved(scan, pads, copper, r=OWN_TOUCH):
    """The pads of `pads` no item of `copper` (a track end or a via centre of the pad's net) comes within r of."""
    pts = {}
    for t in copper["tracks"]:
        pts.setdefault(t["net"], []).extend([tuple(t["a"]), tuple(t["b"])])
    for v in copper["vias"]:
        pts.setdefault(v["net"], []).append((v["x"], v["y"]))
    r2 = r * r
    out = []
    for pid in sorted(pads):
        p = scan["pads"][pid]
        if not any((px - p["x"]) ** 2 + (py - p["y"]) ** 2 <= r2 for px, py in pts.get(p["net"], ())):
            out.append(pid)
    return out


def own_anchor(board_file, planes_json, nets):
    """{net: pad} for each net of `nets` with a pad the plane planner verified joined, by anchor_invariant's rule
    (not NPTH, not a planner ball, not residual, a pad_status naming a root plane, outside the non-module planner
    array boxes, on a signal-role layer); the first such pad in board order."""
    b = pcbr_io.read_board(board_file)
    with open(planes_json, encoding="utf-8") as f:
        pj = json.load(f)
    pads, fps = b["pads"], b["fps"]
    sig = {L for L, la in enumerate(b["layers"]) if la["role"] == "S"}
    resid = {k for r in ((pj.get("residual") or {}).get("list") or []) for k in (r.get("pads") or [])}
    balls = {s.replace("\t", ".", 1) for s in (pj.get("balls") or [])}
    boxes = [a["bbox"] for a in (pj.get("arrays") or []) if not a.get("module")]
    status = pj.get("pad_status") or {}
    want = set(nets)
    out = {}
    for i, p in enumerate(pads):
        if p["net"] not in want or p["net"] in out:
            continue
        k = "%s.%s" % (fps[p["fp"]]["ref"], p["num"])
        if (p["attr"] != "npth" and k not in balls and k not in resid
                and status.get(k) not in (None, "ball", "no_root_net")
                and not any(x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1 for x0, y0, x1, y1 in boxes)
                and bool(sig.intersection(p["layers"]))):
            out[p["net"]] = i
    return out


def own_add_lost(only_map, lost, scan, anchors):
    """S3's ONLY dict with the pads B's arrays left unserved added (S3 joins a zone net's pin groups to its plane,
    PLANETGT): appended to their net's line; a net with no line gets one of its anchor (own_anchor) and those pads; a
    net with neither is not listed (counted). -> (new dict, stats)."""
    m = {n: list(v) for n, v in only_map.items()}
    st = {"added": 0, "new_lines": 0, "no_anchor": 0, "listed_already": 0}
    by = {}
    for pid in lost:
        by.setdefault(scan["pads"][pid]["net"], []).append(pid)
    for net, ps in sorted(by.items()):
        line = m.get(net)
        if line is None:
            a = anchors.get(net)
            if a is None:
                st["no_anchor"] += len(ps)
                continue
            line = m[net] = [a]
            st["new_lines"] += 1
        for pid in ps:
            if pid in line:
                st["listed_already"] += 1
            else:
                line.append(pid)
                st["added"] += 1
        if len(line) < 2:   # an anchor that is itself the only lost pad
            del m[net]
    return m, st


def own_group_items(stripped, groups, keep):
    """The items of the groups `keep` (indices), as a routes dict, in the stripped order."""
    ti = sorted(i for gi in keep for i in groups[gi]["tracks"])
    vi = sorted(i for gi in keep for i in groups[gi]["vias"])
    return dict(empty_routes(), stage=stripped.get("stage", ""), tracks=[stripped["tracks"][i] for i in ti],
                vias=[stripped["vias"][i] for i in vi])


def own_viol_items(viol, n_tracks, n_vias):
    """Track / via indices past (n_tracks, n_vias) that a violation multiset names (labels T<i>, V<i>)."""
    ts, vs = set(), set()
    for key in viol:
        for lab in key[1:3]:
            if len(lab) > 1 and lab[0] in "TV" and lab[1:].isdigit():
                i = int(lab[1:])
                if lab[0] == "T" and i >= n_tracks:
                    ts.add(i - n_tracks)
                elif lab[0] == "V" and i >= n_vias:
                    vs.add(i - n_vias)
    return ts, vs


def own_restore(c, ad, after, stripped, groups, deadline, log_path, passes=2, tag="own"):
    """The stripped groups that go back: (copper after B + the groups still in) checked against (copper after B)
    alone; a group with an item in a new violation leaves; up to `passes` checks, then (still new violations, a check
    error or a timeout) every group leaves. -> (kept group indices, record). tag: the files' prefix."""
    rec = {"groups": len(groups), "checks": 0, "error": None}
    keep = list(range(len(groups)))
    if not keep:
        return keep, rec
    exe = c["exe"] or "pcbr"
    bp = os.path.join(ad, tag + "_base.routes")
    pcbr_io.write_routes(bp, after, c["h_base"])
    bchk = os.path.join(ad, tag + "_base_check.txt")
    rc, _, to = run_child([exe, "check", c["board"], bp, "--report", bchk], c["env"],
                          max(0.1, deadline - time.time()), log_path)
    if to or rc not in (0, 1) or not os.path.exists(bchk):
        rec["error"] = "base check rc %s%s" % (rc, " (timeout)" if to else "")
        return [], rec
    base = read_viol(bchk)
    for k in range(passes):
        items = own_group_items(stripped, groups, keep)
        un = merge_routes([after, items], "s1e-own")
        up = os.path.join(ad, "%s_restore%d.routes" % (tag, k))
        pcbr_io.write_routes(up, un, c["h_base"])
        uchk = os.path.join(ad, "%s_restore%d_check.txt" % (tag, k))
        rc, _, to = run_child([exe, "check", c["board"], up, "--report", uchk], c["env"],
                              max(0.1, deadline - time.time()), log_path)
        rec["checks"] += 1
        if to or rc not in (0, 1) or not os.path.exists(uchk):
            rec["error"] = "restore check rc %s%s" % (rc, " (timeout)" if to else "")
            return [], rec
        nv, d = new_violations(read_viol(uchk), base)
        if not nv:
            return keep, rec
        ts, vs = own_viol_items(d, len(after["tracks"]), len(after["vias"]))
        # the indices are into `items` (the kept groups' items in stripped order): back to groups
        ti = sorted(i for gi in keep for i in groups[gi]["tracks"])
        vi = sorted(i for gi in keep for i in groups[gi]["vias"])
        bad_t = {ti[i] for i in ts if i < len(ti)}
        bad_v = {vi[i] for i in vs if i < len(vi)}
        out = [gi for gi in keep if not (bad_t & set(groups[gi]["tracks"]) or bad_v & set(groups[gi]["vias"]))]
        if len(out) == len(keep):   # violations not on a group's item (cannot tell which): all leave
            rec["error"] = "%d new violations name no group item" % nv
            return [], rec
        keep = out
        if not keep:
            return keep, rec
    rec["error"] = "still new violations after %d checks" % passes
    return [], rec


def own_refan_cands(by_net, stripped, g, r=OWN_TOUCH, joins=None):
    """PCBR_S1E_OWN_REFAN: relocated geometry for one dropped group (see OWN_REFAN's note) -> [([tracks], via or
    None)]: one via and 1..OWN_REFAN_MAXPADS pads of its net touched, each pad with a track end on it (e.g. two caps
    sharing a via). First (joins: {net: [(x, y)]}, the same-net vias already standing) no via at all: each pad joins
    its k-th nearest standing via of the net within OWN_REFAN_JOIN, k = 0..OWN_REFAN_JOINS-1 (the human way: caps
    under a BGA share its plane vias). Then the via moves: with one pad, around the pad (OWN_REFAN_ORDER, snapped
    octilinear to the pad); then, any pad count, around its own spot (OWN_REFAN_RING radii x 8 directions). Every
    path from a pad centre is octilinear (octi_path, the layer, width and profile of the group's track at that pad).
    Never the original spot, never within 2 x OWN_TOUCH of a pad centre. [] for any other group (several vias, no
    track, no pad or too many, a pad with no track end on it, the via on a pad). by_net: {net: [(pid, x, y)]}."""
    if len(g["vias"]) != 1 or not g["tracks"]:
        return []
    r2 = r * r
    pads = [(x, y) for pid, x, y in by_net.get(g["net"], ())
            if any((px - x) ** 2 + (py - y) ** 2 <= r2 for px, py in g["pts"])]
    if not 1 <= len(pads) <= OWN_REFAN_MAXPADS:
        return []
    side = []
    for P in pads:
        t0 = next((stripped["tracks"][i] for i in g["tracks"]
                   if any((q[0] - P[0]) ** 2 + (q[1] - P[1]) ** 2 <= r2 for q in (stripped["tracks"][i]["a"],
                                                                                 stripped["tracks"][i]["b"]))), None)
        if t0 is None:
            return []
        side.append(((int(P[0]), int(P[1])), t0))
    v = stripped["vias"][g["vias"][0]]
    V = (v["x"], v["y"])
    near = lambda q: any((q[0] - P[0]) ** 2 + (q[1] - P[1]) ** 2 < 4 * r2 for P, _ in side)   # noqa: E731
    if near(V):
        return []
    out = []
    js = (joins or {}).get(g["net"]) or []
    if js:
        rk = []
        for P, _ in side:
            d = sorted(((q[0] - P[0]) ** 2 + (q[1] - P[1]) ** 2, q) for q in js)
            rk.append([q for d2, q in d if 4 * r2 <= d2 <= OWN_REFAN_JOIN ** 2][:OWN_REFAN_JOINS])
        for k in range(OWN_REFAN_JOINS):
            if all(len(x) > k for x in rk):
                out.append(([t for (P, t0), x in zip(side, rk) for t in octi_path(t0, P, x[k])], None))
    spots = []
    if len(side) == 1:
        P = side[0][0]
        dx, dy = V[0] - P[0], V[1] - P[1]
        r0, a0 = math.hypot(dx, dy), math.atan2(dy, dx)
        for turn, steps in OWN_REFAN_ORDER:
            a, rr = a0 + math.radians(turn), r0 + steps * OWN_REFAN_STEP
            spots.append(snap_octi(P, (int(round(P[0] + rr * math.cos(a))), int(round(P[1] + rr * math.sin(a))))))
    for rad in OWN_REFAN_RING:
        for k in range(8):
            a = k * math.pi / 4
            spots.append((int(round(V[0] + rad * math.cos(a))), int(round(V[1] + rad * math.sin(a)))))
    seen = {V}
    for q in spots:
        if q in seen or near(q):
            continue
        seen.add(q)
        out.append(([t for P, t0 in side for t in octi_path(t0, P, q)], dict(v, x=q[0], y=q[1])))
    return out


def snap_octi(a, b, tol=2000):
    """b moved (by less than tol nm per axis) so that a -> b is octilinear when it nearly is; else b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if abs(dx) < tol:
        return (a[0], b[1])
    if abs(dy) < tol:
        return (b[0], a[1])
    if abs(abs(dx) - abs(dy)) < tol:
        m = max(abs(dx), abs(dy))
        return (a[0] + (m if dx > 0 else -m), a[1] + (m if dy > 0 else -m))
    return b


def octi_path(t0, a, b):
    """Tracks like t0 (net, layer, profile, width, flags) from a to b the way `pcbr` takes them (octilinear: every
    segment at 0 / 45 / 90 degrees): one segment when a -> b already is, else the diagonal first and then the straight
    rest. [] when a == b."""
    dx, dy = b[0] - a[0], b[1] - a[1]
    if dx == 0 and dy == 0:
        return []
    if dx == 0 or dy == 0 or abs(dx) == abs(dy):
        return [dict(t0, a=tuple(a), b=tuple(b))]
    d = min(abs(dx), abs(dy))
    m = (a[0] + (d if dx > 0 else -d), a[1] + (d if dy > 0 else -d))
    return [dict(t0, a=tuple(a), b=m), dict(t0, a=m, b=tuple(b))]


def own_refan(c, ad, base, stripped, groups, dropped, deadline, log_path):
    """PCBR_S1E_OWN_REFAN: the dropped groups own_refan_cands can move, placed again on top of `base` (copper after B
    + the restored groups): round k takes each unplaced group's next candidate and checks them as own_restore does (a
    candidate a new violation names leaves). -> (placed group indices, their items as a routes dict, record)."""
    rec = {"tried": 0, "placed": 0, "joined": 0, "rounds": 0, "checks": 0, "errors": []}
    by_net = {}
    for pid, p in c["scan"]["pads"].items():
        if p["net"]:
            by_net.setdefault(p["net"], []).append((pid, p["x"], p["y"]))
    joins = {}
    for v in base["vias"]:   # the standing vias a pad may join (the plane copper, B's escapes and served balls)
        joins.setdefault(v["net"], []).append((v["x"], v["y"]))
    cands = {}
    for gi in dropped:
        cs = own_refan_cands(by_net, stripped, groups[gi], joins=joins)
        if cs:
            cands[gi] = cs
    rec["tried"] = len(cands)
    via_less = set()
    placed, nxt = [], {gi: 0 for gi in cands}
    items = dict(empty_routes(), stage="pre")
    cur = base
    for k in range(OWN_REFAN):
        act = [gi for gi in sorted(cands) if gi not in placed and nxt[gi] < len(cands[gi])]
        if not act or deadline - time.time() < MIN_START_S:
            break
        tr, vi, cg = [], [], []
        for gi in act:
            ts, v = cands[gi][nxt[gi]]
            nxt[gi] += 1
            cg.append({"net": groups[gi]["net"], "tracks": list(range(len(tr), len(tr) + len(ts))),
                       "vias": [len(vi)] if v is not None else [], "pts": set()})
            tr.extend(ts)
            if v is not None:
                vi.append(v)
            else:
                via_less.add((gi, nxt[gi] - 1))
        cand = dict(empty_routes(), stage="pre", tracks=tr, vias=vi)
        keep, rr = own_restore(c, ad, cur, cand, cg, deadline, log_path, passes=3, tag="own_refan%d" % k)
        rec["rounds"] += 1
        rec["checks"] += rr["checks"] + 1
        if rr.get("error"):
            rec["errors"].append("round %d: %s" % (k, rr["error"]))
        if not keep:
            continue
        ok = own_group_items(cand, cg, keep)
        placed += [act[j] for j in keep]
        rec["joined"] += sum(1 for j in keep if (act[j], nxt[act[j]] - 1) in via_less)
        items = merge_routes([items, ok], "pre")
        cur = merge_routes([cur, ok], "s1e-own")
    rec["placed"] = len(placed)
    return set(placed), items, rec


def _handed(row, new, ho, srv, bl):
    """(slots handed over, the handed-over items) of one array as the stage's hand-over block takes them."""
    if row["kept"]:
        return len(ho["slots"]), new
    if bl is not None:
        return len(bl["slots"]), bl["routes"]
    if srv is not None:
        return 0, srv["routes"]
    return 0, None


def own_extra(new_b, hand_b, ho_b, scan, balls):
    """B's plane service that G's rule does not hand over (it leaves out every zone net with a SLOT in the array; on
    a big BGA that is GND: ownrep_1207 v2, H02 U1, 142 GND balls whose S1p fanout B's escapes displaced stayed
    unserved): the connected groups (own_groups) of B's zone-net items not handed over that touch a ball B SERVED and
    no zone-net SLOT ball. -> (items as a routes dict, its groups, {group index: served balls it touches})."""
    hid = {id(x) for x in hand_b["tracks"]} | {id(x) for x in hand_b["vias"]} if hand_b is not None else set()
    zone = lambda n: scan["nets"].get(n) == "Z"   # noqa: E731
    z = dict(empty_routes(), stage="escape",
             tracks=[t for t in new_b["tracks"] if zone(t["net"]) and id(t) not in hid],
             vias=[v for v in new_b["vias"] if zone(v["net"]) and id(v) not in hid])
    groups = own_groups(z)
    slot_balls = {s["ball"] for s in ho_b["slots"] if zone(s["net"])}
    served = set(ho_b["served"])
    keep = []
    for gi, g in enumerate(groups):
        tb = _touch(balls, g["net"], g["pts"])
        if tb and not tb & slot_balls and tb & served:
            keep.append(gi)
    items = own_group_items(z, groups, keep)
    g2 = own_groups(items)
    return items, g2, {gi: sorted(_touch(balls, g["net"], g["pts"]) & served) for gi, g in enumerate(g2)}


def _own_row(row):
    return {k: row.get(k) for k in ("kept", "ball_kept", "sigma", "slots", "reasons", "seconds", "time_cut",
                                    "wall_stops")}


def _own_try(u, k, ad, c, pre_mod, kept_items, base_cache, dl, a, kw):
    """PCBR_S1E_OWNPWR: variant B of one array (see OWN_ENV's note). a = A's (row, new, ho, union, srv, bl).
    Returns (the tuple the stage goes on with, the `own` record, the new plane copper or None when A stands)."""
    row = a[0]
    rec = {"tried": False}
    if row["kept"]:
        rec["why"] = "A kept"
    elif row.get("time_cut"):
        rec["why"] = "A cut"
    elif not row.get("plan_s"):
        rec["why"] = "A not run"
    if "why" in rec:
        return a, rec, None
    box = own_box(c["scan"], u["fids"])
    sp = own_strip(pre_mod, c["scan"], box)
    if sp is None:
        rec["why"] = "arcs in the plane copper" if pre_mod.get("arcs") else "no pad box"
        return a, rec, None
    keep_pre, stripped = sp
    rec["stripped"] = [len(stripped["tracks"]), len(stripped["vias"])]
    if not stripped["tracks"] and not stripped["vias"]:
        rec["why"] = "no zone-net plane copper in the box"
        return a, rec, None
    if dl - time.time() < MIN_START_S:
        rec["why"] = "no stage room for B"
        return a, rec, None
    copper_b = merge_routes([keep_pre, kept_items], "pre")
    ad_b = ad + "_own"
    row_b, new_b, ho_b, union_b = _one_array(u, ad_b, c, copper_b, base_cache, ("own", k), dl, **kw)
    srv_b = c.pop("served", None)
    bl_b = c.pop("ball", None) if kw.get("ball") else None
    slots_a, _ = _handed(*a[:3], a[4], a[5])
    slots_b, hand_b = _handed(row_b, new_b, ho_b, srv_b, bl_b)
    rec.update(tried=True, slots_a=slots_a, slots_b=slots_b, a=_own_row(row), b=_own_row(row_b))
    if row_b.get("time_cut"):
        rec["why"] = "B cut"
        return a, rec, None
    if hand_b is None or slots_b <= slots_a:
        rec["why"] = "B hands over %d slots, A %d" % (slots_b, slots_a)
        return a, rec, None
    after = merge_routes([copper_b, hand_b], "s1e-own")
    balls = own_balls(c["scan"], u["fids"])
    # the balls B serves with copper it hands over: a kept B all its SERVED balls; BALL / SERVED-only the balls G's
    # rule handed over (bl["served"] / srv["balls"])
    served_b = list(ho_b["served"] if row_b["kept"] else bl_b["served"] if bl_b is not None
                    else srv_b["balls"] if srv_b is not None else [])
    extra = None
    if not row_b["kept"]:
        # B's plane service G's rule leaves out (own_extra), checked like the restore: groups a check names leave
        ex_items, ex_groups, ex_balls = own_extra(new_b, hand_b, ho_b, c["scan"], balls)
        if ex_groups:
            keep_x, xrec = own_restore(c, ad_b, after, ex_items, ex_groups, dl, os.path.join(ad_b, "children.log"),
                                       tag="own_extra")
            extra = own_group_items(ex_items, ex_groups, keep_x)
            sv = set(served_b)
            for gi in keep_x:
                sv.update(ex_balls.get(gi, ()))
            rec["extra"] = {"groups": len(ex_groups), "kept": len(keep_x), "balls": len(sv) - len(set(served_b)),
                            "check": xrec}
            served_b = sorted(sv)
            after = merge_routes([after, extra], "s1e-own")
    groups = own_groups(stripped)
    keep_g, rrec = own_restore(c, ad_b, after, stripped, groups, dl, os.path.join(ad_b, "children.log"))
    ks = set(keep_g)
    dropped = [gi for gi in range(len(groups)) if gi not in ks]
    refan_items = None
    if OWN_REFAN > 0 and dropped:
        # PCBR_S1E_OWN_REFAN: the dropped groups own_refan can move go back moved (counted restored, not lost)
        base_r = merge_routes([after, own_group_items(stripped, groups, keep_g)], "s1e-own")
        placed, refan_items, frec = own_refan(c, ad_b, base_r, stripped, groups, dropped, dl,
                                              os.path.join(ad_b, "children.log"))
        rec["refan"] = frec
        dropped = [gi for gi in dropped if gi not in placed]
    lost, lost_balls = own_lost(groups, dropped, balls, merge_routes([hand_b] + ([extra] if extra else []), "x"),
                                served=served_b)
    rec["served_b"] = len(served_b)
    rec.update(groups=len(groups), restored=len(keep_g), dropped=len(dropped), lost=lost, lost_balls=lost_balls,
               restore=rrec)
    # OWN_LOSTW: a dropped group touching no zone ball (a capacitor's fanout) counts this much; a lost ball counts 1
    cost = own_cost(lost, lost_balls)
    if OWN_LOSTW != 1.0:
        rec["cost"] = round(cost, 2)
    if slots_b - cost <= slots_a:
        rec["why"] = "B %d slots - %g lost <= A %d" % (slots_b, cost, slots_a)
        return a, rec, None
    rec.update(won=True, why="B %d slots - %g lost > A %d" % (slots_b, cost, slots_a))
    # every pad (balls and the capacitors under the array) a dropped group touched: the stage lists the ones the final
    # copper leaves unserved for S3 (own_unserved, own_add_lost)
    rec["dropped_pads"] = sorted(own_touched_pads(c["scan"], groups, dropped))
    if row.get("wall_stops"):   # A's realisation reached a wall stop: the board's later arrays are marked as before
        row_b["wall_stops"] = row_b.get("wall_stops", 0) + row["wall_stops"]
    if extra is not None and (extra["tracks"] or extra["vias"]):
        # B's own plane service joins its hand-over (the served balls with it)
        if bl_b is not None:
            bl_b = dict(bl_b, routes=merge_routes([bl_b["routes"], extra], "escape"), served=served_b)
        elif srv_b is not None:
            srv_b = dict(srv_b, routes=merge_routes([srv_b["routes"], extra], "escape"), balls=served_b)
    new_pre = merge_routes([keep_pre, own_group_items(stripped, groups, keep_g)] +
                           ([refan_items] if refan_items is not None else []), "pre")
    return (row_b, new_b, ho_b, union_b, srv_b, bl_b), rec, new_pre


def plan_wall_rounds(pd):
    """The planner's rounds (in its out dir `pd`) whose realisation reached `pcbr escape`'s wall backstop (code check
    甲-1): every round of rows.json summary.rounds with rust_s >= WALL_FACTOR x ESC_TIME_LIMIT_S, plus the kept round
    when its report (escape_report.txt, the kept round's: plan_escape.py:3214, 3292-3294) has an ARRAY wall_stop=1.
    The planner keeps no per-round report, so rust_s (its wall seconds around the child) is the marker for the other
    rounds; it is never under the bound for a round that stopped on the wall. Returns sorted round numbers."""
    out = set()
    summ = {}
    p = os.path.join(pd, "rows.json")
    if os.path.exists(p):
        with open(p, encoding="utf-8") as f:
            summ = json.load(f).get("summary") or {}
    for r in summ.get("rounds") or []:
        if float(r.get("rust_s") or 0.0) >= WALL_FACTOR * ESC_TIME_LIMIT_S:
            out.add(int(r.get("round") or 0))
    prep = read_esc_report(os.path.join(pd, "escape_report.txt"))
    if prep and prep["wall_stop"]:
        out.add(int(summ.get("kept_round") or len(summ.get("rounds") or []) or 0))
    return sorted(out)


def kl_read(pd):
    """PCBR_S1E_KEEPLAST: the planner's sealed rounds in its out dir `pd` (plan_escape.kl_seal). Returns
    {"markers": the markers that parse and name their own round, in round order; "started": the highest N with
    kl\\r<N>.start.json; "realising": the highest N with kl\\r<N>.realise.json; "finished": the highest marker's N (0 when
    none); "sealed": the round whose three files in kl\\r<N>\\ match the marker's sizes and hashes (the highest marker
    only: older snapshots are removed once the next marker exists), None when none; "dir": its directory;
    "error": why the highest marker's files do not verify (names the file), else None; "skip": kl\\skip.json or None}.
    Reads nothing outside kl\\."""
    d = os.path.join(pd, KL_DIR)
    out = {"markers": [], "started": 0, "realising": 0, "finished": 0, "sealed": None, "dir": None, "error": None,
           "skip": None}
    if not os.path.isdir(d):
        return out
    names = os.listdir(d)
    marks = {}
    for nm in names:
        m = re.match(r"^r(\d+)\.(start\.|realise\.)?json$", nm)
        if not m:
            continue
        n = int(m.group(1))
        if m.group(2) == "start.":
            out["started"] = max(out["started"], n)
        elif m.group(2) == "realise.":
            out["realising"] = max(out["realising"], n)
        else:
            try:
                with open(os.path.join(d, nm), encoding="utf-8") as f:
                    mk = json.load(f)
            except (OSError, ValueError):
                continue
            if isinstance(mk, dict) and mk.get("kl") == 1 and mk.get("round") == n and isinstance(mk.get("files"), dict):
                marks[n] = mk
    out["markers"] = [marks[n] for n in sorted(marks)]
    if os.path.exists(os.path.join(d, "skip.json")):
        try:
            with open(os.path.join(d, "skip.json"), encoding="utf-8") as f:
                out["skip"] = json.load(f)
        except (OSError, ValueError):
            pass
    if not marks:
        return out
    n = max(marks)
    out["finished"] = n
    rd = os.path.join(d, "r%d" % n)
    for name in KL_FILES:
        p = os.path.join(rd, name)
        want = (marks[n]["files"] or {}).get(name)
        if not want:
            out["error"] = "kl/r%d.json names no %s" % (n, name)
        elif not os.path.exists(p):
            out["error"] = "kl/r%d/%s missing" % (n, name)
        elif os.path.getsize(p) != want[0] or pcbr_io.fnv1a64_file(p) != want[1]:
            out["error"] = "kl/r%d/%s: size or hash differs from its marker" % (n, name)
        if out["error"]:
            return out
    out["sealed"], out["dir"] = n, rd
    return out


def kl_rounds(markers):
    """PCBR_S1E_KEEPLAST: the per-round record of the row (`kl.rounds`) from the planner's markers (limit_hit,
    limit_hit_early, iters, searches, repaired: plan_escape.kl_round_rec; None from a marker without them)."""
    return [{k: m.get(k) for k in ("round", "plan_s", "rust_s", "work_s", "work_share_s", "limit_hit", "limit_hit_early",
                                   "iters", "searches", "repaired", "wall_stop", "escapes", "ok", "failed", "t_end_s")}
            for m in markers]


def kl_not_started(stop="not-started"):
    """PCBR_S1E_KEEPLAST: the `kl` of an array row that ran no planner child."""
    return {"keep_why": "nothing", "stop": stop, "rounds_started": 0, "rounds_finished": 0, "round_handed": None,
            "killed_in": None, "skipped": None, "rounds": [], "child_room_s": None, "reserve_s": None, "post_s": None,
            "kill_s": None, "not_started": [], "handed": {"slots": 0, "served": 0}, "error": None}


def _load1():
    """PCBR_S1E_KEEPLAST: the 1-minute load average (None where the OS has none, e.g. Windows)."""
    try:
        return round(os.getloadavg()[0], 2)
    except (AttributeError, OSError):
        return None


def _mark(row, text, reason):
    """Add a time-cut mark to an array row: the text to time_cut, the reason to reasons (after "time-cut")."""
    row["time_cut"] = (row["time_cut"] + "; " + text) if row.get("time_cut") else text
    rs = [r for r in row.get("reasons") or [] if r != reason]
    i = 1 if rs[:1] == ["time-cut"] else 0
    row["reasons"] = rs[:i] + [reason] + rs[i:]


def _inside(path, root):
    """SEE's leak rule: the planner's --pre file must lie inside the stage directory (the router's own copper)."""
    p, r = os.path.normcase(os.path.abspath(path)), os.path.normcase(os.path.abspath(root))
    if os.path.commonpath([p, r]) != r:
        raise LeakError("--pre %s is not inside the stage directory %s" % (path, root))
    return path


def plan_previa(plan_path, rep_path, served):
    """SEE: the plan's PREVIA records (standing vias reused, H_DIRECTION_A_FABLE.md §3.1) against the realisation:
    -> {"pre_vias": PREVIA records, "pre_vias_ok": of those reported `VIA ... ok`, "pre_balls": PLANE balls on them,
    "pre_served": of those reported SERVED}."""
    pv, balls, ok = set(), set(), 0
    if os.path.exists(plan_path):
        with open(plan_path, encoding="ascii", errors="replace") as f:
            for ln in f:
                t = ln.split()
                if t[:1] == ["PREVIA"] and len(t) >= 6:
                    pv.add((int(t[1]), int(t[2])))
                elif t[:1] == ["PLANE"] and len(t) >= 4 and (int(t[1]), int(t[2])) in pv:
                    balls.add(int(t[3]))
    if pv and rep_path and os.path.exists(rep_path):
        with open(rep_path, encoding="ascii", errors="replace") as f:
            for ln in f:
                t = ln.split()
                if t[:1] == ["VIA"] and len(t) >= 4 and (int(t[1]), int(t[2])) in pv and t[3] == "ok":
                    ok += 1
    return {"pre_vias": len(pv), "pre_vias_ok": ok, "pre_balls": len(balls),
            "pre_served": len(balls & set(served))}


def _one_array(u, ad, c, copper, base_cache, nkey, deadline, keep_served=False, see=False, ball=False, dest=None,
               keeplast=False):
    """Plan, realise and check one array (copper so far = `copper`, the baseline check cached per `nkey`).
    `deadline` is the backstop (ruling 1): a child still running at it is killed and the array is a time cut. A wall
    stop of `pcbr escape` in any planner round or in the stage's realisation is a time cut with reason "wall" (code
    check 甲-1); it does not change the keep decision. Returns (row, new routes dict or None, hand-over dict or None,
    union dict). keep_served (PCBR_S1E_SERVED): an array the keep rule does not keep tries its plane service alone
    (`_served_try`); when that holds, c["served"] = {"routes", "union", "balls"} for run_escfirst.
    see (rung H switch 1, PCBR_S1E_SEE=1; False = as before): the planner gets `--pre <array dir>\\pre.routes` (the copper
    so far: its rounds plan and realise on it); when its board dir holds a copy of the real board (no PAIRFIRST planner
    board, c["planner_real"]), the stage takes the planner's kept round (its escape.routes / escape_report.txt) as the
    array's one realisation and runs no `pcbr escape` of its own; the union check runs on the stage side as before.
    The row gets realised_by ("planner" / "stage") and plan_previa's counts.
    ball (rung H switch 2, PCBR_S1E_BALL=1; False = as before): an array not kept for σ alone tries the per-ball
    hand-over (_ball_try, after G's _served_try when keep_served); when it holds, c["ball"] = {"routes", "union",
    "slots", "served"} for run_escfirst. The row gets ball_kept and the ball_* counts.
    dest (rung H, PCBR_S1E_DEST=1; None = as before): the children's environment carries PCBR_ESC_DEST (run_escfirst);
    the row gets `dest`: the plan's zone per planner array (rows.json `dest`), the planner's DEST constants, and the
    realisation report's read-out (read_dest_report: sums, ring_why, split, ends).
    keeplast (rung H, PCBR_S1E_KEEPLAST=1, only with see and the real board in the planner's dir; False = as before): the
    planner gets `--keeplast <dl_child>` and is killed at dl_child = deadline - min(KL_RESERVE_S, KL_RESERVE_FRAC x room);
    every other child keeps `deadline`. A planner killed there with a sealed round (kl_read) is no time cut of the plan
    step: its plan, realisation and report are the three files of that round, its rows the marker's, and the array
    goes on as an array whose planner ended (union check, keep rule, SERVED, BALL); its live files and rows.json are
    never opened. A sealed round whose SLOT count is not the marker's ESC ok, or whose σ is not the marker's failed
    count, is an error (reason "error"). In a salvage, DEST's row["dest"] gets plan [] and constants None. The row gets
    `kl` (_kl_row) and, for a round the clock chose (a kill or a no-room stop), the reasons time-cut (a kill) and
    cut-kept in front and a time_cut text. A killed planner's sealed round is taken only when the kill left post room
    (KL_POST_MIN_S / KL_POST_FRAC, review 乙-1), else kl.error "no post room" and the plain cut; with the switch on a
    child whose room is gone is not started (a cut, kl.not_started)."""
    ref = u["ref"]
    row = {"ref": ref, "rid": u["rid"], "pads": u["pads"], "backstop_s": round(deadline - time.time(), 1),
           "kept": False, "sigma": None, "sigma_planner": None, "new_viol": None, "reasons": [], "slots": 0, "served": 0,
           "noesc": 0, "plan_s": 0.0, "realise_s": 0.0, "check_s": 0.0, "seconds": 0.0, "wall_stops": 0,
           "wall_rounds": [], "wall_realise": 0, "time_cut": None}
    t_arr = time.time()
    pd = os.path.join(ad, "plan")
    os.makedirs(pd, exist_ok=True)
    if c.get("cache_pkl") and os.path.exists(c["cache_pkl"]):
        shutil.copyfile(c["cache_pkl"], os.path.join(pd, "cache_board.pkl"))   # the planner re-checks its key
    # the copper so far, written before any child (code check 乙-1): the realiser reads it, and the alone-rerun control
    # of an array cut in its plan step starts from it
    pre_k = _write_pre(os.path.join(ad, "pre.routes"), copper, c["h_base"])
    clog = os.path.join(ad, "children.log")
    cut = []

    def child(step, cmd, dl=None):
        # P14: each child's argv and its environment's key names (never the values) go to the stage record
        c.setdefault("children", []).append({"ref": ref, "step": step, "argv": [str(x) for x in cmd],
                                             "env_keys": sorted(c["env"])})
        room = (deadline if dl is None else dl) - time.time()
        if kl is not None and room <= 0:
            # PCBR_S1E_KEEPLAST (review 乙-1): its room is gone (a slow kill ate it): not started, a cut as if killed
            kl["not_started"].append(step)
            cut.append(step)
            return -9, 0.0
        rc, dt, to = run_child(cmd, c["env"], max(0.1, room), clog)
        if to:
            cut.append(step)
        return rc, dt

    def done(reasons):
        row["seconds"] = round(time.time() - t_arr, 2)
        if cut and "time-cut" not in reasons:
            reasons = ["time-cut"] + [r for r in reasons if r != "error"]
        row["reasons"] = reasons
        if cut:
            _mark(row, "killed at the backstop: " + ",".join(cut), "time-cut")
        row["wall_stops"] = len(row["wall_rounds"]) + row["wall_realise"]
        if row["wall_stops"]:
            w = (["planner round(s) %s" % ",".join(map(str, row["wall_rounds"]))] if row["wall_rounds"] else []) \
                + (["the stage's realisation"] if row["wall_realise"] else [])
            _mark(row, "wall stop of pcbr escape (backstop %g s): %s" % (WALL_FACTOR * ESC_TIME_LIMIT_S, ", ".join(w)),
                  "wall")
        return row
    # 1. plan (plan_escape.py run, as written)
    cmd = [c["py"], "-I", PLANNER, "run", c["in_dir"], pd, "--arrays", ref, "--variant", PLAN_VARIANT,
           "--time-limit", "%g" % ESC_TIME_LIMIT_S, "--rounds", str(PLAN_ROUNDS)]
    if c["exe"]:
        cmd += ["--exe", c["exe"]]
    if see:
        cmd += ["--pre", _inside(pre_k, c["out"])]
    kl = None   # PCBR_S1E_KEEPLAST: this array's `kl` state (None = off)
    if keeplast:
        t_kl = time.time()
        reserve = min(KL_RESERVE_S, KL_RESERVE_FRAC * (deadline - t_kl))
        dl_child = deadline - reserve
        cmd += ["--keeplast", "%.3f" % dl_child]
        kl = {"child_room_s": round(dl_child - t_kl, 2), "reserve_s": round(reserve, 2), "killed": False, "rc": None,
              "read": None, "summary": None, "judged": False, "error": None, "kill_s": None, "not_started": []}
        rc, dt = child("plan", cmd, dl=dl_child)
        kl.update(rc=rc, killed="plan" in cut, t_post=time.time())
        if kl["killed"]:
            kl["kill_s"] = round(kl["t_post"] - dl_child, 2)   # 乙-1: the kill's time past the child deadline
    else:
        rc, dt = child("plan", cmd)
    row["plan_s"] = round(dt, 2)
    if os.path.exists(os.path.join(pd, "cache_board.pkl")):
        c["cache_pkl"] = os.path.join(pd, "cache_board.pkl")
    plan = os.path.join(pd, "escape_plan.txt")
    prow = []
    salv = None   # PCBR_S1E_KEEPLAST: the sealed round taken after a kill (kl_read), None = the live files as before
    if kl is not None:
        kl["read"] = kl_read(pd)
    if kl is not None and kl["killed"]:
        # rule B: a killed planner's output is read only from its highest sealed round (never rows.json, never the live
        # files, which the killed round may have left half written)
        kr = kl["read"]
        kl["error"] = kr["error"]
        post_min = min(KL_POST_MIN_S, KL_POST_FRAC * reserve)
        if kr["sealed"] and deadline - kl["t_post"] < post_min:
            # 乙-1: the kill took the room the checks need: no salvage, the plain cut (no check started to be killed)
            kl["error"] = "no post room (%.1f s left after a %.1f s kill, %.1f s needed): sealed round %d not taken" % (
                deadline - kl["t_post"], kl["kill_s"], post_min, kr["sealed"])
        elif kr["sealed"]:
            salv = kr
            cut.remove("plan")
            mk = kr["markers"][-1]
            plan = os.path.join(kr["dir"], "escape_plan.txt")
            prow = [dict(r_) for r_ in mk.get("rows") or []]
    elif os.path.exists(os.path.join(pd, "rows.json")):
        with open(os.path.join(pd, "rows.json"), encoding="utf-8") as f:
            pj_ = json.load(f)
        prow = pj_.get("rows", [])
        if kl is not None:
            kl["summary"] = pj_.get("summary") or {}
    row["sigma_planner"] = sum(r["sigma"] for r in prow) if prow else None
    row["planner_arrays"] = len(prow)
    if kl is not None and kl["killed"]:
        # the wall stops of the finished rounds, from their markers (the rows.json rule: rust_s at the wall bound, or
        # the report's ARRAY wall_stop)
        row["wall_rounds"] = sorted(m["round"] for m in kl["read"]["markers"]
                                    if float(m.get("rust_s") or 0.0) >= WALL_FACTOR * ESC_TIME_LIMIT_S or m.get("wall_stop"))
    else:
        row["wall_rounds"] = plan_wall_rounds(pd)
    if salv is None and (rc != 0 or not prow or not os.path.exists(plan)):
        return _kl_row(done(["planner-rc%s" % rc] if rc != 0 else ["no-array"]), kl), None, None, None
    # 2. realise with --pre (the copper so far)
    if see and c.get("planner_real"):
        # SEE: one realisation per array. The planner's rounds ran `pcbr escape --pre <this pre.routes>` on a copy of the
        # real board, so its kept round (escape.routes / escape_report.txt in its out dir) is the stage's realisation;
        # its wall stops are in wall_rounds already (plan_wall_rounds reads the kept round's report)
        esc = os.path.join(pd, "escape.routes") if salv is None else os.path.join(salv["dir"], "escape.routes")
        rep_p = os.path.join(pd, "escape_report.txt") if salv is None else os.path.join(salv["dir"], "escape_report.txt")
        row["realised_by"] = "planner"
        rep = read_esc_report(rep_p)
        if rep is None or not os.path.exists(esc):
            return _kl_row(done(["realise-planner"]), kl), None, None, None
    else:
        esc = os.path.join(ad, "escape.routes")
        rep_p = os.path.join(ad, "escape_report.txt")
        rc, dt = child("realise", [c["exe"] or "pcbr", "escape", c["board"], plan, esc, "--pre", pre_k, "--report",
                                   rep_p, "--time-limit", "%g" % ESC_TIME_LIMIT_S])
        row["realise_s"] = round(dt, 2)
        rep = read_esc_report(rep_p)
        row["wall_realise"] = 1 if ((rep and rep["wall_stop"]) or dt >= WALL_FACTOR * ESC_TIME_LIMIT_S) else 0
        if see:
            row["realised_by"] = "stage"
        if rc not in (0, 1) or rep is None or not os.path.exists(esc):
            return _kl_row(done(["realise-rc%s" % rc]), kl), None, None, None
    row["sigma"] = sum(rep["sigma"].values())
    row["escapes"] = sum(rep["escapes"].values())
    if dest:
        if salv is None:
            with open(os.path.join(pd, "rows.json"), encoding="utf-8") as f:
                psum = json.load(f).get("summary") or {}
        else:
            psum = {}   # KEEPLAST salvage: no rows.json (the killed child never wrote it)
        dr = read_dest_report(rep_p) or {}
        # the plan's zone per planner array (its rows.json `dest` without the report copy: the read-out is dr's)
        row["dest"] = dict(dr, plan=[{k: v for k, v in (r.get("dest") or {}).items() if k != "report"} for r in prow]
                           if salv is None else [], constants=psum.get("dest"))
    outr = pcbr_io.read_routes(esc)
    nt, nv, missing = routes_minus(outr, copper)
    ho = handover_lines(esc)
    row["slots"], row["served"], row["noesc"] = len(ho["slots"]), len(ho["served"]), len(ho["noesc"])
    ok = not missing
    if missing:
        row["pre_missing"] = missing
    if salv is not None:
        # one round, one source: the sealed files are the marker's round (SLOT count = its ESC ok, σ = its failed)
        mk = salv["markers"][-1]
        if len(ho["slots"]) != mk.get("ok") or row["sigma"] != mk.get("failed"):
            ok = False
            kl["error"] = "kl/r%d: %d SLOT / ESC ok %s, sigma %d / failed %s" % (
                salv["sealed"], len(ho["slots"]), mk.get("ok"), row["sigma"], mk.get("failed"))
    if see:
        row.update(plan_previa(plan, rep_p, ho["served"]))
        if row.get("realised_by") == "planner" and (outr.get("source") or "").lower() != c["h_base"]:
            ok = False      # the planner realised on another board file
            row["source_mismatch"] = outr.get("source")
    new = {"stage": "escape", "tracks": nt, "vias": nv, "open": [], "stats": {}}
    vfids = {r_[0] for r_ in c["scan"].get("vipin", ())} & set(u["fids"])
    if vfids:
        # VIPNOFIT read-out (a listed array only): the plan's VIAIN vias, the realised new vias centred on a listed
        # ball, and the VIPIN padstacks of the array's footprint(s) (class id -> [dia, drill])
        with open(plan, encoding="ascii", errors="replace") as f_:
            n_viain = sum(1 for ln in f_ if ln.startswith("VIAIN "))
        row["vip_nofit"] = {"planned": n_viain, "realised": vip_count(c, nv), "kept": 0,
                            "padstack": {str(r_[1]): [r_[3], r_[4]] for r_ in c["scan"]["vipin"] if r_[0] in vfids}}
    pcbr_io.write_routes(os.path.join(ad, "esc_new.routes"), new, c["h_base"])
    # 3. check: (copper so far + new) against the copper so far
    t_chk = time.time()
    if nkey not in base_cache:
        bchk = os.path.join(ad, "check_base.txt")
        rcb, _ = child("check-base", [c["exe"] or "pcbr", "check", c["board"], pre_k, "--report", bchk])
        if rcb in (0, 1) and os.path.exists(bchk):
            base_cache[nkey] = read_viol(bchk)
        else:
            ok = False
    union = merge_routes([copper, new], "s1e-check")
    up = os.path.join(ad, "union.routes")
    pcbr_io.write_routes(up, union, c["h_base"])
    uchk = os.path.join(ad, "check_union.txt")
    rcu, _ = child("check", [c["exe"] or "pcbr", "check", c["board"], up, "--report", uchk])
    row["check_s"] = round(time.time() - t_chk, 2)
    if rcu in (0, 1) and os.path.exists(uchk) and nkey in base_cache:
        nviol, d = new_violations(read_viol(uchk), base_cache[nkey])
        row["new_viol"] = nviol
        if nviol:
            row["new_viol_kinds"] = dict(Counter(k_[0] for k_ in d.elements()))
    else:
        ok = False
    slots_ok = all(c["scan"]["layers"].get(s["layer"]) == "S" for s in ho["slots"])
    kept_, why = keep_rule(row["sigma"], row["new_viol"], ok=ok, in_time=not cut, slots_ok=slots_ok)
    row["kept"] = kept_ and not cut
    if kl is not None:
        kl["judged"] = not cut    # the round went to the keep rule (the stage's own checks not killed)
    c.pop("served", None)
    if keep_served and not row["kept"] and not cut and why and set(why) <= SERVED_REASONS and nkey in base_cache:
        _served_try(row, ad, c, new, ho, copper, base_cache[nkey], child, cut)
    if ball:
        c.pop("ball", None)
        row["ball_kept"] = False
        if not row["kept"] and not cut and why == ["sigma"] and nkey in base_cache:
            _ball_try(row, ad, c, new, ho, copper, base_cache[nkey], child, cut, union)
    done(why)
    return _kl_row(row, kl), new, ho, union


def _kl_row(row, kl):
    """PCBR_S1E_KEEPLAST: the array row's `kl` (design §4) from the state _one_array kept (kl None: the row as it is).
    keep_why: "finished" (the rounds ended as they would without a clock and the last went to the keep rule),
    "cut-kept" (the clock ended them, a kill at dl_child or a no-room stop, and the last finished round went to the keep
    rule), "nothing" (no round was judged). stop: natural, no-room, killed, error. skipped: stop rule A's
    {round, now_s, est_s, deadline_s} when it fired, else None (the one key that answers "did the skip fire"). A
    cut-kept row: reasons time-cut (a kill) and cut-kept in front, time_cut names the cut and the round kept.
    kill_s: seconds past dl_child the killed planner child took to return (None: not killed); not_started: the child
    steps not started because their room was gone (乙-1). handed is set by run_escfirst."""
    if kl is None:
        return row
    kr = kl["read"]
    summ = kl["summary"] or {}
    ks = summ.get("keeplast") or {}
    if kl["killed"]:
        stop, skipped = "killed", kr.get("skip")
        n = max(kr["started"], 1)
        phase = ("tail" if kr["finished"] >= n else "realise" if kr["realising"] >= n else "plan")
        killed_in = {"round": n, "phase": phase}
    elif kl["rc"] == 0 and ks.get("stop") in ("natural", "no-room"):
        stop, skipped, killed_in = ks["stop"], ks.get("skipped"), None
    else:
        stop, skipped, killed_in = "error", kr.get("skip"), None
    if not kl["judged"]:
        why_k, handed_round = "nothing", None
    elif stop == "killed":
        why_k, handed_round = "cut-kept", kr["sealed"]
    else:   # the planner ended (rc 0): its kept round, the live files, as before
        why_k = "cut-kept" if stop == "no-room" else "finished"
        handed_round = summ.get("kept_round", kr["finished"] or None)
    row["kl"] = {"keep_why": why_k, "stop": stop, "rounds_started": kr["started"], "rounds_finished": kr["finished"],
                 "round_handed": handed_round, "killed_in": killed_in, "skipped": skipped,
                 "rounds": kl_rounds(kr["markers"]), "child_room_s": kl["child_room_s"], "reserve_s": kl["reserve_s"],
                 "post_s": round(time.time() - kl["t_post"], 2), "kill_s": kl["kill_s"],
                 "not_started": list(kl["not_started"]), "handed": {"slots": 0, "served": 0}, "error": kl["error"]}
    if why_k == "cut-kept":
        if stop == "killed":
            text = "killed at the child deadline in round %d (%s); round %d (sealed) went to the keep rule" % (
                killed_in["round"], killed_in["phase"], handed_round)
        else:
            text = "no room for round %s (now %s s + %s s > child deadline %s s); round %s went to the keep rule" % (
                (skipped or {}).get("round"), (skipped or {}).get("now_s"), (skipped or {}).get("est_s"),
                (skipped or {}).get("deadline_s"), handed_round)
        row["time_cut"] = text + ("; " + row["time_cut"] if row.get("time_cut") else "")
        rs = [r_ for r_ in row.get("reasons") or [] if r_ not in ("time-cut", "cut-kept")]
        row["reasons"] = (["time-cut", "cut-kept"] if stop == "killed" else ["cut-kept"]) + rs
    return row


def _ball_try(row, ad, c, new, ho, copper, base_viol, child, cut, union):
    """PCBR_S1E_BALL: the per-ball hand-over of an array whose only keep-rule reason is σ (its union check is clean).
    Handed over: the SLOTs of signal nets (not kind Z) and every item of `new` on those nets, plus, when G's
    _served_try held (c["served"], PCBR_S1E_SERVED), its zone-net items and balls unchanged. Left out: the items of a
    signal net with no SLOT here (failed balls stay S3 pins without copper: no via pins), and every other zone-net item
    and zone-net SLOT (power/ground is handed over by G's rule only). The items keep `new`'s order. When they are all of
    `new`, the union check is their check; else (copper so far + them) gets its own `pcbr check` (child step
    "check-ball"), zero new violations against the cached baseline. A child killed at the backstop keeps nothing and
    does not mark the row a time cut (the array is not kept anyway); without the BALL hand-over G's served-only result
    stands. Row: ball_kept, ball_slots, ball_served, ball_items [tracks, vias], ball_left_nets / ball_left_items (signal
    nets with no SLOT), ball_zone_slots (zone-net SLOTs not handed over), ball_mixed_nets (handed-over nets that also
    have a failed ball here), ball_failed (σ: the balls that stay pins), ball_check ("union" | "check-ball"),
    ball_new_viol, ball_cut."""
    scan = c["scan"]
    zone = lambda n: scan["nets"].get(n) == "Z"   # noqa: E731
    srv = c.get("served")
    sig_slots = [s for s in ho["slots"] if not zone(s["net"])]
    sig_nets = {s["net"] for s in sig_slots}
    srv_nets = {t["net"] for t in srv["routes"]["tracks"]} | {v["net"] for v in srv["routes"]["vias"]} if srv else set()
    keep = sig_nets | srv_nets
    br = {"stage": "escape", "open": [], "stats": {},
          "tracks": [t for t in new["tracks"] if t["net"] in keep], "vias": [v for v in new["vias"] if v["net"] in keep]}
    left = [x for x in new["tracks"] + new["vias"] if x["net"] not in keep and not zone(x["net"])]
    pads = scan["pads"]
    failed_nets = {pads[b]["net"] for b, _ in ho["noesc"] if b in pads}
    row.update(ball_slots=0, ball_served=0, ball_items=[len(br["tracks"]), len(br["vias"])],
               ball_left_nets=len({x["net"] for x in left}), ball_left_items=len(left),
               ball_zone_slots=len(ho["slots"]) - len(sig_slots), ball_mixed_nets=len(sig_nets & failed_nets),
               ball_failed=row["sigma"], ball_check=None, ball_new_viol=None)
    if not sig_slots:
        return
    if len(br["tracks"]) == len(new["tracks"]) and len(br["vias"]) == len(new["vias"]):
        union_b = union             # every new item: the union check (clean) is theirs
        row.update(ball_check="union", ball_new_viol=row["new_viol"])
    else:
        union_b = merge_routes([copper, br], "s1e-check")
        up = os.path.join(ad, "union_ball.routes")
        pcbr_io.write_routes(up, union_b, c["h_base"])
        bp = os.path.join(ad, "check_ball.txt")
        n_cut = len(cut)
        rc, _ = child("check-ball", [c["exe"] or "pcbr", "check", c["board"], up, "--report", bp])
        row["ball_check"] = "check-ball"
        if len(cut) > n_cut:
            del cut[n_cut:]
            row["ball_cut"] = True
            return
        if rc not in (0, 1) or not os.path.exists(bp):
            return
        nv, _ = new_violations(read_viol(bp), base_viol)
        row["ball_new_viol"] = nv
        if nv != 0:
            return
    balls = list(srv["balls"]) if srv else []
    row.update(ball_kept=True, ball_slots=len(sig_slots), ball_served=len(balls))
    c["ball"] = {"routes": br, "union": union_b, "slots": sig_slots, "served": balls}


def _served_try(row, ad, c, new, ho, copper, base_viol, child, cut):
    """PCBR_S1E_SERVED: the plane service of an array that failed on its signal escapes alone (SERVED_REASONS). Zone
    nets of its SERVED balls, without the nets that also have a SLOT in the array; their items of `new`; kept when
    (copper so far + those items) has zero new violations against the cached baseline, in its own `pcbr check` (a
    child killed at the backstop keeps nothing and does not mark the row a time cut: the array is not kept anyway)."""
    scan = c["scan"]
    pads = scan["pads"]
    slot_nets = {s["net"] for s in ho["slots"]}
    zn = {pads[b]["net"] for b in ho["served"] if b in pads and scan["nets"].get(pads[b]["net"]) == "Z"} - slot_nets
    balls = [b for b in ho["served"] if b in pads and pads[b]["net"] in zn]
    pg = {"stage": "escape", "open": [], "stats": {},
          "tracks": [t for t in new["tracks"] if t["net"] in zn], "vias": [v for v in new["vias"] if v["net"] in zn]}
    row.update(served_only=False, served_kept=0, served_items=[len(pg["tracks"]), len(pg["vias"])], served_new_viol=None)
    if not balls or not (pg["tracks"] or pg["vias"]):
        return
    union_s = merge_routes([copper, pg], "s1e-check")
    up = os.path.join(ad, "union_served.routes")
    pcbr_io.write_routes(up, union_s, c["h_base"])
    sp = os.path.join(ad, "check_served.txt")
    n_cut = len(cut)
    rc, _ = child("check-served", [c["exe"] or "pcbr", "check", c["board"], up, "--report", sp])
    if len(cut) > n_cut:
        del cut[n_cut:]
        row["served_cut"] = True
        return
    if rc in (0, 1) and os.path.exists(sp):
        nv, _ = new_violations(read_viol(sp), base_viol)
        row["served_new_viol"] = nv
        if nv == 0:
            row.update(served_only=True, served_kept=len(balls))
            c["served"] = {"routes": pg, "union": union_s, "balls": balls}


def run_escfirst(workdir, board_file=None, pre=None, only=None, exe=None, out_dir=None, stage_limit_s=None,
                 arrays=None, python=None, log=None, env=None, children=None, planes=None, planner_board=None,
                 keep_served=False, see=False, ball=False, planetgt=False, dest=None, keeplast=False, units_mode=None,
                 robust=False, own=False):
    """The ESCFIRST stage on one board (pipeline.py's S1e block calls it through run_stage).
    own (PCBR_S1E_OWNPWR=1, own_config; False = as before): an array A does not keep, with S1p zone-net copper in its
    pad box, runs again as B without that copper (_own_try, OWN_ENV's note); B stands when its slots minus the zone
    balls it leaves unserved beat A's. The stage backstop gets OWN_EXTRA_S more. Every row gets `own`; the result
    gets pre_own (the plane copper minus what B arrays took out, None when none did) and the record `own` (tried,
    won, the slots gained, groups restored / dropped, balls lost, extra_s).
    keeplast (rung H, PCBR_S1E_KEEPLAST=1; False = as before): on only with see and no planner_board (c["keeplast"]); each
    array's planner child gets --keeplast and a cut array hands its last sealed round to the keep rule (_one_array).
    Every array row gets `kl` (_kl_row; kl_not_started for an array not started), `kl.handed` = the {slots, served}
    that joined the hand-over, and the rows after a cut-kept array `kl_after: <its ref>`. The record gets keeplast,
    kl_reserve_s, cut_kept, cut_kept_arrays and kl_load (the 1-minute load average at the start and the end).
    robust (rung H, PCBR_ARRAYS_ROBUST=1, robust_config; False = as before; the children's environment carries the switch):
    the `arrays` step's robust_only marks (its run under units_mode, else a run of its own for the marks only) order the
    units (robust_order: the arrays as before first, in their order as before, the robust-only ones after); the stage
    backstop is ROBUST_STAGE_LIMIT_S when a robust-only unit runs, else STAGE_LIMIT_S (stage_limit_s, when given, wins);
    the step failing: order and limit as before. The record gets `robust`: step, ok, error, robust_only, order (the
    units' run order), stage_limit_s (= stage_backstop_s) and limit_why ("robust-only arrays: U2,U3", "none", ...).
    units_mode (rung H, PCBR_S1E_UNITS=planner, units_config's mode; None = as before): the units are the planner's arrays
    (planner_arrays on the planner's board dir; array_units(scan, planner=...)), S0's regions when that step fails; the
    record gets `units` (mode, ok, error, seconds, planner, regions, added, region_only, rejected).
    dest (rung H, PCBR_S1E_DEST=1, dest_config's dict; None = as before): every child's environment gets PCBR_ESC_DEST and
    the tuning keys (dest_env, after child_env stripped any); each array's row gets `dest` (_one_array); after the last
    array the corridor audit of the slots handed over (dest_corridor_audit); the record gets `dest`: parts, tune, the
    planner's constants, the sums of DEST_SUM_KEYS, ring_why and split over the realised arrays, the slots handed over
    by end class (handed), corridor_checked and corridor_cut_later.
    planetgt (rung H, PCBR_S3_PLANETGT=1, P9; False = as before): the hand-over drops no served ball from S3's ONLY
    list (slots_as_pins); the record gets planetgt.
    keep_served (rung G, PCBR_S1E_SERVED=1; False = as before): an array that failed only on its signal escapes hands
    over its served power balls (SERVED_REASONS, _served_try): its zone-net items join the kept copper, its entry in
    the hand-over has no slots; the record gets served_only (arrays) and served_only_balls.
    see (rung H switch 1, PCBR_S1E_SEE=1; False = as before): the planner plans and realises on the copper so far
    (`--pre`), and the stage takes its kept round as the array's one realisation (_one_array); keep rule, hand-over
    and S3's input rules are unchanged. The record gets see, realised_by_planner and the PREVIA sums (pre_vias,
    pre_vias_ok, pre_balls, pre_served).
    ball (rung H switch 2, PCBR_S1E_BALL=1; False = as before): an array not kept for σ alone hands over its realised
    signal escapes (_ball_try): its slots (and, with keep_served, G's served balls) join the hand-over and its handed-over
    items the kept copper, as a kept array's do; its failed balls stay S3's pins. The record gets ball, ball_arrays,
    ball_slots, ball_served, ball_failed (the failed balls of BALL arrays) and ball_withdrawn (σ-only arrays whose
    hand-over did not hold).
    workdir: the board's work dir; board_file: the board S3 would read (default workdir\\board.pcbr); pre: the copper
    so far (e.g. planes.routes) or None; only: the step-2 ONLY file or None (full list); exe: pcbr; env: the base
    environment of the children (pipeline: _env_rust()), human and judge keys removed again here; planes: the plane
    planner's planes.json (default: PLANES_JSON next to `only`), read only when `only` is given and the stage edits it
    (丙-D6: record `invariant`; run_stage hands nothing over when it does not hold).
    Time (ruling 1, 11-18): STAGE_LIMIT_S is a backstop. Each array may use all the stage room left (ARRAY_BACKSTOP_S
    caps it when set); an array that finishes while the stage has room is judged on σ and the check only. A child
    killed at the backstop or an array not started for lack of room is a time cut (reason "time-cut"); a wall stop of
    `pcbr escape` in any planner round or in the stage's realisation is a time cut with reason "wall" for that array
    and every later array of the board (code check 甲-1; the keep decision is unchanged). Every cut is marked on its
    row (time_cut) and counted in the record (time_cuts, time_cut_arrays; wall_stops, wall_stop_arrays).
    planner_board (PAIRFIRST, PCBR_S1D=1; None = as before): the file the planner's board dir gets instead of a copy of
    the board (s1_pairs' copy: kept pairs' balls out of the ball list, their copper as keep-outs); realise, check and
    hand-over still read `board`.
    Returns {"kept_routes", "s3_board", "slots", "only_file", "only_edits", "record"}."""
    t_stage = time.time()
    limit = STAGE_LIMIT_S if stage_limit_s is None else float(stage_limit_s)
    deadline_stage = t_stage + limit
    board = os.path.abspath(board_file or os.path.join(workdir, "board.pcbr"))
    out = os.path.abspath(out_dir or os.path.join(workdir, STAGE_DIR))
    exe = os.path.abspath(exe) if exe else None
    os.makedirs(out, exist_ok=True)
    logp = os.path.join(out, "s1e.log")

    def say(s):
        with open(logp, "a", encoding="utf-8") as f:
            f.write(s + "\n")
        if log:
            log(s)
    scan = scan_board(board)
    h_base = scan["hash"]
    name = os.path.basename(os.path.normpath(workdir))
    in_dir = os.path.join(out, "in", name)        # the planner's board dir: board.pcbr and nothing else
    os.makedirs(in_dir, exist_ok=True)
    shutil.copyfile(planner_board or board, os.path.join(in_dir, "board.pcbr"))
    base_env = os.environ if env is None else env
    cenv = child_env(exe, base=base_env)
    removed = sorted(k for k in base_env if k not in cenv)
    if dest:
        cenv = dest_env(cenv, dest)
    c = {"py": python or sys.executable, "exe": exe, "env": cenv, "in_dir": in_dir, "board": board, "h_base": h_base,
         "scan": scan, "cache_pkl": None, "children": [] if children is None else children}
    if see:   # SEE: the stage directory (the --pre leak rule) and whether the planner's board is the real board
        c.update(out=out, planner_real=planner_board is None)
    kl_on = bool(keeplast and see and planner_board is None)   # KEEPLAST needs SEE's one realisation on the real board
    if kl_on:
        c["keeplast"] = True
        kl_load0 = _load1()
    urec = None
    lst, err_u = None, None
    if units_mode:   # PCBR_S1E_UNITS=planner: the planner's own array list on its board dir
        c["scan_in_hash"] = pcbr_io.fnv1a64_file(os.path.join(in_dir, "board.pcbr"))
        lst, dt_u, err_u = planner_arrays(c, out, deadline_stage)
        regs = [u["ref"] for u in array_units(scan)]
        urec = {"mode": units_mode, "ok": lst is not None, "error": err_u, "seconds": round(dt_u, 2), "regions": regs}
        if lst is not None:
            pl = [a["ref"] for a in lst["arrays"]]
            units = array_units(scan, planner=pl)
            urec.update(planner=pl, added=[u["ref"] for u in units if u["rid"] is None],
                        region_only=[r for r in regs if r not in pl], rejected=lst["rejected"])
        else:
            units = array_units(scan)
        say("UNITS %s: %s; planner %s, S0 regions %s, added %s%s (%.1fs)" % (
            units_mode, "ok" if urec["ok"] else "step failed (%s), S0's regions" % err_u, urec.get("planner", "-"), regs,
            urec.get("added", []), (", region only %s" % urec["region_only"]) if urec.get("region_only") else "", dt_u))
    else:
        units = array_units(scan)
    if arrays:
        units = [u for u in units if u["ref"] in set(arrays)]
    rrec = None
    if robust:   # PCBR_ARRAYS_ROBUST: the arrays as before first, the robust-only ones after them; their stage limit
        rrec = {"step": "units" if units_mode else "own"}
        if units_mode:   # UNITS: the step's list is the units' own
            rlst, err_r = lst, err_u
        else:            # S0's regions: the step for its robust_only marks only (the units stay S0's)
            c["scan_in_hash"] = pcbr_io.fnv1a64_file(os.path.join(in_dir, "board.pcbr"))
            rlst, dt_r, err_r = planner_arrays(c, out, deadline_stage)
            rrec["seconds"] = round(dt_r, 2)
        if rlst is not None and rlst.get("robust") is not True:
            rlst, err_r = None, "arrays.json has no \"robust\": true (PCBR_ARRAYS_ROBUST did not reach the step)"
        ro = []
        if rlst is not None:
            units, ro = robust_order(units, rlst)
        ro_run = [r for r in ro if "," not in r]   # a ref with a comma is never run (reason "ref")
        if stage_limit_s is not None:
            why = "given (stage_limit_s %g s)" % limit
        elif rlst is None:
            why = "unknown: the arrays step failed (%s)" % err_r
        elif ro_run:
            limit, why = ROBUST_STAGE_LIMIT_S, "robust-only arrays: " + ",".join(ro_run)
        else:
            why = "none"
        deadline_stage = t_stage + limit
        rrec.update(ok=rlst is not None, error=err_r, robust_only=ro, order=[u["ref"] for u in units],
                    stage_limit_s=limit, limit_why=why)
        say("ROBUST: %s; robust-only %s (after the others); order %s; stage limit %.0f s (%s)" % (
            "ok" if rrec["ok"] else "the arrays step failed (%s), the order as before" % err_r, ro or "none",
            rrec["order"], limit, why))
    if own:   # PCBR_S1E_OWNPWR: B runs need room (ruling 1: the backstop raised inside the hour budget)
        limit += OWN_EXTRA_S
        deadline_stage = t_stage + limit
        say("OWNPWR: stage limit %.0f s (+%.0f)" % (limit, OWN_EXTRA_S))
    copper = pcbr_io.read_routes(pre) if pre else empty_routes()
    copper = merge_routes([copper], "pre")
    pre_mod = copper          # PCBR_S1E_OWNPWR: the plane copper as B arrays leave it (the same object until one wins)
    own_changed = False
    own_rows = []
    base_cache = {}
    kept_items = empty_routes()
    kept_items["stage"] = "escape"
    kept = []
    rows = []
    wall_from = None   # the first array of the board with a wall stop (code check 甲-1)
    dest_hand = []     # PCBR_S1E_DEST: (row, slots, routes) of every array that handed something over, in order
    kl_from = None     # PCBR_S1E_KEEPLAST: the first cut-kept array of the board
    say("ESCFIRST %s board %s hash %s arrays %d backstop %.0fs exe %s" % (name, board, h_base, len(units), limit, exe))
    for k, u in enumerate(units):
        ref = u["ref"]
        dl = deadline_stage if ARRAY_BACKSTOP_S is None else min(deadline_stage, time.time() + ARRAY_BACKSTOP_S)
        if dl - time.time() < MIN_START_S or "," in ref:
            row = {"ref": ref, "rid": u["rid"], "pads": u["pads"], "kept": False, "sigma": None, "new_viol": None,
                   "plan_s": 0.0, "realise_s": 0.0, "check_s": 0.0, "seconds": 0.0, "wall_stops": 0, "wall_rounds": [],
                   "wall_realise": 0, "backstop_s": round(dl - time.time(), 1)}
            if "," in ref:
                row.update(reasons=["ref"], time_cut=None)
            else:
                row.update(reasons=["time-cut"], time_cut="not started: %.1f s of stage room left" % (dl - time.time()))
                # the copper so far, for the alone-rerun control (control_rerun reads <array dir>\pre.routes)
                ad = os.path.join(out, "a%02d_%s" % (k, "".join(ch if ch.isalnum() else "_" for ch in ref)))
                os.makedirs(ad, exist_ok=True)
                _write_pre(os.path.join(ad, "pre.routes"), copper, h_base)
            if kl_on:
                row["kl"] = kl_not_started()
                if kl_from is not None:
                    row["kl_after"] = kl_from
            rows.append(row)
            say("  %s: not started (%s)" % (ref, row["reasons"][0]))
            continue
        ad = os.path.join(out, "a%02d_%s" % (k, "".join(ch if ch.isalnum() else "_" for ch in ref)))
        kw1 = dict(keep_served=keep_served, **({"see": True} if see else {}), **({"ball": True} if ball else {}),
                   **({"dest": dest} if dest else {}), **({"keeplast": True} if kl_on else {}))
        row, new, ho, union = _one_array(u, ad, c, copper, base_cache, len(kept), dl, **kw1)
        srv = c.pop("served", None)
        bl = c.pop("ball", None) if ball else None
        new_pre = None
        if own:
            (row, new, ho, union, srv, bl), orec, new_pre = _own_try(
                u, k, ad, c, pre_mod, kept_items, base_cache, dl, (row, new, ho, union, srv, bl), kw1)
            row["own"] = orec
            own_rows.append(dict(orec, ref=ref))
            if orec.get("tried"):
                say("  %s: OWNPWR %s (stripped %s tracks/vias; A slots %s sigma %s, B slots %s sigma %s%s)" % (
                    ref, "B WINS" if orec.get("won") else "A stands", orec.get("stripped"), orec.get("slots_a"),
                    orec["a"]["sigma"], orec.get("slots_b"), orec["b"]["sigma"],
                    ("; groups %d, restored %d, lost %d" % (orec["groups"], orec["restored"], orec["lost"]))
                    if "groups" in orec else ""))
        if bl is not None and row.get("served_only"):
            row.update(served_only=False, served_in_ball=True)   # BALL carries G's served balls with the escapes
        if wall_from is not None:
            # after a wall stop on this board: this array ran against a board state the clock touched (code check
            # 甲-1, path 3: a kept array's copper is input to every later array's plan, realisation and check)
            _mark(row, "after the wall stop in %s on this board" % wall_from, "wall")
            row["wall_after"] = wall_from
        elif row["wall_stops"]:
            wall_from = ref
        rows.append(row)
        say("  %s: plan %.1fs realise %.1fs check %.1fs, sigma %s (planner %s), new viol %s, slots %d, served %d%s%s -> %s"
            % (ref, row["plan_s"], row["realise_s"], row["check_s"], row["sigma"], row["sigma_planner"],
               row["new_viol"], row["slots"], row["served"],
               (", SEE: realised by the %s, %d standing vias reused (%d ok), %d of their %d balls served" % (
                   row.get("realised_by", "-"), row.get("pre_vias", 0), row.get("pre_vias_ok", 0),
                   row.get("pre_served", 0), row.get("pre_balls", 0))) if see else "",
               (", TIME CUT: " + row["time_cut"]) if row["time_cut"] else "",
               "KEPT" if row["kept"] else "fallback %s" % ",".join(row["reasons"])))
        if row["kept"]:
            copper = union
            kept_items["tracks"].extend(new["tracks"])
            kept_items["vias"].extend(new["vias"])
            kept.append({"ref": ref, "slots": ho["slots"], "served": ho["served"], "noesc": ho["noesc"],
                         "array_lines": ho["array"]})
            if dest:
                dest_hand.append((row, ho["slots"], new))
        elif bl is not None:    # PCBR_S1E_BALL: the realised signal escapes (+ G's served balls), failed balls pins
            if dest:
                dest_hand.append((row, bl["slots"], bl["routes"]))
            copper = bl["union"]
            kept_items["tracks"].extend(bl["routes"]["tracks"])
            kept_items["vias"].extend(bl["routes"]["vias"])
            kept.append({"ref": ref, "slots": bl["slots"], "served": bl["served"], "noesc": ho["noesc"],
                         "array_lines": ho["array"]})
            say("  %s: BALL: %d escapes handed over, %d failed balls stay pins, %d served balls, %d tracks, %d vias "
                "(%s; %d signal nets with no slot left out, %d zone-net slots left out)" % (
                    ref, len(bl["slots"]), row["sigma"], len(bl["served"]), len(bl["routes"]["tracks"]),
                    len(bl["routes"]["vias"]), row["ball_check"], row["ball_left_nets"], row["ball_zone_slots"]))
        elif srv is not None:   # PCBR_S1E_SERVED: the plane service alone (its own clean check), no slots
            if dest:
                dest_hand.append((row, [], srv["routes"]))
            copper = srv["union"]
            kept_items["tracks"].extend(srv["routes"]["tracks"])
            kept_items["vias"].extend(srv["routes"]["vias"])
            kept.append({"ref": ref, "slots": [], "served": srv["balls"], "noesc": [], "array_lines": ho["array"]})
            say("  %s: SERVED ONLY: %d power balls, %d tracks, %d vias handed over" % (
                ref, len(srv["balls"]), len(srv["routes"]["tracks"]), len(srv["routes"]["vias"])))
        if new_pre is not None:
            # PCBR_S1E_OWNPWR: B stood: the plane copper loses what B took out and did not give back; the copper so far
            # is (that plane copper + every kept item), the order the stage keeps without OWNPWR
            pre_mod, own_changed = new_pre, True
        if own_changed:
            copper = merge_routes([pre_mod, kept_items], "pre")
        if row.get("vip_nofit") is not None:
            # VIPNOFIT: the in-pad vias that joined the hand-over (kept array, BALL or SERVED items)
            hv_ = new["vias"] if row["kept"] else (bl["routes"]["vias"] if bl is not None else
                                                     (srv["routes"]["vias"] if srv is not None else []))
            row["vip_nofit"]["kept"] = vip_count(c, hv_)
            say("  %s: VIPNOFIT in-pad vias planned %d, realised %d, kept %d" % (
                ref, row["vip_nofit"]["planned"], row["vip_nofit"]["realised"], row["vip_nofit"]["kept"]))
        if kl_on:
            # PCBR_S1E_KEEPLAST: what joined the hand-over, and the rows after a round the clock chose
            if kept and kept[-1]["ref"] == ref:
                row["kl"]["handed"] = {"slots": len(kept[-1]["slots"]), "served": len(kept[-1]["served"])}
            if kl_from is not None:
                row["kl_after"] = kl_from
            elif row["kl"]["keep_why"] == "cut-kept":
                kl_from = ref
            say("  %s: KEEPLAST %s (stop %s), rounds started %d / finished %d / handed %s%s%s; child room %.1fs, "
                "post %.1fs%s; handed %d slots, %d served%s" % (
                    ref, row["kl"]["keep_why"], row["kl"]["stop"], row["kl"]["rounds_started"],
                    row["kl"]["rounds_finished"], row["kl"]["round_handed"],
                    (", killed in round %d (%s)" % (row["kl"]["killed_in"]["round"], row["kl"]["killed_in"]["phase"]))
                    if row["kl"]["killed_in"] else "",
                    (", round %d skipped" % row["kl"]["skipped"]["round"]) if row["kl"]["skipped"] else "",
                    row["kl"]["child_room_s"], row["kl"]["post_s"],
                    (", kill %.1fs" % row["kl"]["kill_s"]) if row["kl"]["kill_s"] is not None else "",
                    row["kl"]["handed"]["slots"], row["kl"]["handed"]["served"],
                    ("; " + row["kl"]["error"]) if row["kl"]["error"] else ""))
    res = {"kept_routes": None, "s3_board": None, "slots": None, "only_file": None,
           "only_edits": {"replace": [], "drop": []}, "record": None}
    if own_changed and kept:
        res["pre_own"] = _write_pre(os.path.join(out, "pre_own.routes"), pre_mod, h_base)
    hand = {"stats": {}}
    inv = None
    if kept:
        kr = os.path.join(out, "escapes_kept.routes")
        pcbr_io.write_routes(kr, kept_items, h_base)
        res["kept_routes"] = kr
        only_d = read_only(only) if only else None
        hand = slots_as_pins(board, kept, out, only=only_d, scan=scan, **({"planetgt": True} if planetgt else {}))
        res.update({"s3_board": hand["s3_board"], "slots": hand["slots"], "only_file": hand["only_file"],
                    "only_edits": hand["edits"]})
        if only and hand["only_file"]:
            # 丙-D6 / 丙-E1 / 丙-F1: the step-2 (S1p) list was edited; its anchor invariant again, net by net of the
            # step-2 list, on each line as edited (a line the edits leave with one pad is deleted from S3's list); a
            # violating net gets its step-2 line back (its edits reverted), then the invariant must hold on the final list
            pj_path = planes or os.path.join(os.path.dirname(os.path.abspath(only)), PLANES_JSON)
            inv, applied, reverted = invariant_restore(board, only_d, hand["edits"], pj_path)
            inv["planes_json"] = pj_path
            if inv["action"] == "restored":
                new, st = apply_only_edits(only_d, applied)
                st.update({k: hand["stats"][k] for k in ("slots", "served_dropped", "served_kept_as_pins")},
                          pins_before=sum(len(v) for v in only_d.values()), pins_after=sum(len(v) for v in new.values()),
                          restored_nets=len(inv["restored"]), reverted_replaced=len(reverted["replace"]),
                          reverted_dropped=len(reverted["drop"]))
                if applied["replace"] or applied["drop"]:
                    write_only(hand["only_file"], new, "ESCFIRST: %d slots, %d plane balls dropped; %d net(s) restored "
                               "to the step-2 line" % (st["replaced"], st["dropped"], len(inv["restored"])))
                else:   # every edit reverted: S3 reads the step-2 list itself (s3_args keeps base_env's PCBR_ONLY)
                    os.remove(hand["only_file"])
                    hand["only_file"] = None
                hand.update(only=new, edits=applied, stats=st)
                res.update(only_file=hand["only_file"], only_edits=applied, only_edits_reverted=reverted)
            say("  invariant (丙-D6 / 丙-F1) on the ONLY list: %s" % (
                ("%d zone nets, %d violating (%s), action %s%s" % (
                    inv["zone_nets"], len(inv["violations"]),
                    ", ".join("%s %s" % (v["name"], v["case"]) for v in inv["violations"][:10]), inv["action"],
                    (", " + inv["fallback_case"]) if inv["fallback_case"] else "")) if inv["checked"]
                else "not checked, " + inv["error"]))
    own_add = None
    if own and own_changed and kept and only and not (inv and inv["action"] == "fallback"):
        # PCBR_S1E_OWNPWR: the pads the B arrays' dropped plane groups served (balls, and the capacitors under the
        # array) that the final copper leaves unserved go on S3's list: S3 joins them to their plane (PLANETGT) in the
        # same negotiation as the escapes, instead of their staying unconnected
        dp = set()
        for r_ in own_rows:
            if r_.get("won"):
                dp.update(r_.get("dropped_pads") or [])
        lost_p = own_unserved(scan, dp, copper)
        own_add = {"dropped_pads": len(dp), "unserved": len(lost_p)}
        if lost_p:
            base_m = hand.get("only") if hand.get("only") is not None else read_only(only)
            pj_path = planes or os.path.join(os.path.dirname(os.path.abspath(only)), PLANES_JSON)
            try:
                anchors = own_anchor(board, pj_path, {scan["pads"][p]["net"] for p in lost_p})
            except (OSError, ValueError, KeyError) as e:
                anchors = {}
                own_add["anchor_error"] = repr(e)
            new_m, st_ = own_add_lost(base_m, lost_p, scan, anchors)
            own_add.update(st_)
            if st_["added"]:
                p_only = hand.get("only_file") or os.path.join(out, "s3.only.txt")
                write_only(p_only, new_m, "ESCFIRST + OWNPWR: %d unserved plane pads listed for S3" % st_["added"])
                hand.update(only=new_m, only_file=p_only)
                res["only_file"] = p_only
        say("OWNPWR: %d pads under dropped plane groups, %d unserved by the final copper; %s" % (
            own_add["dropped_pads"], own_add["unserved"],
            ", ".join("%s %s" % kv for kv in own_add.items() if kv[0] not in ("dropped_pads", "unserved"))))
    cuts = [r["ref"] for r in rows if r.get("time_cut")]
    rec = {"switch": "PCBR_S1E", "board": name, "base_hash": h_base, "s3_hash": hand.get("s3_hash"),
           "stage_backstop_s": limit, "array_backstop_s": ARRAY_BACKSTOP_S, "esc_time_limit_s": ESC_TIME_LIMIT_S,
           "plan_rounds": PLAN_ROUNDS, "arrays": len(units), "tried": sum(1 for r in rows if r["plan_s"] > 0),
           "kept": sum(1 for r in rows if r["kept"]), "fell_back": sum(1 for r in rows if not r["kept"]),
           "time_cuts": len(cuts), "time_cut_arrays": cuts,
           "wall_stops": sum(r.get("wall_stops", 0) for r in rows),
           "wall_stop_arrays": [r["ref"] for r in rows if r.get("wall_stops")],
           "seconds": round(time.time() - t_stage, 2), "per_array": rows, "hand_over": hand.get("stats", {}),
           "invariant": inv, "restored": (inv or {}).get("restored") if (inv or {}).get("action") == "restored" else [],
           "invariant_restored": len(inv["restored"]) if (inv or {}).get("action") == "restored" else 0,
           "env_removed": removed, "children": c["children"]}
    if planner_board:
        rec["planner_board"] = {"file": os.path.basename(planner_board), "hash": pcbr_io.fnv1a64_file(planner_board)}
    if urec is not None:
        rec["units"] = urec
    if rrec is not None:   # PCBR_ARRAYS_ROBUST: the order, the robust-only units, the stage limit in force and why
        rec["robust"] = rrec
    if keep_served:
        rec["served_only"] = sum(1 for r in rows if r.get("served_only"))
        rec["served_only_balls"] = sum(r.get("served_kept", 0) for r in rows if r.get("served_only"))
    if see:
        rec["see"] = True
        rec["realised_by_planner"] = sum(1 for r in rows if r.get("realised_by") == "planner")
        for k_ in ("pre_vias", "pre_vias_ok", "pre_balls", "pre_served"):
            rec[k_] = sum(r.get(k_, 0) for r in rows)
    if ball:
        bk = [r for r in rows if r.get("ball_kept")]
        rec.update(ball=True, ball_arrays=len(bk), ball_slots=sum(r["ball_slots"] for r in bk),
                   ball_served=sum(r["ball_served"] for r in bk), ball_failed=sum(r["ball_failed"] or 0 for r in bk),
                   ball_withdrawn=[r["ref"] for r in rows if r.get("ball_check") and not r.get("ball_kept")])
    if planetgt:
        rec["planetgt"] = True
    if own:
        won = [r for r in own_rows if r.get("won")]
        rec["own"] = {"extra_s": OWN_EXTRA_S, "tried": sum(1 for r in own_rows if r.get("tried")), "won": len(won),
                      "won_arrays": [r["ref"] for r in won],
                      "slots_gained": sum(r["slots_b"] - r["slots_a"] for r in won),
                      "groups": sum(r.get("groups", 0) for r in won), "restored": sum(r.get("restored", 0) for r in won),
                      "dropped": sum(r.get("dropped", 0) for r in won), "lost": sum(r.get("lost", 0) for r in won),
                      "pre_own": bool(res.get("pre_own")), "add": own_add,
                      "why": {r["ref"]: r.get("why") for r in own_rows}}
        say("OWNPWR: %d arrays tried, %d won (%s), %d slots gained, %d groups restored, %d dropped, %d balls lost" % (
            rec["own"]["tried"], rec["own"]["won"], ",".join(rec["own"]["won_arrays"]) or "-",
            rec["own"]["slots_gained"], rec["own"]["restored"], rec["own"]["dropped"], rec["own"]["lost"]))
    if scan.get("vipin"):
        # VIPNOFIT (a board with VIPIN records only): the listed arrays' in-pad vias, planned / realised / kept, and the
        # kept escapes' vias centred on a listed ball by geometry (vias_kept)
        vr = [r["vip_nofit"] for r in rows if r.get("vip_nofit") is not None]
        rec["vip_nofit"] = {"arrays": len(vr), "planned": sum(v["planned"] for v in vr),
                            "realised": sum(v["realised"] for v in vr), "kept": sum(v["kept"] for v in vr),
                            "vias_kept": vip_count(c, kept_items["vias"]), "records": len(scan["vipin"])}
        say("VIPNOFIT: %d listed arrays; in-pad vias planned %d, realised %d, kept %d (kept copper by geometry %d)" % (
            len(vr), rec["vip_nofit"]["planned"], rec["vip_nofit"]["realised"], rec["vip_nofit"]["kept"],
            rec["vip_nofit"]["vias_kept"]))
    if dest:
        cut_l, checked, handed = dest_corridor_audit(dest_hand)
        dr = [r["dest"] for r in rows if r.get("dest")]
        why, split = Counter(), {}
        for d_ in dr:
            why.update(d_.get("ring_why") or {})
            for k_, v_ in (d_.get("split") or {}).items():
                s_ = split.setdefault(k_, [0, 0, 0])
                for i_, n_ in enumerate(v_):
                    s_[i_] += n_
        rec["dest"] = dict({k_: sum(d_.get(k_) or 0 for d_ in dr) for k_ in DEST_SUM_KEYS},
                           parts=dest["parts"], tune=dict(dest["tune"]),
                           constants=next((d_["constants"] for d_ in dr if d_.get("constants")), None),
                           arrays_realised=len(dr), ring_why=dict(sorted(why.items())), split=dict(sorted(split.items())),
                           handed=handed, corridor_checked=checked, corridor_cut_later=cut_l)
        say("DEST %s: %d arrays realised with a zone; ends zone1 %d, zone2 %d, ring %d (%s); side on %d, off %d, none %d; "
            "audit cut %d; handed over %s; corridors cut later %d of %d" % (
                dest["parts"], len(dr), rec["dest"]["zone_ends"], rec["dest"]["zone2_ends"], rec["dest"]["legacy_ends"],
                ", ".join("%s %d" % kv for kv in sorted(why.items())) or "-", rec["dest"]["side_on"],
                rec["dest"]["side_off"], rec["dest"]["side_none"], rec["dest"]["audit_cut"], handed, cut_l, checked))
    if kl_on:
        ck = [r["ref"] for r in rows if (r.get("kl") or {}).get("keep_why") == "cut-kept"]
        rec.update(keeplast=True, kl_reserve_s=KL_RESERVE_S, kl_reserve_frac=KL_RESERVE_FRAC, cut_kept=len(ck),
                   cut_kept_arrays=ck, kl_load={"start": kl_load0, "end": _load1()})
        say("KEEPLAST: %d cut-kept arrays %s" % (len(ck), ",".join(ck) or "-"))
    res["record"] = rec
    with open(os.path.join(out, "escfirst.json"), "w", encoding="utf-8") as f:
        json.dump(dict(res, record=rec), f, indent=1)
    say("ESCFIRST done: %d arrays, %d kept, %d fell back, %d time cuts (%d wall stops), %.1fs" % (
        rec["arrays"], rec["kept"], rec["fell_back"], len(cuts), rec["wall_stops"], rec["seconds"]))
    return res


def control_rerun(workdir, ref, exe=None, out_dir=None, backstop_s=CONTROL_BACKSTOP_S, env=None, python=None):
    """Ruling 1's alone-rerun control of a time-cut array (diagnostic only; the row is read as it is): the array
    again, alone, from the same copper so far (its saved pre.routes), with a backstop of `backstop_s`, into
    <stage>\\control_<ref>. Nothing the stage handed over is changed. Returns {"ref", "kept", "reasons", ...}."""
    stage = os.path.abspath(out_dir or os.path.join(workdir, STAGE_DIR))
    with open(os.path.join(stage, "escfirst.json"), encoding="utf-8") as f:
        rec = json.load(f)["record"]
    row0 = next(r for r in rec["per_array"] if r["ref"] == ref)
    in_dir = os.path.join(stage, "in", rec["board"])
    board = os.path.join(in_dir, "board.pcbr")
    scan = scan_board(board)
    k = [r["ref"] for r in rec["per_array"]].index(ref)
    ad0 = os.path.join(stage, "a%02d_%s" % (k, "".join(ch if ch.isalnum() else "_" for ch in ref)))
    pre_p = os.path.join(ad0, "pre.routes")
    copper = merge_routes([pcbr_io.read_routes(pre_p) if os.path.exists(pre_p) else empty_routes()], "pre")
    base_env = os.environ if env is None else env
    exe = os.path.abspath(exe) if exe else None
    c = {"py": python or sys.executable, "exe": exe, "env": child_env(exe, base=base_env), "in_dir": in_dir,
         "board": board, "h_base": scan["hash"], "scan": scan, "cache_pkl": None, "children": []}
    u = next((x for x in array_units(scan) if x["ref"] == ref), None)
    if u is None and rec.get("units"):   # PCBR_S1E_UNITS=planner: an array with no S0 region, as the stage's row has it
        u = {"ref": ref, "rid": row0.get("rid"), "fids": [], "pads": row0["pads"]}
    ad = os.path.join(stage, "control_%s" % "".join(ch if ch.isalnum() else "_" for ch in ref))
    shutil.rmtree(ad, ignore_errors=True)
    row, _, _, _ = _one_array(u, ad, c, copper, {}, 0, time.time() + backstop_s)
    row["control_of"] = {"kept": row0["kept"], "reasons": row0["reasons"], "time_cut": row0.get("time_cut")}
    row["pre_items"] = len(copper["tracks"]) + len(copper["vias"])
    row["children"] = c["children"]
    with open(os.path.join(ad, "control.json"), "w", encoding="utf-8") as f:
        json.dump(row, f, indent=1)
    return row


# ------------------------------------------------------------------------------------------------ pipeline API

def triggers(board_file, tier, units_mode=None):
    """(run the stage?, record for pipeline.json meta["s1e"]). Called only with PCBR_S1E=1. The hard tier is the tier
    pipeline's _board_tier computed (the same single definition s1_chain.is_hard_tier reads).
    units_mode (PCBR_S1E_UNITS=planner; None = as before): the stage runs on every hard-tier board (its units come from
    the planner's own list, which may have arrays S0 wrote no region for); the record gets units."""
    hard = tier == "hard"
    n = None
    if hard:
        n = 0
        with open(board_file, "rb") as f:
            for ln in f:
                if ln.startswith(b"REGION "):
                    t = ln.split()
                    if len(t) >= 5 and t[4].startswith(b"array:"):
                        n += 1
    info = {"hard": hard, "array_regions": n}
    info["run"] = bool(hard and n)
    if units_mode:
        info["units"] = units_mode
        info["run"] = hard
    return info["run"], info


def _stage_json(wd):
    p = os.path.join(wd, STAGE_DIR, "escfirst.json")
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return json.load(f)


def outputs(wd):
    """The stage's output files (fresh() in pipeline.py): escfirst.json, plus what it handed over."""
    j = _stage_json(wd)
    outs = [os.path.join(wd, STAGE_DIR, "escfirst.json")]
    if j:
        outs += [v for k, v in sorted((j.get("files") or {}).items()) if v]
    return outs


def run_stage(wd, board_file, pcbr, env, pre=None, only=None, limit=None, planes=None, planner_board=None,
              keep_served=False, see=False, ball=False, planetgt=False, dest=None, keeplast=False, units_mode=None,
              robust=False, own=False):
    """pipeline.py's S1e: run_escfirst into <wd>\\s1e (cleared first), then the --pre file for S3 (pre_s3.routes =
    `pre` + the kept escapes; with own (PCBR_S1E_OWNPWR) and a B array that stood, pre_own.routes instead of `pre`:
    the plane copper without what B took out; files gets pre_own, the record copies `own`). Returns the stage record: ok, s, fallback (None, or why the board goes on without
    ESCFIRST), kept, arrays, tried, fell_back, time_cuts, per_array (short), hand_over, files.
    丙-F1: a zone net that violates the step-2 list's anchor invariant gets its step-2 line back, every other edit and
    the hand-over stay (record `restored`, `invariant_restored`; escfirst.json only_edits = the edits applied,
    only_edits_reverted = the reverted ones). 丙-D6: when the invariant still does not hold after that, or cannot be
    established (no readable planes.json, a check error), the whole
    board falls back: nothing is handed over (kept 0, every file None, the hand-over files removed; kept_by_arrays
    says how many arrays the keep rule kept, each of them now kept false with reason "invariant" and kept_by_rule,
    fell_back counts every array not kept, hand_over = {"applied": false, "withdrawn": <stats>}), fallback
    "invariant: ...", fallback_reason "invariant"; S3 then gets the step-2 list unchanged (pipeline.py: s3_args only
    after ok and kept). planner_board: PAIRFIRST's copy for the planner (run_escfirst), None as before.
    keep_served (rung G, PCBR_S1E_SERVED=1): run_escfirst's plane-service-only arrays; pre_s3.routes is written when
    an array was kept or served only (pipeline.py: s3_args after ok and kept or served_only); the record copies
    served_only and served_only_balls (0 after an invariant fallback, the count kept as served_only_withdrawn).
    see (rung H switch 1, PCBR_S1E_SEE=1): run_escfirst's see; the record copies see, realised_by_planner and the
    PREVIA sums, and per array realised_by and the PREVIA counts.
    ball (rung H switch 2, PCBR_S1E_BALL=1): run_escfirst's ball; pre_s3.routes is written also when ball_arrays > 0
    (pipeline.py: s3_args after ok and kept, served_only or ball_arrays); the record copies ball, ball_arrays,
    ball_slots, ball_served, ball_failed, ball_withdrawn, and per array ball_kept and the ball_* counts. After an
    invariant fallback the BALL arrays hand nothing over either: ball_kept false with reason invariant (ball_by_rule),
    ball_arrays / ball_slots / ball_served 0, the count kept as ball_arrays_withdrawn.
    planetgt (rung H, PCBR_S3_PLANETGT=1, P9): run_escfirst's planetgt (no served ball dropped from ONLY); the record
    copies planetgt.
    dest (rung H, PCBR_S1E_DEST=1, dest_config's dict): run_escfirst's dest; the record copies `dest` (sums, parts,
    tune, constants, handed, corridor_checked, corridor_cut_later) and per array `dest` without its ends and plan.
    keeplast (rung H, PCBR_S1E_KEEPLAST=1): run_escfirst's keeplast; the record copies keeplast, kl_reserve_s,
    kl_reserve_frac, cut_kept, cut_kept_arrays, kl_load, and per array `kl` and `kl_after`. After an invariant fallback
    every row's kl.handed is 0 (the count kept as handed_before) with withdrawn true.
    units_mode (rung H, PCBR_S1E_UNITS=planner): run_escfirst's units_mode; the record copies `units` and per array rid.
    robust (rung H, PCBR_ARRAYS_ROBUST=1): run_escfirst's robust; the record copies `robust`, its stage_backstop_s is the
    limit in force, and per array backstop_s (the stage room the array started with)."""
    t0 = time.time()
    d = os.path.join(wd, STAGE_DIR)
    shutil.rmtree(d, ignore_errors=True)
    rec = {"ok": False, "fallback": None, "stage_backstop_s": STAGE_LIMIT_S if limit is None else limit}
    kids = []   # P14: every child's argv and env key names, kept on a stage error too
    try:
        res = run_escfirst(wd, board_file=board_file, pre=pre, only=only, exe=pcbr, out_dir=d, stage_limit_s=limit,
                           env=env, children=kids, planes=planes, planner_board=planner_board,
                           **({"keep_served": True} if keep_served else {}), **({"see": True} if see else {}),
                           **({"ball": True} if ball else {}), **({"planetgt": True} if planetgt else {}),
                           **({"dest": dest} if dest else {}), **({"keeplast": True} if keeplast else {}),
                           **({"units_mode": units_mode} if units_mode else {}), **({"robust": True} if robust else {}),
                           **({"own": True} if own else {}))
        r = res["record"]
        inv = r.get("invariant")
        inv_bad = bool(inv) and inv["action"] == "fallback"   # 丙-F1: a per-net restore that holds is no fallback
        files = {"kept_routes": res["kept_routes"], "s3_board": res["s3_board"], "slots": res["slots"],
                 "only_file": res["only_file"], "pre_s3": None}
        if own:
            files["pre_own"] = res.get("pre_own")
        if inv_bad:   # 丙-D6: nothing handed over; S3 gets the step-2 list unchanged
            for k_ in ("kept_routes", "s3_board", "slots", "only_file") + (("pre_own",) if own else ()):
                if files[k_] and os.path.exists(files[k_]):
                    os.remove(files[k_])
                files[k_] = None
            # 丙-F3: the top-level only_edits lists only the edits applied (none); the withdrawn ones are kept apart
            res = dict(res, kept_routes=None, s3_board=None, slots=None, only_file=None,
                       only_edits={"replace": [], "drop": []}, only_edits_withdrawn=res["only_edits"])
            # 丙-E2: the record describes no hand-over: every array the keep rule kept is not kept (reason invariant,
            # kept_by_rule), fell_back counts every array not kept (so kept + fell_back = arrays, as always), and the
            # hand-over stats are kept only as withdrawn (applied false)
            pa = [dict(a, kept=False, kept_by_rule=True, reasons=list(a.get("reasons") or []) + ["invariant"])
                  if a["kept"] else a for a in r["per_array"]]
            if "ball_arrays" in r:   # BALL: its arrays hand nothing over either
                pa = [dict(a, ball_kept=False, ball_by_rule=True, reasons=list(a.get("reasons") or []) + ["invariant"])
                      if a.get("ball_kept") else a for a in pa]
            if r.get("keeplast"):    # KEEPLAST: nothing joined the hand-over
                pa = [dict(a, kl=dict(a["kl"], handed_before=a["kl"]["handed"], handed={"slots": 0, "served": 0},
                                      withdrawn=True)) if a.get("kl") else a for a in pa]
            fv = inv.get("final_violations") or []
            r = dict(r, kept=0, kept_by_arrays=r["kept"], per_array=pa, fell_back=sum(1 for a in pa if not a["kept"]),
                     hand_over={"applied": False, "withdrawn": r.get("hand_over") or {}}, s3_hash=None,
                     restored=[], invariant_restored=0, fallback_reason="invariant",
                     fallback="invariant: %s" % (
                         ("%d zone net(s) still with no verified joined anchor after the per-net restore: %s"
                          % (len(fv), ", ".join("%s (%s)" % (v["name"], v["case"]) for v in fv[:10])))
                         if inv["fallback_case"] == "violated after the restore" else inv["fallback_case"]),
                     **({"served_only": 0, "served_only_balls": 0, "served_only_withdrawn": r["served_only"]}
                        if "served_only" in r else {}),
                     **({"ball_arrays": 0, "ball_slots": 0, "ball_served": 0, "ball_failed": 0,
                         "ball_arrays_withdrawn": r["ball_arrays"]} if "ball_arrays" in r else {}))
            if "vip_nofit" in r:   # VIPNOFIT: nothing handed over, so no in-pad via kept either
                r = dict(r, vip_nofit=dict(r["vip_nofit"], kept=0, vias_kept=0,
                                           kept_withdrawn=r["vip_nofit"]["kept"]))
        elif r["kept"] or r.get("served_only") or r.get("ball_arrays"):
            # PCBR_S1E_OWNPWR: the plane copper as the B arrays left it (pre_own), else `pre` as before
            files["pre_s3"] = merge_routes_files([files.get("pre_own") or pre, res["kept_routes"]],
                                                 os.path.join(d, "pre_s3.routes"), r["base_hash"], stage="pre")
        j = dict(res, record=r, files=files)
        with open(os.path.join(d, "escfirst.json"), "w", encoding="utf-8") as f:
            json.dump(j, f, indent=1)
        rec.update({k: r[k] for k in ("arrays", "tried", "kept", "fell_back", "time_cuts", "time_cut_arrays",
                                      "wall_stops", "wall_stop_arrays", "base_hash", "s3_hash", "hand_over")})
        if inv is not None:
            rec.update(invariant=inv, restored=r["restored"], invariant_restored=r["invariant_restored"])
        if inv_bad:
            rec.update({k: r[k] for k in ("kept_by_arrays", "fallback_reason", "fallback")})
        rec.update({k: r[k] for k in ("served_only", "served_only_balls", "served_only_withdrawn") if k in r})
        rec.update({k: r[k] for k in ("see", "realised_by_planner", "pre_vias", "pre_vias_ok", "pre_balls",
                                      "pre_served") if k in r})
        rec.update({k: r[k] for k in ("ball", "ball_arrays", "ball_slots", "ball_served", "ball_failed",
                                      "ball_withdrawn", "ball_arrays_withdrawn", "planetgt", "dest") if k in r})
        rec.update({k: r[k] for k in ("keeplast", "kl_reserve_s", "kl_reserve_frac", "cut_kept", "cut_kept_arrays",
                                      "kl_load", "vip_nofit", "own") if k in r})
        rec["per_array"] = [dict({k: a.get(k) for k in ("ref", "kept", "reasons", "time_cut", "sigma", "sigma_planner",
                                                        "new_viol", "slots", "served", "seconds", "wall_stops", "wall_rounds",
                                                        "wall_realise", "wall_after")},
                                 **({"kept_by_rule": True} if a.get("kept_by_rule") else {}),
                                 **{k: a[k] for k in ("served_only", "served_kept", "served_items", "served_new_viol",
                                                      "served_cut", "realised_by", "pre_vias", "pre_vias_ok",
                                                      "pre_balls", "pre_served", "served_in_ball", "ball_kept",
                                                      "ball_by_rule", "ball_slots", "ball_served", "ball_failed",
                                                      "ball_items", "ball_left_nets", "ball_left_items",
                                                      "ball_zone_slots", "ball_mixed_nets", "ball_check",
                                                      "ball_new_viol", "ball_cut") if k in a},
                                 **({"dest": {k: v for k, v in a["dest"].items() if k not in ("ends", "plan")}}
                                    if a.get("dest") else {}),
                                 **{k: a[k] for k in ("kl", "kl_after", "vip_nofit") if k in a},
                                 **({"own": {k: v for k, v in a["own"].items()
                                             if k not in ("restore", "lost_balls", "dropped_pads")}}
                                    if a.get("own") else {}),
                                 **({"rid": a.get("rid")} if "units" in r else {}),
                                 **({"backstop_s": a.get("backstop_s")} if "robust" in r else {}))
                            for a in r["per_array"]]
        if "units" in r:   # PCBR_S1E_UNITS=planner
            rec["units"] = r["units"]
        if "robust" in r:   # PCBR_ARRAYS_ROBUST: the order, the robust-only units, the limit in force and why
            rec["robust"] = r["robust"]
            rec["stage_backstop_s"] = r["stage_backstop_s"]
        rec["files"] = {k: (os.path.relpath(v, wd) if v else None) for k, v in files.items()}
        rec["ok"] = True
    except Exception as e:  # noqa: BLE001  (LeakError included: the board goes on without ESCFIRST)
        rec["fallback"] = "stage error: %r" % (e,)
        shutil.rmtree(d, ignore_errors=True)
    rec["children"] = kids
    rec["s"] = time.time() - t0
    return rec


def s3_args(wd, base_argv, base_env):
    """After a good stage that kept at least one array: (argv for every `pcbr detail` run, env to add, True when S3
    reads a copy). --pre = pre_s3.routes (the step-2 plane copper + the kept escapes); PCBR_ONLY = the stage's list
    when it made edits, else the step-2 list (base_env) or none."""
    j = _stage_json(wd)
    f = (j or {}).get("files") or {}
    if not j or not f.get("pre_s3"):
        return base_argv, base_env, False
    env = dict(base_env)
    if f.get("only_file"):
        env["PCBR_ONLY"] = f["only_file"]
    return ["--pre", f["pre_s3"]], env, bool(f.get("s3_board"))


def copy_for(wd, real):
    """The S3 copy of `real`: board.pcbr -> the stage's board_s3.pcbr; another board file (board_v.pcbr of the vcap
    rerun) -> <stem>_s3.pcbr made now from slots.json. Re-made whenever its base is not `real`'s current hash."""
    d = os.path.join(wd, STAGE_DIR)
    with open(os.path.join(d, "slots.json"), encoding="utf-8") as f:
        ss = json.load(f)
    outp = os.path.join(d, os.path.splitext(os.path.basename(real))[0] + "_s3.pcbr")
    if os.path.exists(outp):
        with open(outp, "rb") as f:
            tag = _copy_tag(f.read())
        if tag and tag["base"] == pcbr_io.fnv1a64_file(real):
            return outp
    make_s3_board(real, ss, outp)
    return outp


def open_slot_nets(wd, routes_path):
    """open_nets_with_escapes for the stage in <wd> (None when the stage handed nothing over)."""
    p = os.path.join(wd, STAGE_DIR, "slots.json")
    if not os.path.exists(p) or not os.path.exists(routes_path):
        return None
    return open_nets_with_escapes(routes_path, p)


# ------------------------------------------------------------------------------------------------ CLI

def main(argv):
    if len(argv) < 2:
        print(__doc__)
        return 2
    cmd, pos, opts = argv[1], [], {}
    i = 2
    while i < len(argv):
        if argv[i].startswith("--"):
            opts[argv[i][2:]] = argv[i + 1]
            i += 2
        else:
            pos.append(argv[i])
            i += 1
    if cmd == "run":
        r = run_escfirst(pos[0], board_file=opts.get("board"), pre=opts.get("pre"), only=opts.get("only"),
                         exe=opts.get("exe"), out_dir=opts.get("out"), stage_limit_s=opts.get("stage-limit"),
                         arrays=opts["arrays"].split(",") if "arrays" in opts else None, log=print,
                         units_mode=units_config({UNITS_ENV: opts.get("units", "")}),
                         robust=robust_config(os.environ))
        print(json.dumps({k: v for k, v in r.items() if k != "record"}, indent=1))
        return 0
    if cmd == "control":
        print(json.dumps(control_rerun(pos[0], opts["array"], exe=opts.get("exe"), out_dir=opts.get("out"),
                                       backstop_s=float(opts.get("backstop", CONTROL_BACKSTOP_S))), indent=1))
        return 0
    if cmd == "copy":
        with open(pos[1], encoding="utf-8") as f:
            ss = json.load(f)
        print(make_s3_board(pos[0], ss, pos[2]))
        return 0
    if cmd == "restore":
        print(restore_source(pos[0], pos[1], pos[2]))
        return 0
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
