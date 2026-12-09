"""S3R RESERVE (PCBR_S3R_RESERVE=1 with PCBR_S3R=1; off by default): the helpers of s3_rounds.reserve_round, the one
extra S3R entry that opens the board's first reserve plane to the signal nets still open, inside the limits of the layer
rule the user approved on 11-14 (design\\unified\\LAYERS_MERGED.md 1.4 / 1.5; the opening half, trigger 3 read at the end
of the ordinary S3R rounds: D:\\pcbr_scratch_1120g\\opens_dir_1127\\OPENS_DIRECTION_FABLE_1127.md 3.1 and the region
rule with no Rust change of OPENS_PROBE_CLOSER_TO_A_FABLE_1127.md section 5). Standard library and pcbr_io only;
nothing here starts a process. Only s3_rounds.reserve_round imports it, and only with the switch on.

- pick(board): the plane to open: the first layer of pcbr_io.reserve_order (1.4: R1, then R2, then R3; inside a rung
  fewer nets with a share of 0.02 or more first, then the upper layer) that a via span of the board reaches from every
  routing (role-S) layer (1.5 "How"; the test detail.rs applies to the empty planes: a SPAN with top <= the lower and
  bot >= the higher of the two layers). A plane no span reaches is skipped.
- make_copy(src, dst, layer) / copy_check: the round's board: `src` with one token changed, LAYER <layer>'s role P -> S.
  The LCLASS record keeps its reserve class, so the checker still holds the layer closed (check.rs Checker::new) and a
  track there is legal only inside a logged opening (the LOPEN lines of the round's --pre file; main.rs loads them into
  the checker before S3 builds its lattice, so the search itself, through segment_static_ok, never steps outside them).
  Role S puts the layer in S3's signal layers (board.rs signal_layers; detail.rs opens the listed nets' profiles there).
- select_q(...): the listed nets: the OPEN nets of the current detail.routes, in file order, any reason (walled too), not
  kind Z, with no zone on the plane (1.5: "signal net" = a net with no zone on the layer in question), not a PROTECT net
  when the plane is R2 / R3 (R1 opens for every net), in round 1's ONLY list when there is one, less the nets big and
  nearly done (s3_rounds' BIG_PADS test, as the opens probe R and every regular round).
- Regions (R2 / R3; an R1 plane opens whole: `LOPEN <layer> -`): per open connection of a listed net, the gcells its
  bounding box crosses and their eight neighbours (1.5, trigger S6). net_groups: the net's pins (its ONLY pads) joined by
  its copper of the current detail.routes (FORMAT.md section 2 nodes); open_connections: a minimum spanning tree over
  the groups (pad-centre distance); gcell: S2's gcell side (global.rs plan: 8 x (w + c) of the narrowest profile, clamped
  to 0.5 .. 2 mm), the grid anchored at the outline's lower-left corner (S2 rounds the side down to lattice pitches and
  anchors at the lattice origin: within one lattice pitch of this). One `LOPEN <layer> x0,y0,x1,y1` line per distinct
  region.
- chains_on(...): the cap (R2 / R3): per listed net, the track chains of the round on the plane (tracks joined at equal
  end points) are at most its open connections at the trigger (1.5 "at most one track per open connection").
"""
import hashlib
import os
from collections import Counter

import pcbr_io

RESERVE = ("R1", "R2", "R3")
BIG = "0"                     # PCBR_BIG of the round: sequential search, no S2 (detail.rs: any value turns the auto
                              # switch off; only "1" means M2); the listed nets are searched on the opened layer itself
DROP_ENV = ("PCBR_BATCH", "PCBR_GLOBAL", "PCBR_OPEN_PLANES", "PCBR_BIG")   # out of the round's env (batching, S2, the
                                                                         # empty-plane experiment key); PCBR_BIG set
