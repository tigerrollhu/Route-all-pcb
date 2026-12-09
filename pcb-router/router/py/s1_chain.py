"""PLANEFIRST, stage S1p (PCBR_S1P=1, off by default): the plane planner before S3. Step 2 of the ladder
HARDTIER -> PLANEFIRST -> ESCFIRST (design\\NEXT_DIRECTION_MERGED_FABLE.md §3.2; findings §2c leak, §2d pre copper,
§2e no Rust change; director's rulings R4 and R7; build log design\\PLANEFIRST_BUILD_LOG.md).

Trigger (pipeline.run_board, the one guarded block between S0h and S3): PCBR_S1P=1, the board is in the hard tier
(is_hard_tier, the merge point with HARDTIER), and S0's own board.pcbr has at least one net of kind Z.

The stage:
- `plan_planes.py <wd> --out <wd>\\planes.routes --json <wd>\\planes.json --pcbr <pcbr>` in its own process, the planner
  as written (constants tl 10, tl_big 30, rounds 3; plan_planes.py:277), with PCBR_HUMAN_REF and PCBR_ESC_A17 removed
  from its environment and never --judge-dir (§2c). --json is the planner's default path; --pcbr is the pipeline's own
  binary, so the planner's `pcbr check` finds it on the box (plan_planes' default is `pcbr.exe`).
- Then `s3.only.txt` for `pcbr detail` (PCBR_ONLY, detail.rs read_only: `ONLY <net> <pid> ...`, at least two pads per
  line, the lines of one net merged; a net not listed is not routed):
  (1) one line for every non-zone net (kind S) with two or more pads: all its pads;
  (2) for each zone net, the planner's own planes.only.txt lines (plan_planes.py:2572-2599: far pads with their anchors,
      and zone nets with no plane);
  (3) for each zone net and each array (each of S0's `array:` REGIONs, and each of the planner's own arrays,
      planes.json `arrays` / `balls`: director 11-18), the net's pads inside that REGION / its balls of that array outside
      the REGIONs, plus one anchor: the net's planner-connected pad nearest to that array. Array balls stay S3's until
      step 3.
  (4) every other zone pad the planner neither joins nor lists (director 11-18): with the nearest planner-connected pad
      of its net. In (3) and (4) a net with no planner-connected pad goes to S3 whole, as (2) does for nets with no
      plane.
  "Joined" means verified only (director 11-18 14:1x, joined_pads): never a pad inside the planner's own (non-module)
  array boxes, where it verifies nothing; elsewhere not in its residual list. Anchors come only from that set.
  Invariant (director 11-18, cover_check, recomputed from planes.json and the written file): verified joined pads plus
  the pads in s3.only.txt cover every pad of every zone net, and every zone net in the file not listed whole has a
  verified joined pad on a signal-role layer among its listed pads (its anchors; fix check 乙-1, LADDER 丙-D5); else
  the file is refused and the board goes on as the switch-off arm.
- Every `pcbr detail` run of the board then gets `--pre planes.routes` and PCBR_ONLY=s3.only.txt (s3_args).
A failed or timed-out stage, a leak (planes.json `human` not None) or an ONLY file pcbr would reject leaves the board as
the switch-off arm (no --pre, no PCBR_ONLY); the stage record says why (`fallback`). The stage's wall seconds count in
the board's time; they are not on the deterministic clock (the planner has no work clock).

Imports nothing from groups_first.py (ruling R4). Off: pipeline.py does not import this module.

  venv python s1_chain.py only <wd>                 writes <wd>\\s3.only.txt from <wd>\\board.pcbr, planes.only.txt, planes.json
  venv python s1_chain.py stage <wd> --pcbr <pcbr>  the stage alone on a copy of an S0 work dir (timing step, leak test):
                                                    prints the S1p record; exit 0 when ok
  venv python s1_chain.py full-only <board.pcbr> <out.txt>   an ONLY file with every net, all pads (§2e identity run)
"""
import json
import math
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import pcbr_io  # noqa: E402

