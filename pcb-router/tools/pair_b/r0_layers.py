"""R0 (design\\ITEM12_NEXT_FABLE.md section 2, Fable 94b9c9b; coordinator 11-15): the read-only measurement that
travels with item 12's merged-roles probe on H37. Stored files only: board.pcbr (classgap_boards_off, interim
roles), PAIR lines (.txt) and routes. No pcbr, no KiCad, no S0.
  python r0_layers.py
Numbers (the Fable's 1-5):
 1. Clean sets across arms. H38's 67 and H37's 33 array-end pairs (census.json: hesc > 0, arm_table.py's rule), clean =
    status=clean and open=0, over x1, pe1 (m1\\pe1n), 0a (item12_step0 tgz; H38 only, H37 has no 0a run), xs1, near
    (m1\\xs1_r2 xs1 / xsn), spx, spa (m1\\sp2b), gta (m1\\gt2): clean per arm, the best arm, the union, clean in every
    arm, clean in none. Also over the arms without spx (the Fable's hand read: H38 best 22, union 35, none 32).
 2. Copper per layer under spa (m1\\sp2b), H37 and H38: tracks and length (mm) per copper layer.
 3. Lanes, for IC1 and IC5 (H38) and U18 (H37), per side of the pad-centre box and per routing layer (role S):
    - ball layer (the layer of the array's pads): the axis through each outer-row gate (midway between two adjacent
      grid rows / columns of the array) from ring 1 to the region edge;
    - other routing layer: the axis under each ball row / column, from the outer site row (half a pitch inside the
      box edge) to the region edge;
    - region = the ball cells grown by 0.5 mm (pad box + d_nn / 2 + 0.5 mm), joined with S0's array:<ref> region, as
      pair_esc.rs builds it.
    The form the array takes: on H38 the class pair (2 w + gap, gap = the region job's floor: window minimum + 2 um
    when below opt), on H37 one track (w); w, clearance and window from census.json (the mode over the array's ends).
    A lane is closed when static copper on that layer (pad copper, static graphics copper, keepouts that ban tracks)
    comes within half the form + clearance (the larger of the form's and the copper's) of its axis; it holds pair
    copper when it is not closed and a spa track on that layer (or any spa via) comes within half the form +
    clearance + its own half width; else it is free.
 4. Unescaped ends against free lanes: every array end of these three arrays with esc letter 0 or - under spa
    (PAIR esc= letters in esc_at= order); its position is its closest P-N ball pair; its two nearest sides are the
    two nearest edges of the pad box; its free lanes are the free lanes on those two sides, both routing layers
    together. The count of ends with none, and the Fable's reading of it (written before the run): half or more
    with none (H38 >= 53, H37 >= 14) = the two layers are full at the arrays; a quarter or fewer (H38 <= 26,
    H37 <= 7) = the room is there and order wastes it; between = both.
 5. Sites after spa, as pair_esc.rs's site model: sites = the interstice centres inside the pad box; a ball needs a
    site when it has a net (not kind X), is not a free pad, is deeper than the outer row and has a via rule on the
    through span; its sites are its four interstices (XSITE's legality test is not repeated here: every interstice
    counts as offered, so "served at the start" is an upper bound); srad = via radius + clearance. After spa: the
    balls of every pair with copper leave the model; a site is closed when spa copper comes within srad + its half
    width; the balls still served are a maximum matching of the rest over the open sites. Balls lost = served at
    the start, still in the model, not matched now (a lower bound on the router's pair_esc_site_lost, which drops a
    ball for good at the first keep that leaves it without a site). Power / ground = nets of kind Z.
    What closed each site, by the pair that owns the copper: single-net fallback (routed=0 or fallbacks > 0), escape
    <letter> (an end at this array with an escape letter; the pair's own trunk inside the array counts here, it is
    not separable on routes alone), pair from the balls (an end at this array with letter 0 or -), trunk (a pair with
    no end at this array).
"""
import json
import math
import os
import sys
import tarfile
from collections import Counter, defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