STAT_KEYS = ("batched", "switched_at", "wall_groups_probed", "backstop")   # recorded from the round's output
COPY_NAME = "board_rsv.pcbr"  # the round's board, in the S3R dir
GCELL_K, GCELL_MIN, GCELL_MAX = 8, 500000, 2000000   # global.rs plan(): gside = (8 x (w + c)).clamp(0.5 mm, 2 mm)


class CopyRefused(Exception):
    """The board file does not have exactly one LAYER record of the layer with role P and one LCLASS record of it with
    a reserve class."""


def reaches(spans, a, b):
    """A via span of the board holds both layers a and b (spans: [(top, bot)])."""
    lo, hi = min(a, b), max(a, b)
    return any(t <= lo and u >= hi for t, u in spans)


def scan_roles(path):
    """The LAYER, SPAN, LCLASS and PROTECT records of a board.pcbr, parsed as pcbr_io.read_board parses them, the other
    lines skipped by their first bytes (a board with no reserve plane is never parsed whole). -> a dict with read_board's
    keys "layers" (role only), "spans" and "layer_roles" ("layers", "protected"; absent without LCLASS records)."""
    b = {"layers": [], "spans": []}
    with open(path, "rb") as f:
        data = f.read()
    for ln, raw in enumerate(data.splitlines(), 1):
        if not raw.startswith((b"LAYER", b"SPAN", b"LCLASS", b"PROTECT")):
            continue
        t = raw.decode("utf-8", errors="replace").split()
        kw = t[0]
        if kw == "LAYER" and len(t) >= 6:
            b["layers"].append({"role": t[5]})
        elif kw == "SPAN" and len(t) >= 4:
            b["spans"].append({"top": int(t[2]), "bot": int(t[3])})
        elif kw == "LCLASS" and len(t) >= 12:
            lr = b.setdefault("layer_roles", {"layers": [], "protected": []})
            layer = int(t[1])
            if layer != len(lr["layers"]):
                raise ValueError("line %d: LCLASS layers must be 0, 1, ... in order" % ln)
            adj = [] if t[9] == "-" else [[int(v) for v in x.split(":")] for x in t[9].split(",")]
            lr["layers"].append({"layer": layer, "class": t[2], "step": t[3], "keep": [] if t[4] == "-" else t[4].split(","),
                                 "cov": int(t[5]), "gshare": int(t[6]), "nzones": int(t[7]), "nnets2": int(t[8]),
                                 "adj": adj, "flags": [] if t[10] == "-" else t[10].split(","),
                                 "marks": "" if t[11] == "-" else t[11]})
        elif kw == "PROTECT" and len(t) >= 2:
            lr = b.setdefault("layer_roles", {"layers": [], "protected": []})
            n = int(t[1])
            lr["protected"] = [int(x) for x in t[2:2 + n]]
    lr = b.get("layer_roles")
    if lr is not None and lr["layers"] and len(lr["layers"]) != len(b["layers"]):
        raise ValueError("%s: %d LCLASS records for %d copper layers" % (path, len(lr["layers"]), len(b["layers"])))
    return b


def pick(board, skip=()):
    """board: pcbr_io.read_board of the board round 1 read. -> {"layer": the plane to open or None, "class": its LCLASS
    class, "order": pcbr_io.reserve_order, "unreached": reserve layers skipped (no span from every role-S layer), "why":
    None or no-records / no-reserve / no-reach}. skip (PLANES, 12-06): layers an earlier RESERVE round of the board
    tried; the next in the order is picked (1.4: R1, then R2, then R3)."""
    out = {"layer": None, "class": None, "order": [], "unreached": [], "why": None}
    lr = board.get("layer_roles")
    if not lr or not lr.get("layers"):
        out["why"] = "no-records"
        return out
    roles = [la["role"] for la in board["layers"]]
    spans = [(min(s["top"], s["bot"]), max(s["top"], s["bot"])) for s in board["spans"]]
    out["order"] = [int(x) for x in pcbr_io.reserve_order(board)]
    sig = [l for l, r in enumerate(roles) if r == "S"]
    for l in out["order"]:
        if l in skip:
            continue
        cls = lr["layers"][l]["class"]
        if sig and roles[l] == "P" and cls in RESERVE and all(reaches(spans, s, l) for s in sig):
            out.update(layer=l, **{"class": cls})
            return out
        out["unreached"].append(l)
    out["why"] = "no-reach" if out["order"] else "no-reserve"
    return out