SWITCH = "PCBR_S1P"
PLANNER = os.path.join(HERE, "plan_planes.py")
# the stage's wall limit (s). Estimate (§3.2: the plan step took 49-583 s on HT-10, results\M3\TABLE.md:7-16, machine not
# named); a stage-only timing step on the box fixes it before row one.
S1P_LIMIT_S = 600.0
# removed from the planner's environment (§2c): the human reference and the escape planner's A17 caps
LEAK_ENV = ("PCBR_HUMAN_REF", "PCBR_ESC_A17")
# also removed, so the planner runs on its defaults FAR 0 / RESID_D0 1 (director 11-18 14:1x, code check 乙-2): with
# PCBR_PP_FAR_MM > 0 or PCBR_PP_RESID_D0=0 it leaves unconnected pads near plane copper out of its residual list
# (plan_planes.py:2569), and joined_pads reads that list as the planner's verification
PINNED_ENV = ("PCBR_PP_FAR_MM", "PCBR_PP_RESID_D0")
PRE = "planes.routes"
PLANNER_JSON = "planes.json"
PLANNER_ONLY = "planes.only.txt"   # plan_planes writes <out stem>.only.txt next to --out
ONLY = "s3.only.txt"
# planes.json pad_status values of a pad the planner joined to its plane (plan_planes.py:2660-2674); "milp_*" too
JOINED = ("root", "maze")


def switch_on():
    """PCBR_S1P=1 (stripped, as PCBR_HUMAN_REF); unset or any other value: off."""
    return os.environ.get(SWITCH, "").strip() == "1"


def _scan(board_file, kw, test):
    n = 0
    try:
        with open(board_file, encoding="ascii", errors="replace") as f:
            for line in f:
                if line.startswith(kw):
                    if test(line.split()):
                        n += 1
    except OSError:
        pass
    return n


def array_region_count(board_file):
    """`array:` REGIONs of a board.pcbr (REGION <rid> <mode> <layerset> <name>, FORMAT.md 1.5)."""
    return _scan(board_file, "REGION ", lambda t: len(t) >= 5 and t[4].startswith("array:"))


def zone_net_count(board_file):
    """NET records of kind Z (NET <nid> <name> <cid> <vcap> <kind>, FORMAT.md 1.6)."""
    return _scan(board_file, "NET ", lambda t: len(t) >= 6 and t[5] == "Z")


def is_hard_tier(board_file, n_pads, n_layers, tier):
    """MERGE POINT with HARDTIER (step 1, PCBR_TIER_HARD), resolved on branch `ladder`: `tier` is the tier pipeline's
    _board_tier (hardtier 5770828) computed for this board, so the hard tier has one definition only. The other
    arguments are kept so the call sites do not change. (On branch `planefirst` this was a stand-in that re-derived the
    hard tier from PCBR_TIER_HARD, today's tier, array: REGIONs and its own copy of the 1656-pad rule; that copy is
    removed here.)"""
    return tier == "hard"


def triggers(board_file, n_pads, n_layers, tier):
    """(run the stage?, record for pipeline.json meta["s1p"]). Called only with the switch on."""
    hard = is_hard_tier(board_file, n_pads, n_layers, tier)
    nz = zone_net_count(board_file) if hard else None
    info = {"hard": hard, "zone_nets": nz}
    info["run"] = bool(hard and nz)
    return info["run"], info


def outputs(wd):
    return [os.path.join(wd, n) for n in (PRE, PLANNER_ONLY, PLANNER_JSON, ONLY)]


def s3_args(wd):
    """(argv to append, env to add) for every `pcbr detail` run of the board after a good stage."""
    return ["--pre", os.path.join(wd, PRE)], {"PCBR_ONLY": os.path.join(wd, ONLY)}


def planner_env(env):
    """The planner's environment: `env` (pipeline's _env_rust: judge variables dropped, BLAS 1 thread) minus LEAK_ENV
    and PINNED_ENV (any case)."""
    e = dict(env)
    for k in list(e):
        if k.upper() in LEAK_ENV or k.upper() in PINNED_ENV:
            del e[k]
    return e