RUNS = r"C:\Users\notin\pcb-route-data\runs"
BOFF = RUNS + r"\pair\classgap_boards_off\boards"
M1 = RUNS + r"\pair\m1"
TGZ = RUNS + r"\pair\item12_step0\item12_s0_bde9bc4.tgz"
CEN = RUNS + r"\rev_pair_esc_b\census.json"
FITS = {("H38", "IC1"), ("H38", "IC5")}
ARMS = [("x1", M1 + r"\pe1n", "x1"), ("pe1", M1 + r"\pe1n", "pe1"), ("0a", None, "0a"),
        ("xs1", M1 + r"\xs1_r2", "xs1"), ("near", M1 + r"\xs1_r2", "xsn"), ("spx", M1 + r"\sp2b", "spx"),
        ("spa", M1 + r"\sp2b", "spa"), ("gta", M1 + r"\gt2", "gta")]
SPA = ("spa", M1 + r"\sp2b", "spa")
ARRAYS = [("H38", "IC1"), ("H38", "IC5"), ("H37", "U18")]
BOARDS = ["H38", "H37"]
READ4 = {"H38": (53, 26), "H37": (14, 7)}  # the Fable's lines on number 4: full >= first, room <= second
SIDES = ("x0", "x1", "y0", "y1")

sys.setrecursionlimit(100000)
_tar = None
_boards = {}


def arm_text(arm, h, ext):
    global _tar
    name, d, tag = arm
    if d is None:
        if _tar is None:
            _tar = tarfile.open(TGZ, "r:gz")
        try:
            f = _tar.extractfile("item12_s0_bde9bc4/%s/%s_%s.%s" % (tag, h, tag, ext))
        except KeyError:
            return None
        return f.read().decode("utf-8") if f is not None else None
    p = os.path.join(d, "%s_%s.%s" % (h, tag, ext))
    if not os.path.exists(p):
        return None
    with open(p, encoding="utf-8") as f:
        return f.read()


def pairs_of(text):
    out = []
    for ln in text.splitlines():
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        out.append({"p": pcbr_io.dec(t[3]), "n": pcbr_io.dec(t[4]), "kv": kv})
    return out


def is_clean(kv):
    return kv.get("status") == "clean" and kv.get("open", "0") == "0"


def board(h):
    if h not in _boards:
        bid = next(x for x in sorted(os.listdir(BOFF)) if x.startswith(h + "_"))
        _boards[h] = pcbr_io.read_board(os.path.join(BOFF, bid, "board.pcbr"))
    return _boards[h]


def spa_routes(h):
    return pcbr_io.read_routes(os.path.join(SPA[1], "%s_%s.routes" % (h, SPA[2])))


# ---------------------------------------------------------------- geometry (statistics only)

def pt_seg(px, py, a, b):
    return pcbr_io._seg_dist(px, py, a[0], a[1], b[0], b[1])


def _orient(a, b, c):
    v = (b[0] - a[0]) * (c[1] - a[1]) - (b[1] - a[1]) * (c[0] - a[0])
    return (v > 0) - (v < 0)


def _on(a, b, c):
    return min(a[0], b[0]) <= c[0] <= max(a[0], b[0]) and min(a[1], b[1]) <= c[1] <= max(a[1], b[1])


def seg_cross(a, b, c, d):
    o1, o2, o3, o4 = _orient(a, b, c), _orient(a, b, d), _orient(c, d, a), _orient(c, d, b)
    if o1 != o2 and o3 != o4:
        return True
    return ((o1 == 0 and _on(a, b, c)) or (o2 == 0 and _on(a, b, d)) or (o3 == 0 and _on(c, d, a))
            or (o4 == 0 and _on(c, d, b)))


def seg_seg(a, b, c, d):
    if seg_cross(a, b, c, d):
        return 0.0
    return min(pt_seg(a[0], a[1], c, d), pt_seg(b[0], b[1], c, d), pt_seg(c[0], c[1], a, b), pt_seg(d[0], d[1], a, b))


def seg_shape(a, b, s):
    """Distance from segment ab to the shape's copper (core distance less its radius; negative inside)."""
    k = s[0]
    if k == "C":
        return pt_seg(s[1], s[2], a, b) - s[3]
    if k == "K":
        return seg_seg(a, b, (s[1], s[2]), (s[3], s[4])) - s[5]
    rings, r = ([s[2]], s[1]) if k == "P" else (s[2], s[1])
    if pcbr_io._in_ring(a[0], a[1], rings[0]) and not any(pcbr_io._in_ring(a[0], a[1], hh) for hh in rings[1:]):
        return -float(r)
    d = min(seg_seg(a, b, rg[i], rg[(i + 1) % len(rg)]) for rg in rings for i in range(len(rg)))
    return d - r