def _layer_line(lines, layer):
    want = str(layer).encode("ascii")
    return [i for i, ln in enumerate(lines) if ln.split()[:2] == [b"LAYER", want]]


def _lclass_line(lines, layer):
    want = str(layer).encode("ascii")
    return [i for i, ln in enumerate(lines) if ln.split()[:2] == [b"LCLASS", want]]


def make_copy(src, dst, layer):
    """Write the round's board: `src` with LAYER <layer>'s role token P -> S, every other byte kept (a .tmp, then
    os.replace). -> {"layer", "class", "layer_line" (1-based), "src_sha256", "sha256", "bytes"}; CopyRefused when the
    records do not fit."""
    with open(src, "rb") as f:
        raw = f.read()
    lines = raw.splitlines(True)
    la, lc = _layer_line(lines, layer), _lclass_line(lines, layer)
    if len(la) != 1 or len(lc) != 1:
        raise CopyRefused("layer %d has %d LAYER and %d LCLASS records" % (layer, len(la), len(lc)))
    tl, tc = lines[la[0]].split(), lines[lc[0]].split()
    if len(tl) != 6 or tl[5] != b"P":
        raise CopyRefused("LAYER %d is not a 6-token record with role P" % layer)
    if len(tc) < 3 or tc[2].decode("ascii", "replace") not in RESERVE:
        raise CopyRefused("LCLASS %d class is not a reserve class" % layer)
    ln = lines[la[0]]
    body = ln.rstrip(b"\r\n")
    k = body.rstrip().rfind(b"P")   # the role is the last token of a 6-token LAYER record
    new = body[:k] + b"S" + body[k + 1:] + ln[len(body):]
    out = list(lines)
    out[la[0]] = new
    data = b"".join(out)
    tmp = dst + ".tmp"
    with open(tmp, "wb") as f:
        f.write(data)
    os.replace(tmp, dst)
    return {"layer": layer, "class": tc[2].decode("ascii"), "layer_line": la[0] + 1,
            "src_sha256": hashlib.sha256(raw).hexdigest(), "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data)}


def copy_check(src, dst, layer):
    """The copy differs from the source in one line only, LAYER <layer>, and there in its last token only, P -> S."""
    with open(src, "rb") as f:
        a = f.read().splitlines(True)
    with open(dst, "rb") as f:
        b = f.read().splitlines(True)
    if len(a) != len(b):
        return False
    diff = [i for i in range(len(a)) if a[i] != b[i]]
    if len(diff) != 1 or _layer_line(a, layer) != diff:
        return False
    ta, tb = a[diff[0]].split(), b[diff[0]].split()
    return len(ta) == len(tb) == 6 and ta[:5] == tb[:5] and ta[5] == b"P" and tb[5] == b"S"


def select_q(opens, oc, kinds, zone_l, prot, only_nets, npads, big_pads):
    """The listed nets. opens: [(net, reason)] in file order; oc: {net: open connections}; kinds: {net: NET kind};
    zone_l: nets with a zone on the plane; prot: the PROTECT set (None: an R1 plane, open to every net); only_nets: round
    1's ONLY nets (None: round 1 had no ONLY file); npads: {net: pads}. -> (Q in OPEN order, {net: reason}, Counter of
    the nets left out, by rule)"""
    q, why_of, ex, seen = [], {}, Counter(), set()
    for n, why in opens:
        if n in seen:
            ex["repeated OPEN line"] += 1
            continue
        seen.add(n)
        if kinds.get(n) == "Z":
            ex["kind Z"] += 1
            continue
        if n in zone_l:
            ex["zone on the plane"] += 1
            continue
        if prot is not None and n in prot:
            ex["PROTECT"] += 1
            continue
        if only_nets is not None and n not in only_nets:
            ex["not in round 1 ONLY"] += 1
            continue
        p, c = npads.get(n, 0), oc.get(n, 0)
        if p >= big_pads and c * 3 <= p - 1:
            ex["big and nearly done"] += 1
            continue
        q.append(n)
        why_of[n] = why
    return q, why_of, ex


# ------------------------------------------------------------------------------------------------ regions

def _shape_box(s):
    """Bounding box of a FORMAT.md shape (C / K / P / G), its radius included."""
    k = s[0]
    if k == "C":
        return s[1] - s[3], s[2] - s[3], s[1] + s[3], s[2] + s[3]
    if k == "K":
        return min(s[1], s[3]) - s[5], min(s[2], s[4]) - s[5], max(s[1], s[3]) + s[5], max(s[2], s[4]) + s[5]
    pts = s[2] if k == "P" else [p for ring in s[2] for p in ring]
    xs, ys = [p[0] for p in pts], [p[1] for p in pts]
    return min(xs) - s[1], min(ys) - s[1], max(xs) + s[1], max(ys) + s[1]


class _UF:
    def __init__(self):
        self.p = {}

    def add(self, k):
        self.p.setdefault(k, k)

    def find(self, k):
        p = self.p
        while p[k] != k:
            p[k] = p[p[k]]
            k = p[k]
        return k

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[ra] = rb


def _pad_hit(pad, layer, x, y):
    """The point (x, y) lies in the pad's copper on `layer`."""
    for c in pad["cu"]:
        if c["layer"] != layer:
            continue
        x0, y0, x1, y1 = _shape_box(c["shape"])
        if x0 <= x <= x1 and y0 <= y <= y1 and pcbr_io.point_in_shape(c["shape"], x, y):
            return True
    return False


def net_groups(board, pins, tracks, vias):
    """The pin groups of one net under its copper. pins: its pad ids (its ONLY pads); tracks / vias: its items of the
    current routes. FORMAT.md section 2: a track's nodes are its two ends on its layer, a via's its centre on every layer
    of its span; items meet at equal nodes; a node inside a pin's copper on that layer joins the pin; two pins are one
    group when the centre of one lies in the other's copper on a layer of both (S3's pin groups). -> groups (sorted pin
    lists), in the order of their smallest pin"""
    pads, spans = board["pads"], board["spans"]
    pins = sorted(set(p for p in pins if 0 <= p < len(pads)))
    uf = _UF()
    for p in pins:
        uf.add(("p", p))
    at = {}
    for k, t in enumerate(tracks):
        uf.add(("t", k))
        for e in (t["a"], t["b"]):
            at.setdefault((t["layer"], int(e[0]), int(e[1])), []).append(("t", k))
    for k, v in enumerate(vias):
        uf.add(("v", k))
        s = spans[v["sid"]]
        for L in range(min(s["top"], s["bot"]), max(s["top"], s["bot"]) + 1):
            at.setdefault((L, int(v["x"]), int(v["y"])), []).append(("v", k))
    for ids in at.values():
        for i in ids[1:]:
            uf.union(ids[0], i)
    for p in pins:
        pad = pads[p]
        lays = set(c["layer"] for c in pad["cu"])
        boxes = [_shape_box(c["shape"]) for c in pad["cu"]]
        if not boxes:
            continue
        bx0, by0 = min(b[0] for b in boxes), min(b[1] for b in boxes)
        bx1, by1 = max(b[2] for b in boxes), max(b[3] for b in boxes)
        for (L, x, y), ids in at.items():
            if L in lays and bx0 <= x <= bx1 and by0 <= y <= by1 and _pad_hit(pad, L, x, y):
                uf.union(("p", p), ids[0])
    for i, p in enumerate(pins):
        for q in pins[i + 1:]:
            a, b = pads[p], pads[q]
            common = set(c["layer"] for c in a["cu"]) & set(c["layer"] for c in b["cu"])
            if any(_pad_hit(a, L, b["x"], b["y"]) or _pad_hit(b, L, a["x"], a["y"]) for L in common):
                uf.union(("p", p), ("p", q))
    by = {}
    for p in pins:
        by.setdefault(uf.find(("p", p)), []).append(p)
    return sorted((sorted(v) for v in by.values()), key=lambda g: g[0])


def open_connections(board, groups):
    """The open connections between the groups: a minimum spanning tree over them (Prim), group distance = the smallest
    pad-centre distance (ties: the lower pad ids). -> [(pad a, pad b, squared distance)] in the order Prim adds them"""
    pads = board["pads"]
    if len(groups) < 2:
        return []

    def dist(g, h):
        best = None
        for p in g:
            for q in h:
                d = (pads[p]["x"] - pads[q]["x"]) ** 2 + (pads[p]["y"] - pads[q]["y"]) ** 2
                k = (d, min(p, q), max(p, q), p, q)
                if best is None or k < best:
                    best = k
        return best

    inside = {0}
    best = {j: dist(groups[0], groups[j]) for j in range(1, len(groups))}
    out = []
    while best:
        j = min(best, key=lambda x: (best[x][:3], x))
        d, _, _, p, q = best.pop(j)
        out.append((p, q, d))
        inside.add(j)
        for k in list(best):
            c = dist(groups[j], groups[k])
            if c < best[k]:
                best[k] = c
    return out


def gcell(board):
    """S2's gcell side (nm) and the grid origin: 8 x (w + c) of the narrowest profile, clamped to 0.5 .. 2 mm; origin
    the lower-left corner of the outline (of the pads when the file has no outline)."""
    wc = [p["width"] + p["clr"] for p in board["profiles"] if p["width"] > 0]
    side = min(GCELL_MAX, max(GCELL_MIN, GCELL_K * min(wc))) if wc else GCELL_MAX
    pts = [pt for poly in board["outline"] for ring in poly for pt in ring]
    if not pts:
        pts = [(p["x"], p["y"]) for p in board["pads"]] or [(0, 0)]
    return int(side), (min(p[0] for p in pts), min(p[1] for p in pts))


def region(a, b, side, origin):
    """The region of the open connection a-b (points): the gcells its bounding box crosses and their eight neighbours,
    as one box (x0, y0, x1, y1), closed."""
    ox, oy = origin
    x0, x1 = sorted((int(a[0]), int(b[0])))
    y0, y1 = sorted((int(a[1]), int(b[1])))
    gx0, gx1 = (x0 - ox) // side, (x1 - ox) // side
    gy0, gy1 = (y0 - oy) // side, (y1 - oy) // side
    return (ox + (gx0 - 1) * side, oy + (gy0 - 1) * side, ox + (gx1 + 2) * side, oy + (gy1 + 2) * side)


def regions_for(board, q, pins, items, oc):
    """The R2 / R3 regions of the listed nets. pins: {net: its pin pads}; items: {net: (tracks, vias)} of the current
    routes; oc: {net: open connections} (the router's STAT open_conn_all). Per net the open connections of net_groups /
    open_connections; where they are more than the router's count, the router's count of them is kept, longest first
    (the extra ones are joins this model misses, short as a rule: overlapping pads, a stub); where they are fewer, the
    net gets the ones found (no region is guessed). -> ([(x0, y0, x1, y1)] distinct, sorted), {net: [region]}, record"""
    side, origin = gcell(board)
    pads = board["pads"]
    per, rec = {}, {"gcell": side, "origin": list(origin), "conn_model": 0, "conn_router": 0, "nets_more": 0,
                    "nets_fewer": 0, "nets_none": 0}
    for n in q:
        tr, vi = items.get(n, ([], []))
        edges = open_connections(board, net_groups(board, pins.get(n, []), tr, vi))
        want = int(oc.get(n, 0))
        rec["conn_model"] += len(edges)
        rec["conn_router"] += want
        if len(edges) > want:
            rec["nets_more"] += 1
            edges = sorted(edges, key=lambda e: (-e[2], min(e[0], e[1]), max(e[0], e[1])))[:want]
        elif len(edges) < want:
            rec["nets_fewer"] += 1
        if not edges:
            rec["nets_none"] += 1
        per[n] = [region((pads[p]["x"], pads[p]["y"]), (pads[r]["x"], pads[r]["y"]), side, origin) for p, r, _ in edges]
    regs = sorted(set(x for v in per.values() for x in v))
    rec["regions"] = len(regs)
    return regs, per, rec


def lopen_lines(layer, regs):
    """The round's LOPEN records: `LOPEN <layer> -` for a whole layer (regs None), else one per region."""
    if regs is None:
        return ["LOPEN %d -" % layer]
    return ["LOPEN %d %d,%d,%d,%d" % ((layer,) + tuple(r)) for r in regs]


def lopen_of(path):
    """The LOPEN records of a routes file, as `LOPEN <layer> <region>` (tokens joined by one space), in file order."""
    out = []
    with open(path, encoding="ascii", errors="replace") as f:
        for ln in f:
            t = ln.split()
            if t and t[0] == "LOPEN":
                out.append(" ".join(t))
    return out


def inside_any(regs, a, b):
    """The segment lies inside the regions, as check.rs in_opening (closed boxes; regs None = the whole layer): both ends
    in one region, or (12-06) an octilinear segment the regions' union covers, walked region to region (from each point
    the region that holds it and reaches farthest along the segment; S3 merges a straight run's lattice steps across
    adjacent regions into one segment). A segment of another angle needs both ends in one region."""
    if regs is None:
        return True
    if any(r[0] <= a[0] <= r[2] and r[1] <= a[1] <= r[3] and r[0] <= b[0] <= r[2] and r[1] <= b[1] <= r[3]
           for r in regs):
        return True
    ax, ay, bx, by = a[0], a[1], b[0], b[1]
    dx, dy = bx - ax, by - ay
    if (dx == 0 and dy == 0) or (dx != 0 and dy != 0 and abs(dx) != abs(dy)):
        return False
    sx, sy = (dx > 0) - (dx < 0), (dy > 0) - (dy < 0)
    n, k = max(abs(dx), abs(dy)), 0
    while k < n:
        px, py = ax + sx * k, ay + sy * k
        best = 0
        for r in regs:
            if not (r[0] <= px <= r[2] and r[1] <= py <= r[3]):
                continue
            lim = n - k
            if sx > 0:
                lim = min(lim, r[2] - px)
            elif sx < 0:
                lim = min(lim, px - r[0])
            if sy > 0:
                lim = min(lim, r[3] - py)
            elif sy < 0:
                lim = min(lim, py - r[1])
            best = max(best, lim)
        if best <= 0:
            return False
        k += best
    return True


def chains_on(tracks, layer):
    """{net: number of track chains on `layer`} (tracks joined at equal end points)."""
    uf, by = _UF(), {}
    for k, t in enumerate(tracks):
        if t["layer"] != layer:
            continue
        uf.add(k)
        for e in (t["a"], t["b"]):
            by.setdefault((t["net"], int(e[0]), int(e[1])), []).append(k)
    for ids in by.values():
        for i in ids[1:]:
            uf.union(ids[0], i)
    out = Counter()
    for r in set(uf.find(k) for k in uf.p):
        out[tracks[r]["net"]] += 1
    return dict(out)


def room_tl(tl_max, room, wall_1, tl_1, est_k):
    """The round's --time-limit: tl_max, or less, so that its wall estimate est_k x wall_1 x tl / tl_1 (s3_rounds'
    S3R_EST rule) fits in `room`; floored to 0.1 work-s."""
    tl = float(tl_max)
    if wall_1 > 0 and tl_1 > 0:
        tl = min(tl, room * tl_1 / (est_k * wall_1))
    return max(0.0, int(tl * 10) / 10.0)