def planner_cmd(wd, pcbr):
    return [sys.executable, PLANNER, wd, "--out", os.path.join(wd, PRE), "--json", os.path.join(wd, PLANNER_JSON),
            "--pcbr", pcbr]


# ---------------------------------------------------------------- geometry (nm, FORMAT.md polys: [outer, hole, ...])
def _on_seg(px, py, ax, ay, bx, by):
    return (min(ax, bx) <= px <= max(ax, bx) and min(ay, by) <= py <= max(ay, by)
            and (bx - ax) * (py - ay) - (by - ay) * (px - ax) == 0)


def _seg_dist(px, py, ax, ay, bx, by):
    dx, dy = bx - ax, by - ay
    L2 = dx * dx + dy * dy
    t = 0.0 if L2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / L2))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def in_poly(x, y, rings):
    """(x, y) inside the polygon (outer ring minus holes, even-odd) or on one of its edges."""
    inside = False
    for ring in rings:
        n = len(ring)
        for k in range(n):
            (ax, ay), (bx, by) = ring[k], ring[(k + 1) % n]
            if _on_seg(x, y, ax, ay, bx, by):
                return True
            if (ay > y) != (by > y) and x < ax + (y - ay) * (bx - ax) / (by - ay):
                inside = not inside
    return inside


def poly_dist(x, y, rings):
    """0 inside or on the polygon, else the distance to its nearest edge."""
    if in_poly(x, y, rings):
        return 0.0
    d = math.inf
    for ring in rings:
        n = len(ring)
        for k in range(n):
            (ax, ay), (bx, by) = ring[k], ring[(k + 1) % n]
            d = min(d, _seg_dist(x, y, ax, ay, bx, by))
    return d


# ---------------------------------------------------------------- PCBR_ONLY files
def read_only_file(path, b):
    """detail.rs read_only (:4877-4906) in Python: {net: [pid, ...]} (first-seen order, lines of one net merged), or
    ValueError where pcbr would exit 3."""
    m = {}
    with open(path, encoding="utf-8") as f:
        text = f.read()
    for k, ln in enumerate(text.splitlines()):
        t = ln.split()
        if not t or t[0].startswith("#"):
            continue
        if t[0] != "ONLY" or len(t) < 4:
            raise ValueError("%s:%d: expected ONLY <net> <pid> <pid> ..." % (path, k + 1))
        net = int(t[1])
        if net == 0 or net >= len(b["nets"]):
            raise ValueError("%s:%d: net %d not on the board" % (path, k + 1, net))
        e = m.setdefault(net, [])
        for s in t[2:]:
            pid = int(s)
            if not (0 <= pid < len(b["pads"])) or b["pads"][pid]["net"] != net:
                raise ValueError("%s:%d: pad %d is not a pad of net %d" % (path, k + 1, pid, net))
            if pid not in e:
                e.append(pid)
    return m


def _pad_key(b, i):
    """planes.json's pad name (plan_planes.py: "%s.%s" % (ref, num))."""
    p = b["pads"][i]
    return "%s.%s" % (b["fps"][p["fp"]]["ref"], p["num"])


def _joined(status):
    return status is not None and (status in JOINED or status.startswith("milp_"))


def _rect(bb):
    x0, y0, x1, y1 = bb
    return [[(x0, y0), (x1, y0), (x1, y1), (x0, y1)]]


def planner_arrays(pj):
    """The planner's own arrays (planes.json `arrays`: footprints with >= 16 smd / conn pads on a grid,
    plan_planes.py:303-326, `bbox` its pads' copper) and its ball names ("REF.NUM"; planes.json writes "REF\\tNUM").
    -> ([(ref, module, bbox polygon)], {ball name})."""
    arrs = [(a["ref"], bool(a.get("module")), _rect(a["bbox"])) for a in (pj.get("arrays") or [])]
    balls = {s.replace("\t", ".", 1) for s in (pj.get("balls") or [])}
    return arrs, balls