def shape_bb(s):
    k = s[0]
    if k == "C":
        r = s[3]
        return (s[1] - r, s[2] - r, s[1] + r, s[2] + r)
    if k == "K":
        r = s[5]
        return (min(s[1], s[3]) - r, min(s[2], s[4]) - r, max(s[1], s[3]) + r, max(s[2], s[4]) + r)
    pts = s[2] if k == "P" else [p for rg in s[2] for p in rg]
    r = s[1]
    return (min(p[0] for p in pts) - r, min(p[1] for p in pts) - r, max(p[0] for p in pts) + r, max(p[1] for p in pts) + r)


def bb_hit(bb, q, m):
    return not (bb[2] < q[0] - m or bb[0] > q[2] + m or bb[3] < q[1] - m or bb[1] > q[3] + m)


# ---------------------------------------------------------------- arrays

def grid_lines(v, step):
    out = []
    for x in v:
        if not out or x - out[-1] > step / 4:
            out.append(x)
    return out


def mode(vals):
    return Counter(vals).most_common(1)[0][0] if vals else None


def arr_geo(h, ref, cen):
    b = board(h)
    fid = next(i for i, f in enumerate(b["fps"]) if f["ref"] == ref)
    pads = [i for i, p in enumerate(b["pads"]) if p["fp"] == fid and p["attr"].lower() == "smd"]
    pts = [(b["pads"][i]["x"], b["pads"][i]["y"]) for i in pads]
    x0, x1 = min(x for x, _ in pts), max(x for x, _ in pts)
    y0, y1 = min(y for _, y in pts), max(y for _, y in pts)
    nn = sorted(min(math.dist(a, q) for j, q in enumerate(pts) if j != i) for i, a in enumerate(pts))
    dnn = int(nn[len(nn) // 2])
    xs, ys = sorted({x for x, _ in pts}), sorted({y for _, y in pts})
    px = min(xs[i + 1] - xs[i] for i in range(len(xs) - 1) if xs[i + 1] - xs[i] > 1000)
    py = min(ys[i + 1] - ys[i] for i in range(len(ys) - 1) if ys[i + 1] - ys[i] > 1000)
    g = dnn // 2 + 500_000
    reg = [x0 - g, y0 - g, x1 + g, y1 + g]
    for r in b["regions"]:
        if r["name"] == "array:" + ref:
            for poly in r["polys"]:
                for ring in poly:
                    for x, y in ring:
                        reg = [min(reg[0], x), min(reg[1], y), max(reg[2], x), max(reg[3], y)]
    lay = Counter(rec["layer"] for i in pads for rec in b["pads"][i]["cu"])
    ball_layer = lay.most_common(1)[0][0]
    routing = [i for i, la in enumerate(b["layers"]) if la["role"] == "S"]
    ends = [e for r in cen if r["board"] == h and r["hesc"] > 0 for e in r["ends"] if e["fp"] == ref]
    w = mode([e["w_cls"] for e in ends])
    clr = mode([e["clr"] for e in ends])
    gaps = []
    for r in cen:
        if r["board"] == h and r["hesc"] > 0 and any(e["fp"] == ref for e in r["ends"]) and r.get("gap"):
            lo, opt = r["gap"][0], r["gap"][1]
            fl = (lo + 2000) if (lo is not None and opt is not None and lo < opt) else (opt if opt is not None else
                                                                                       (lo + 2000 if lo is not None else 0))
            gaps.append(max(fl, clr))
    pair_form = h == "H38"
    gap = mode(gaps) if pair_form else 0
    half = (w + gap / 2.0) if pair_form else w / 2.0
    return {"h": h, "ref": ref, "fid": fid, "pads": pads, "box": (x0, y0, x1, y1), "dnn": dnn, "px": px, "py": py,
            "gx": grid_lines(xs, px), "gy": grid_lines(ys, py), "reg": reg, "ball_layer": ball_layer,
            "routing": routing, "w": w, "clr": clr, "gap": gap, "half": half,
            "form": ("class pair %d + %d + %d nm" % (w, gap, w)) if pair_form else ("one track %d nm" % w)}


def lanes_of(geo):
    x0, y0, x1, y1 = geo["box"]
    px, py, reg = geo["px"], geo["py"], geo["reg"]
    out = []
    for l in geo["routing"]:
        ball = l == geo["ball_layer"]
        for side in SIDES:
            if side in ("x0", "x1"):
                sg = 1 if side == "x0" else -1
                xb, xe = (x0, reg[0]) if side == "x0" else (x1, reg[2])
                if ball:
                    xs_ = xb + sg * px
                    for k in range(len(geo["gy"]) - 1):
                        yg = (geo["gy"][k] + geo["gy"][k + 1]) / 2.0
                        out.append((side, l, (xs_, yg), (xe, yg)))
                else:
                    xs_ = xb + sg * px / 2.0
                    for yk in geo["gy"]:
                        out.append((side, l, (xs_, yk), (xe, yk)))
            else:
                sg = 1 if side == "y0" else -1
                yb, ye = (y0, reg[1]) if side == "y0" else (y1, reg[3])
                if ball:
                    ys_ = yb + sg * py
                    for k in range(len(geo["gx"]) - 1):
                        xg = (geo["gx"][k] + geo["gx"][k + 1]) / 2.0
                        out.append((side, l, (xg, ys_), (xg, ye)))
                else:
                    ys_ = yb + sg * py / 2.0
                    for xk in geo["gx"]:
                        out.append((side, l, (xk, ys_), (xk, ye)))
    return out


def statics_near(geo, margin=3_000_000):
    b = board(geo["h"])
    q = geo["reg"]
    st = defaultdict(list)  # layer -> [(shape, clr, bb)]
    for p in b["pads"]:
        if abs(p["x"] - (q[0] + q[2]) / 2) > (q[2] - q[0]) / 2 + margin or abs(p["y"] - (q[1] + q[3]) / 2) > (q[3] - q[1]) / 2 + margin:
            continue
        for rec in p["cu"]:
            st[rec["layer"]].append((rec["shape"], rec["clr"], shape_bb(rec["shape"])))
    for rec in b.get("graphics", []):
        bb = shape_bb(rec["shape"])
        if bb_hit(bb, q, margin):
            st[rec["layer"]].append((rec["shape"], rec["clr"], bb))
    for k in b.get("keepouts", []):
        if "T" not in (k["flags"] or ""):
            continue
        s = ("G", 0, k["poly"])
        bb = shape_bb(s)
        if bb_hit(bb, q, margin):
            for l in k["layers"]:
                st[l].append((s, 0, bb))
    return st


def lane_states(geo, rt):
    st = statics_near(geo)
    tr = defaultdict(list)
    for t in rt["tracks"]:
        tr[t["layer"]].append(t)
    hw, clr = geo["half"], geo["clr"]
    res = []
    for side, l, a, b in lanes_of(geo):
        lb = (min(a[0], b[0]), min(a[1], b[1]), max(a[0], b[0]), max(a[1], b[1]))
        state = "free"
        for s, c, bb in st.get(l, ()):
            m = hw + max(clr, c)
            if bb_hit(bb, lb, m) and seg_shape(a, b, s) < m:
                state = "closed"
                break
        if state == "free":
            for t in tr.get(l, ()):
                m = hw + clr + t["width"] / 2.0
                tb = (min(t["a"][0], t["b"][0]), min(t["a"][1], t["b"][1]), max(t["a"][0], t["b"][0]), max(t["a"][1], t["b"][1]))
                if bb_hit(tb, lb, m) and seg_seg(a, b, t["a"], t["b"]) < m:
                    state = "holding"
                    break
        if state == "free":
            for v in rt["vias"]:
                m = hw + clr + v["dia"] / 2.0
                if bb_hit((v["x"], v["y"], v["x"], v["y"]), lb, m) and pt_seg(v["x"], v["y"], a, b) < m:
                    state = "holding"
                    break
        res.append((side, l, state))
    return res


# ---------------------------------------------------------------- the numbers

def n1(cen):
    print("== 1. Clean sets across arms (array-end pairs, clean = status=clean and open=0)")
    for h in BOARDS:
        A = {r["pname"] for r in cen if r["board"] == h and r["hesc"] > 0}
        sets = {}
        for arm in ARMS:
            tx = arm_text(arm, h, "txt")
            if tx is None:
                print("  %s %s: no stored run" % (h, arm[0]))
                continue
            sets[arm[0]] = {x["p"] for x in pairs_of(tx) if x["p"] in A and is_clean(x["kv"])}
        print("  %s, %d array-end pairs: %s" % (h, len(A), ", ".join("%s %d" % (k, len(v)) for k, v in sets.items())))
        for label, names in (("all arms read", list(sets)), ("without spx", [k for k in sets if k != "spx"])):
            if not names:
                continue
            U = set().union(*(sets[k] for k in names))
            inter = set.intersection(*(sets[k] for k in names))
            best = max(len(sets[k]) for k in names)
            print("    %s (%s): best arm %d (%s), union %d, clean in every arm %d, clean in none %d" % (
                label, ",".join(names), best, ",".join(k for k in names if len(sets[k]) == best), len(U), len(inter),
                len(A - U)))


def n2():
    print("== 2. Copper per layer under spa (m1\\sp2b)")
    for h in BOARDS:
        b = board(h)
        rt = spa_routes(h)
        n, mm = Counter(), defaultdict(float)
        for t in rt["tracks"]:
            n[t["layer"]] += 1
            mm[t["layer"]] += math.dist(t["a"], t["b"]) / 1e6
        print("  %s: %s; vias %d" % (h, "; ".join("L%d %s (%s) %d tracks %.1f mm" % (
            i, la["name"], la["role"], n[i], mm[i]) for i, la in enumerate(b["layers"])), len(rt["vias"])))


def n3(geos, rts):
    print("== 3. Lanes per side and routing layer (all / closed by static copper / holding spa copper / free)")
    free = {}
    for (h, ref), geo in geos.items():
        b = board(h)
        st = lane_states(geo, rts[h])
        cnt = Counter((s, l, x) for s, l, x in st)
        print("  %s %s: pitch %d x %d nm, d_nn %d, pad box %s, region %s, ball layer L%d %s, form %s, clearance %d" % (
            h, ref, geo["px"], geo["py"], geo["dnn"], geo["box"], tuple(int(v) for v in geo["reg"]), geo["ball_layer"],
            b["layers"][geo["ball_layer"]]["name"], geo["form"], geo["clr"]))
        for l in geo["routing"]:
            kind = "ball layer, gates" if l == geo["ball_layer"] else "other layer, under rows"
            row = []
            for s in SIDES:
                a = sum(cnt[(s, l, x)] for x in ("closed", "holding", "free"))
                row.append("%s %d/%d/%d/%d" % (s, a, cnt[(s, l, "closed")], cnt[(s, l, "holding")], cnt[(s, l, "free")]))
                free[(h, ref, s, l)] = cnt[(s, l, "free")]
            tot = [sum(cnt[(s, l, x)] for s in SIDES) for x in ("closed", "holding", "free")]
            print("    L%d %s (%s): %s | all %d: closed %d, holding %d, free %d" % (
                l, b["layers"][l]["name"], kind, "  ".join(row), sum(tot), tot[0], tot[1], tot[2]))
    return free


def end_positions(b, geo, pn, nn, k):
    """The k-th closest disjoint P-N ball pair of nets pn / nn on the array (k = 0 for the first end there)."""
    P = [i for i in geo["pads"] if b["pads"][i]["net"] == pn]
    N = [i for i in geo["pads"] if b["pads"][i]["net"] == nn]
    used, out = set(), []
    pos = lambda q: (b["pads"][q]["x"], b["pads"][q]["y"])  # noqa: E731
    while len(out) <= k:
        c = [(math.dist(pos(x), pos(y)), x, y) for x in P for y in N if x not in used and y not in used]
        if not c:
            return None
        _, x, y = min(c)
        used |= {x, y}
        out.append(((pos(x)[0] + pos(y)[0]) / 2.0, (pos(x)[1] + pos(y)[1]) / 2.0))
    return out[k]


def n4(geos, free):
    print("== 4. Unescaped ends (letter 0 or -) under spa against free lanes on their two nearest sides")
    for h in BOARDS:
        b = board(h)
        idx = {n["name"]: i for i, n in enumerate(b["nets"])}
        tot_ends, unesc, none, dist = 0, 0, 0, Counter()
        per = Counter()
        for x in pairs_of(arm_text(SPA, h, "txt")):
            kv = x["kv"]
            if not kv.get("esc_at"):
                continue
            ats = kv["esc_at"].split(",")
            lets = kv.get("esc", "0/0/").split("/")[-1]
            seen = Counter()
            for j, fp in enumerate(ats):
                if (h, fp) not in geos:
                    continue
                geo = geos[(h, fp)]
                tot_ends += 1
                k = seen[fp]
                seen[fp] += 1
                L = lets[j] if j < len(lets) else "?"
                if L not in "0-":
                    continue
                unesc += 1
                e = end_positions(b, geo, idx.get(x["p"]), idx.get(x["n"]), k)
                if e is None:
                    per[(fp, "no ball pair found")] += 1
                    continue
                x0, y0, x1, y1 = geo["box"]
                ds = {"x0": e[0] - x0, "x1": x1 - e[0], "y0": e[1] - y0, "y1": y1 - e[1]}
                two = sorted(SIDES, key=lambda s: (ds[s], SIDES.index(s)))[:2]
                f = sum(free.get((h, fp, s, l), 0) for s in two for l in geo["routing"])
                dist["0" if f == 0 else ("1-2" if f <= 2 else ("3-5" if f <= 5 else "6+"))] += 1
                if f == 0:
                    none += 1
                    per[(fp, "none")] += 1
                per[(fp, "unescaped")] += 1
        full, room = READ4[h]
        reading = ("half or more with none: the two layers are full at the arrays" if none >= full else
                   ("a quarter or fewer: the room is there and order wastes it" if none <= room else "between: both"))
        print("  %s: array ends %d, unescaped %d; with no free lane on their two nearest sides %d; free lanes %s; per array %s" % (
            h, tot_ends, unesc, none, dict(sorted(dist.items())), dict(sorted(per.items()))))
        print("    reading (Fable, written before the run; %s full >= %d, room <= %d): %s" % (h, full, room, reading))


def kuhn(needs, open_s, live):
    mate_s, mate_b = {}, {}

    def aug(bi, seen):
        for s in needs[bi]["sites"]:
            if s not in open_s or s in seen:
                continue
            seen.add(s)
            o = mate_s.get(s)
            if o is None or aug(o, seen):
                mate_s[s] = bi
                mate_b[bi] = s
                return True
        return False

    for bi in range(len(needs)):
        if live[bi]:
            aug(bi, set())
    return mate_b


def n5(geos, rts):
    print("== 5. Sites after spa (pair_esc.rs's site model, read on the routes)")
    for (h, ref), geo in geos.items():
        b = board(h)
        rt = rts[h]
        x0, y0, x1, y1 = geo["box"]
        px, py = geo["px"], geo["py"]
        through = next((i for i, s in enumerate(b["spans"]) if s["kind"] == "through"), 0)
        vr = {(r["cls"], r["sid"]): r for r in b["viarules"]}
        key = lambda x, y: (int((x + 5000) // 10000), int((y + 5000) // 10000))  # noqa: E731
        sites = {}
        for i in geo["pads"]:
            p = b["pads"][i]
            for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                s = (p["x"] + sx * px / 2.0, p["y"] + sy * py / 2.0)
                if x0 < s[0] < x1 and y0 < s[1] < y1:
                    sites.setdefault(key(*s), s)
        srad = defaultdict(int)
        needs = []
        for i in geo["pads"]:
            p = b["pads"][i]
            net = p["net"]
            if net <= 0 or b["nets"][net]["kind"] == "X" or p.get("free"):
                continue
            dep = int(round(min(p["x"] - x0, x1 - p["x"], p["y"] - y0, y1 - p["y"]) / max(geo["dnn"], 1)))
            if dep < 1:
                continue
            r = vr.get((b["nets"][net]["cls"], through))
            if r is None:
                continue
            rc = (r["dia"] + 1) // 2 + r["clr"]
            ss = []
            for sx, sy in ((1, 1), (1, -1), (-1, 1), (-1, -1)):
                k = key(p["x"] + sx * px / 2.0, p["y"] + sy * py / 2.0)
                if k in sites:
                    ss.append(k)
                    srad[k] = max(srad[k], rc)
            needs.append({"pad": i, "net": net, "sites": ss, "z": b["nets"][net]["kind"] == "Z"})
        all_open = set(sites)
        m0 = kuhn(needs, all_open, [True] * len(needs))
        served0 = set(m0)
        # the pair owning each net, and its letters at this array
        pairs = pairs_of(arm_text(SPA, h, "txt"))
        idx = {n["name"]: i for i, n in enumerate(b["nets"])}
        own = {}
        for x in pairs:
            for nm in (x["p"], x["n"]):
                if nm in idx:
                    own[idx[nm]] = x
        with_cu = {t["net"] for t in rt["tracks"]} | {v["net"] for v in rt["vias"]}
        kept_nets = set()
        for x in pairs:
            ns = {idx.get(x["p"]), idx.get(x["n"])}
            if ns & with_cu:
                kept_nets |= {n for n in ns if n is not None}

        def cat(net):
            x = own.get(net)
            if x is None:
                return "other"
            kv = x["kv"]
            try:
                fb = int(kv.get("fallbacks", "0") or 0)
            except ValueError:
                fb = 0
            if kv.get("routed") == "0" or fb > 0:
                return "single-net fallback"
            ats = kv.get("esc_at", "").split(",") if kv.get("esc_at") else []
            lets = kv.get("esc", "0/0/").split("/")[-1]
            ls = [lets[j] for j, fp in enumerate(ats) if fp == ref and j < len(lets)]
            if not ls:
                return "trunk"
            esc = [c for c in ls if c not in "0-"]
            return ("escape " + esc[0]) if esc else "pair from the balls"

        closers = defaultdict(set)
        q = geo["reg"]
        for t in rt["tracks"]:
            tb = (min(t["a"][0], t["b"][0]), min(t["a"][1], t["b"][1]), max(t["a"][0], t["b"][0]), max(t["a"][1], t["b"][1]))
            if not bb_hit(tb, q, 1_000_000):
                continue
            for k, s in sites.items():
                if srad[k] > 0 and pt_seg(s[0], s[1], t["a"], t["b"]) - (t["width"] + 1) // 2 < srad[k]:
                    closers[k].add(cat(t["net"]))
        for v in rt["vias"]:
            if not bb_hit((v["x"], v["y"], v["x"], v["y"]), q, 1_000_000):
                continue
            for k, s in sites.items():
                if srad[k] > 0 and math.hypot(s[0] - v["x"], s[1] - v["y"]) - (v["dia"] + 1) // 2 < srad[k]:
                    closers[k].add(cat(v["net"]))
        open_s = all_open - set(closers)
        live = [bi in served0 and needs[bi]["net"] not in kept_nets for bi in range(len(needs))]
        m1 = kuhn(needs, open_s, live)
        lost = [bi for bi in range(len(needs)) if live[bi] and bi not in m1]
        by_cat = Counter(c for k in closers for c in closers[k])
        lost_by = Counter(" + ".join(sorted({c for k in needs[bi]["sites"] if k in closers for c in closers[k]})) or "-"
                          for bi in lost)
        nz = lambda bs: sum(1 for bi in bs if needs[bi]["z"])  # noqa: E731
        print("  %s %s: sites %d; balls needing a site %d (power / ground %d); served at the start %d (power / ground %d)" % (
            h, ref, len(sites), len(needs), nz(range(len(needs))), len(served0), nz(served0)))
        print("    after spa: sites closed %d, by the pair owning the copper (a site may count under several): %s" % (
            len(closers), dict(sorted(by_cat.items()))))
        print("    balls of pairs with copper (left the model) %d; still served %d (power / ground %d); lost %d (power / ground %d)" % (
            sum(1 for bi in range(len(needs)) if bi in served0 and needs[bi]["net"] in kept_nets), len(m1), nz(m1), len(lost), nz(lost)))
        print("    lost balls by what closed their sites: %s" % dict(sorted(lost_by.items())))
    for h in BOARDS:
        print("  %s router STAT pair_esc_site_lost under spa: %s" % (h, rts[h]["stats"].get("pair_esc_site_lost", "-")))


def main():
    cen = json.load(open(CEN, encoding="utf-8"))
    print("R0 (ITEM12_NEXT_FABLE.md section 2): read-only, stored files; boards classgap_boards_off (S0 fc51a6a, interim "
          "layer roles); spa = m1\\sp2b (router 926862a). HT, probe context: travels with the merged-roles probe on H37.")
    n1(cen)
    n2()
    geos = {(h, ref): arr_geo(h, ref, cen) for h, ref in ARRAYS}
    rts = {h: spa_routes(h) for h in BOARDS}
    free = n3(geos, rts)
    n4(geos, free)
    n5(geos, rts)
    print("R0 done")


if __name__ == "__main__":
    main()