def joined_pads(b, pj):
    """Zone pads joined by the planner's own verification, its best verified round ("joined" means verified only,
    director 11-18 14:1x): (joined, anchor candidates).
    - Never joined: an NPTH pad; a ball of the planner's own arrays; any pad inside one of its non-module array boxes.
      The planner verifies nothing there for us: it lists no unconnected pad inside them (plan_planes.py:2559), and
      pad_status is written from its restored state, not from the best round's verify result (:2660-2673; code check
      甲-1). Such a pad outside every S0 REGION is listed by rule (4). The box is planes.json's int bbox, which holds
      plan_planes' float box for every integer pad position (int() rounds toward zero). Module boxes are not skipped by
      the planner's verification (in_array, :434-441), so their pads are judged as below.
    - Elsewhere: a pad of a net with a root plane (status not missing / ball / no_root_net) that is not in the residual
      list. That list holds every pad the best verified round left unconnected outside the boxes (:2555-2571 with the
      defaults FAR 0 / RESID_D0 1, pinned by planner_env). pad_status itself may read "?" (H24 U11.8).
    Anchor candidates (rules (3) and (4)): joined, status root / maze / milp_*, on at least one signal-role layer (else
    pcbr drops the pin), outside every S0 `array:` REGION."""
    nets, pads, layers = b["nets"], b["pads"], b["layers"]
    sig = {L for L in range(len(layers)) if layers[L]["role"] == "S"}
    status = pj.get("pad_status") or {}
    unc = set()
    for r in ((pj.get("residual") or {}).get("list") or []):
        if not r.get("no_root_net"):
            unc.update(r.get("pads") or [])
    parr, balls = planner_arrays(pj)
    boxes = [poly for _, module, poly in parr if not module]
    s0 = [rg["polys"] for rg in b["regions"] if rg["name"].startswith("array:")]
    joined, anchors = set(), set()
    for i, p in enumerate(pads):
        if p["net"] <= 0 or nets[p["net"]]["kind"] != "Z" or p["attr"] == "npth":
            continue
        k = _pad_key(b, i)
        if k in balls or any(in_poly(p["x"], p["y"], rings) for rings in boxes):
            continue
        s = status.get(k)
        if s not in (None, "ball", "no_root_net") and k not in unc:
            joined.add(i)
            if _joined(s) and sig.intersection(p["layers"]) and not any(in_poly(p["x"], p["y"], r) for polys in s0 for r in polys):
                anchors.add(i)
    return joined, anchors


def cover_check(b, pj, listed):
    """The invariant (director 11-18), recomputed on its own from the files as written, not from build_only's sets
    (code check 甲-1: a check on build_only's own `joined` set could never fail): planes.json as the planner wrote it and
    the ONLY file as pcbr reads it (`listed` = read_only_file's {net: [pid, ...]}). Only zone nets with two or more
    non-NPTH pads count (a lone pad: S3 routes no net of one pin, detail.rs:1886, in either arm).
    - Every non-NPTH pad of such a net is in the file or verified joined: not a planner ball, not inside a non-module
      planner array box (a plain rectangle test on the bbox), its status naming a root plane (not missing / ball /
      no_root_net), and not in the residual list.
    - The anchors (fix check 乙-1): such a net in the file and not listed whole (all its non-NPTH pads in the file)
      has at least one verified joined non-NPTH pad among its listed pads. Per net, as pcbr reads the file: it merges
      the lines of a net into one pin list (detail.rs read_only), so a line whose own anchor is not verified is still
      routed to the verified pad of another line of its net. That pad must also sit on a signal-role (S) layer, as
      rule (3) / (4) anchors do (joined_pads): pcbr drops a pad with no S layer as a pin (detail.rs:1878), so S3
      would never route to it (LADDER diff check 丙-D5).
    -> the pads not covered (empty when the invariant holds): those neither in the file nor verified joined, then the
    listed pads of each net with no verified joined pad on an S layer listed."""
    fps, pads, nets = b["fps"], b["pads"], b["nets"]
    sig = {L for L, la in enumerate(b["layers"]) if la["role"] == "S"}
    resid = {k for r in ((pj.get("residual") or {}).get("list") or []) for k in (r.get("pads") or [])}
    balls = {s.replace("\t", ".", 1) for s in (pj.get("balls") or [])}
    boxes = [a["bbox"] for a in (pj.get("arrays") or []) if not a.get("module")]
    status = pj.get("pad_status") or {}

    def verified(i):
        p = pads[i]
        k = "%s.%s" % (fps[p["fp"]]["ref"], p["num"])
        return (p["attr"] != "npth" and k not in balls and k not in resid
                and status.get(k) not in (None, "ball", "no_root_net")
                and not any(x0 <= p["x"] <= x1 and y0 <= p["y"] <= y1 for x0, y0, x1, y1 in boxes))

    inlist = {i for ps in listed.values() for i in ps}
    by = {}
    for i, p in enumerate(pads):
        if p["net"] > 0 and nets[p["net"]]["kind"] == "Z" and p["attr"] != "npth":
            by.setdefault(p["net"], []).append(i)
    out = []
    for n in sorted(by):
        if len(by[n]) < 2:
            continue
        for i in by[n]:
            if i not in inlist and not verified(i):
                out.append(i)
    for n in sorted(listed):
        if len(by.get(n, ())) >= 2 and not all(i in inlist for i in by[n]) and not any(
                verified(i) and sig.intersection(pads[i]["layers"]) for i in listed[n]):
            out += listed[n]
    return out


def build_only(b, planner_lines, pj):
    """The four parts of s3.only.txt (§3.2 with the director's ruling of 11-18: no zone pad routed by nobody).
    `b` = pcbr_io.read_board(board.pcbr); `planner_lines` = [(net, [pid, ...])] of planes.only.txt in file order;
    `pj` = planes.json. Returns ({"1": lines, ..., "4": lines}, stats); a line is (net, [pid, ...]). The invariant is
    checked on the written file (write_only, cover_check)."""
    nets, pads = b["nets"], b["pads"]
    zone = {n for n in range(1, len(nets)) if nets[n]["kind"] == "Z"}
    by_net = {}
    for i, p in enumerate(pads):
        if p["net"] > 0:
            by_net.setdefault(p["net"], []).append(i)
    joined, anchors = joined_pads(b, pj)
    anchors_of = {}
    for i in sorted(anchors):
        anchors_of.setdefault(pads[i]["net"], []).append(i)
    whole = set()

    def whole_net(n):
        """the net's every pad, once (the planner's rule for nets with no plane, balls included)"""
        if n in whole or len(by_net.get(n, [])) < 2:
            return None
        whole.add(n)
        return (n, list(by_net[n]))

    # (1) every non-zone net with two or more pads: all its pads
    part1 = [(n, by_net[n]) for n in sorted(by_net) if n not in zone and nets[n]["kind"] != "X" and len(by_net[n]) >= 2]
    # (2) the planner's own lines of zone nets, as written
    part2 = [(n, list(ps)) for n, ps in planner_lines if n in zone]
    # (3) per zone net and array: its pads inside each S0 `array:` REGION, and its balls of each of the planner's own
    #     arrays outside those REGIONs, plus one anchor: the net's anchor candidate nearest to that array; a net with no
    #     anchor candidate goes to S3 whole
    s0 = [(rg["name"], rg["polys"]) for rg in b["regions"] if rg["name"].startswith("array:")]
    parr, balls = planner_arrays(pj)
    in_s0 = {}
    for n in sorted(zone):
        for i in by_net.get(n, []):
            hit = [k for k, (_, polys) in enumerate(s0) if any(in_poly(pads[i]["x"], pads[i]["y"], r) for r in polys)]
            if hit:
                in_s0[i] = hit
    groups = [(name, polys, lambda i, k=k: k in in_s0.get(i, ())) for k, (name, polys) in enumerate(s0)]
    groups += [("planner:" + ref, poly, lambda i, ref=ref: i not in in_s0 and _pad_key(b, i) in balls
                and b["fps"][pads[i]["fp"]]["ref"] == ref) for ref, _, poly in parr]
    groups_poly = [(name, polys if name.startswith("array:") else [polys], member) for name, polys, member in groups]
    part3, no_anchor, from_planner = [], [], 0
    for n in sorted(zone):
        for name, polys, member in groups_poly:
            inside = [i for i in by_net.get(n, []) if member(i)]
            if not inside:
                continue
            if anchors_of.get(n):
                a = min(anchors_of[n], key=lambda j: (min(poly_dist(pads[j]["x"], pads[j]["y"], r) for r in polys), j))
                part3.append((n, sorted(set(inside) | {a})))
            else:
                no_anchor.append((nets[n]["name"], name))
                w = whole_net(n)
                if w:
                    part3.append(w)
            from_planner += name.startswith("planner:")
    # (4) every other zone pad the planner neither joined nor listed: with the nearest anchor candidate of its net, or
    #     the whole net when it has none
    listed = {i for part in (part1, part2, part3) for _, ps in part for i in ps}
    part4 = []
    for n in sorted(zone):
        rest = [i for i in by_net.get(n, []) if pads[i]["attr"] != "npth" and i not in joined and i not in listed]
        if not rest:
            continue
        if anchors_of.get(n):
            near = {min(anchors_of[n], key=lambda j: (math.hypot(pads[j]["x"] - pads[i]["x"], pads[j]["y"] - pads[i]["y"]), j))
                    for i in rest}
            part4.append((n, sorted(set(rest) | near)))
        else:
            w = whole_net(n)
            if w:
                part4.append(w)
    lines = part1 + part2 + part3 + part4
    listed = {i for _, ps in lines for i in ps}
    zpads = [i for n in sorted(zone) for i in by_net.get(n, []) if pads[i]["attr"] != "npth"]
    in_arr = {i for i in zpads if i in in_s0 or _pad_key(b, i) in balls}
    zone_rec = {z["net"] for z in b["zones"] if z["net"] > 0}
    ours = pj.get("ours") or {}
    res = pj.get("residual") or {}
    stats = {
        "lines": {"1": len(part1), "2": len(part2), "3": len(part3), "4": len(part4)},
        "planner_lines": len(planner_lines), "planner_lines_not_zone": len(planner_lines) - len(part2),
        "nets_listed": len({n for n, _ in lines}),
        "zone_nets": len(zone), "zone_nets_kind_z_without_zone": len(zone - zone_rec),
        "zone_nets_zone_not_kind_z": len(zone_rec - zone),
        "array_regions": len(s0), "planner_arrays": len(parr), "planner_array_lines": from_planner,
        "zone_pads": len(zpads), "zone_npth_pads": sum(1 for n in zone for i in by_net.get(n, []) if pads[i]["attr"] == "npth"),
        "zone_pads_in_arrays": len(in_arr),   # inside an S0 array: REGION or a ball of the planner's own arrays
        "zone_pads_joined": len(joined),
        "zone_pads_joined_outside_arrays": sum(1 for i in joined if i not in in_s0),   # joined before S3
        "anchor_candidates": len(anchors),
        "zone_pads_to_s3": sum(1 for i in zpads if i in listed),
        "zone_pads_rule4": sum(1 for n, ps in part4 for i in ps if i not in anchors),
        "whole_nets": len(whole), "whole_net_names": [nets[n]["name"] for n in sorted(whole)][:20],
        # zone pads inside a non-module planner box, outside every S0 REGION, not balls: never joined, so listed
        "zone_pads_in_planner_boxes": sum(1 for i in zpads if i not in in_s0 and _pad_key(b, i) not in balls
                                          and any(in_poly(pads[i]["x"], pads[i]["y"], poly) for _, mod, poly in parr if not mod)),
        "arrays_no_anchor": len(no_anchor), "arrays_no_anchor_list": no_anchor[:20],
        # the planner's own counts (planes.json)
        "planner": {"units": pj.get("units"), "need": pj.get("need_total"), "misses": ours.get("misses"),
                    "miss_units_outside_arrays": ours.get("miss_units_outside_arrays"),
                    "via_objects": ours.get("via_objects"), "via_objects_outside_arrays": ours.get("via_objects_outside_arrays"),
                    "track_mm": ours.get("track_mm"), "residual_nets": res.get("nets"), "residual_pads": res.get("pads"),
                    "residual_no_anchor_pads": res.get("no_anchor_pads"),
                    "integrity_best_round": pj.get("integrity_best_round"),
                    "total_s": (pj.get("times_s") or {}).get("total_s")},
    }
    return {"1": part1, "2": part2, "3": part3, "4": part4}, stats


def read_planner_lines(path):
    out = []
    with open(path, encoding="utf-8") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] == "ONLY":
                out.append((int(t[1]), [int(s) for s in t[2:]]))
    return out


def write_only(wd, board_file=None):
    """s3.only.txt from board.pcbr, planes.only.txt and planes.json in `wd`; checked as pcbr reads it. -> stats."""
    board_file = board_file or os.path.join(wd, "board.pcbr")
    b = pcbr_io.read_board(board_file)
    with open(os.path.join(wd, PLANNER_JSON), encoding="utf-8") as f:
        pj = json.load(f)
    parts, st = build_only(b, read_planner_lines(os.path.join(wd, PLANNER_ONLY)), pj)
    head = {"1": "(1) non-zone nets with two or more pads: all pads",
            "2": "(2) zone nets: the planner's planes.only.txt lines",
            "3": "(3) zone nets: pads inside each S0 array: REGION and balls of each planner array + the nearest anchor, "
                 "or the whole net",
            "4": "(4) zone nets: every other pad neither joined nor listed + the nearest anchor, or the whole net"}
    text = ["# PLANEFIRST s3.only.txt (py/s1_chain.py; PCBR_ONLY of every pcbr detail run of the board)"]
    for k in ("1", "2", "3", "4"):
        text.append("# " + head[k])
        text += ["ONLY %d %s" % (n, " ".join(str(i) for i in ps)) for n, ps in parts[k]]
    path = os.path.join(wd, ONLY)
    tmp = path + ".tmp"
    try:
        with open(tmp, "w", encoding="ascii", newline="\n") as f:
            f.write("\n".join(text) + "\n")
        m = read_only_file(tmp, b)   # pcbr's own rules; raises before the file is in place
        orphans = cover_check(b, pj, m)   # the invariant, on the file as pcbr reads it
        st["orphans"], st["orphan_pads"] = len(orphans), [_pad_key(b, i) for i in orphans[:30]]
        if orphans:
            raise ValueError("invariant: %d zone pads neither verified joined by the planner nor listed for S3 with a "
                             "verified joined pad of their net or with their whole net (%s)"
                             % (len(orphans), ", ".join(st["orphan_pads"][:10])))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):   # refused or failed, whatever the exception (fix check 丙-1): never left behind
            os.remove(tmp)
    st["only_nets"] = len(m)
    st["only_pads"] = sum(len(v) for v in m.values())
    return st


def _routes_counts(path):
    r = pcbr_io.read_routes(path)
    nf = sum(1 for t in r["tracks"] if "F" not in (t.get("flags") or "")) + sum(1 for v in r["vias"] if "F" not in (v.get("flags") or ""))
    return {"tracks": len(r["tracks"]), "vias": len(r["vias"]), "not_fixed": nf}


def run_stage(wd, board_file, pcbr, env, run, limit=S1P_LIMIT_S):
    """The stage. `run(cmd, timeout, env)` -> (rc, out, err, seconds) (pipeline: _run_router, the leak guard and the
    board's log). Returns the stage record: ok, s (wall seconds), fallback (None or why the board goes on as the
    switch-off arm), the planner's rc / seconds, human_none, the ONLY file's counts."""
    t0 = time.time()
    rec = {"ok": False, "fallback": None, "limit_s": limit}
    for f in outputs(wd):
        if os.path.exists(f):
            os.remove(f)
    cmd = planner_cmd(wd, pcbr)
    try:
        rc, out, err, dt = run(cmd, limit, planner_env(env))
    except Exception as e:  # noqa: BLE001  (the leak guard's LeakError included: the board goes on without the stage)
        rec["fallback"] = "planner not run: %r" % (e,)
        rec["s"] = time.time() - t0
        return rec
    rec["rc"], rec["planner_s"] = rc, round(dt, 3)
    missing = [os.path.basename(f) for f in outputs(wd)[:3] if not os.path.exists(f)]
    if err == "timeout":
        rec["fallback"] = "timeout: the planner passed the stage limit of %.0f s" % limit
    elif rc != 0:
        rec["fallback"] = "planner rc=%s: %s" % (rc, (err or out or "")[-300:])
    elif missing:
        rec["fallback"] = "planner outputs missing: %s" % ", ".join(missing)
    else:
        try:
            with open(os.path.join(wd, PLANNER_JSON), encoding="utf-8") as f:
                pj = json.load(f)
            rec["human_none"] = pj.get("human") is None
            if not rec["human_none"]:
                rec["fallback"] = "leak: planes.json human is not None"
            else:
                rec["pre"] = _routes_counts(os.path.join(wd, PRE))
                tw = time.time()
                rec["only"] = write_only(wd, board_file)
                rec["writer_s"] = round(time.time() - tw, 3)
        except Exception as e:  # noqa: BLE001
            rec["fallback"] = "s3.only.txt not written: %r" % (e,)
    if rec["fallback"] is None:
        rec["ok"] = True
    elif os.path.exists(os.path.join(wd, ONLY)):
        os.remove(os.path.join(wd, ONLY))   # never handed to S3
    rec["s"] = time.time() - t0
    return rec


def _plain_run(cmd, timeout, env):
    import subprocess
    t0 = time.time()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, env=env)
        return p.returncode, p.stdout, p.stderr, time.time() - t0
    except subprocess.TimeoutExpired:
        return -9, "", "timeout", time.time() - t0


def main(argv):
    if len(argv) == 2 and argv[0] == "only":
        print(json.dumps(write_only(os.path.abspath(argv[1])), indent=1))
        return 0
    if len(argv) == 3 and argv[0] == "full-only":
        # §2e's identity run (box): an ONLY file with every net of two or more pads, all its pads; S3 with it must
        # write the same detail.routes as S3 without PCBR_ONLY
        b = pcbr_io.read_board(argv[1])
        by = {}
        for i, p in enumerate(b["pads"]):
            if p["net"] > 0:
                by.setdefault(p["net"], []).append(i)
        with open(argv[2], "w", encoding="ascii", newline="\n") as f:
            f.write("".join("ONLY %d %s\n" % (n, " ".join(map(str, ps))) for n, ps in sorted(by.items()) if len(ps) >= 2))
        read_only_file(argv[2], b)
        return 0
    if len(argv) == 4 and argv[0] == "stage" and argv[2] == "--pcbr":
        # the stage alone on an S0 work dir (the box's timing step and leak test): planner + s3.only.txt, the record
        # as pipeline.py writes it (stages.json S1p); env = this process's minus LEAK_ENV, BLAS one thread
        wd = os.path.abspath(argv[1])
        env = dict(os.environ, OPENBLAS_NUM_THREADS="1", OMP_NUM_THREADS="1")
        rec = run_stage(wd, os.path.join(wd, "board.pcbr"), os.path.abspath(argv[3]), env, _plain_run)
        print(json.dumps(rec))
        return 0 if rec["ok"] else 1
    print(__doc__)
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
