"""Item 12 read-outs for SPLIT and XSITE arms (coordinator 11-15; design\\ITEM12_DECISION.md steps 1-2):
  python split_read.py <boards_dir> <dir> <tag> [boards]
Per board and in total:
- pairs with array ends by A's classes (ITEM12_A.md 1.1), clean of all:
    S1 = every end shallow (ring 0-1) and at least one across or diagonal; S2 = every end shallow and along;
    S3 = at least one deep end.
  An end is the closest P-N ball pair of an array (axis_count.py's rule: array = array_fps's test, depth = the
  shallower ball's ring, axis against the nearest pad-box edge).
- escapes made by letter (n E1, v E2, s E3) and `s` per array (esc_at=), when the report has them; and per array and
  axis kind (across, diagonal, along), the pairs' ends at rings 0-1 and how many of them `s` escaped;
- cfail esc:<reason> counts of the unclean pairs with array ends;
- XSITE: xs / xs_near summed; LYR: unclean pairs with array ends by lyr= (fewest free layers at the gate);
- STAT lines pair_esc_split_* and pair_esc_site_lost (C1, balls dropped from the site model).
"""
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))


def is_array(pts):
    if len(pts) < 30:
        return False
    xs, ys = sorted({x for x, _ in pts}), sorted({y for _, y in pts})
    if len(xs) < 5 or len(ys) < 5:
        return False
    pitch = lambda v: min((v[i + 1] - v[i] for i in range(len(v) - 1) if v[i + 1] - v[i] > 1000), default=0)  # noqa: E731
    px, py = pitch(xs), pitch(ys)
    if 0 < px <= 1_600_000 and 0 < py <= 1_600_000:
        def near(a, dx, dy):
            return any(abs(q[0] - a[0] - dx) <= px // 4 and abs(q[1] - a[1] - dy) <= py // 4 for q in pts)
        inner = sum(1 for a in pts if (near(a, px, 0) and near(a, -px, 0) and near(a, 0, py) and near(a, 0, -py))
                    or (near(a, px, py) and near(a, -px, py) and near(a, px, -py) and near(a, -px, -py)))
        if inner >= 9:
            return True
    nnd = Counter()
    for i, a in enumerate(pts):
        m = min(math.dist(a, q) for j, q in enumerate(pts) if j != i)
        nnd[round(m / 10_000.0) * 10_000] += 1
    r0 = max(nnd.items(), key=lambda kv: (kv[1], -kv[0]))[0]
    if r0 <= 0 or r0 > 1_600_000:
        return False
    inner = 0
    for a in pts:
        quad = [False] * 4
        for q in pts:
            dx, dy = q[0] - a[0], q[1] - a[1]
            if (dx, dy) == (0, 0) or math.dist(a, q) > 1.5 * r0:
                continue
            quad[int(((math.degrees(math.atan2(dy, dx)) % 360.0 + 45.0) % 360.0) / 90.0) % 4] = True
        inner += all(quad)
    return inner >= 9


def ends_of(b, arr, pads_of, pn, nn_):
    out = []
    for fp, (dnn, box) in arr.items():
        P = [q for q in pads_of[pn] if b["pads"][q]["fp"] == fp]
        N = [q for q in pads_of[nn_] if b["pads"][q]["fp"] == fp]
        if not P or not N:
            continue
        pos = lambda q: (b["pads"][q]["x"], b["pads"][q]["y"])  # noqa: E731
        qp, qn = min(((x, y) for x in P for y in N), key=lambda t: math.dist(pos(t[0]), pos(t[1])))
        a, e = pos(qp), pos(qn)

        def edges(p):
            ds = {"x0": p[0] - box[0], "x1": box[2] - p[0], "y0": p[1] - box[1], "y1": box[3] - p[1]}
            m = min(ds.values())
            return m, [k for k, v in ds.items() if v - m < dnn / 4]
        da, ea = edges(a)
        de, ee = edges(e)
        m, es = (da, ea) if da <= de else (de, ee)
        depth = round(m / dnn)
        vx, vy = abs(e[0] - a[0]), abs(e[1] - a[1])
        kinds = set()
        for k in es:
            nx = k.startswith("x")
            if (vx < vy / 4 and not nx) or (vy < vx / 4 and nx):
                kinds.add("across")
            elif (vy < vx / 4 and not nx) or (vx < vy / 4 and nx):
                kinds.add("along")
            else:
                kinds.add("diagonal")
        kind = "along" if "along" in kinds else ("across" if "across" in kinds else "diagonal")
        out.append((b["fps"][fp]["ref"], depth, kind))
    return out


bd_root, rdir, tag = sys.argv[1], sys.argv[2], sys.argv[3]
boards = sys.argv[4].split(",") if len(sys.argv) > 4 else ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
tot = Counter()
for h in boards:
    txt = os.path.join(rdir, "%s_%s.txt" % (h, tag))
    if not os.path.exists(txt):
        print("%s: missing" % h)
        continue
    d = [x for x in os.listdir(bd_root) if x.startswith(h + "_")][0]
    b = pcbr_io.read_board(os.path.join(bd_root, d, "board.pcbr"))
    per_fp = defaultdict(list)
    for i, p in enumerate(b["pads"]):
        if p["attr"] == "smd":
            per_fp[p["fp"]].append(i)
    arr = {}
    for fp, ps in per_fp.items():
        pts = [(b["pads"][q]["x"], b["pads"][q]["y"]) for q in ps]
        if not is_array(pts):
            continue
        nn = sorted(min(math.dist(a, c) for j, c in enumerate(pts) if j != i) for i, a in enumerate(pts))
        arr[fp] = (max(nn[len(nn) // 2], 1), (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts)))
    pads_of = defaultdict(list)
    for i, p in enumerate(b["pads"]):
        if p["fp"] in arr:
            pads_of[p["net"]].append(i)
    c = Counter()
    s_at = Counter()
    g_at = Counter()
    kind_n, kind_s = Counter(), Counter()
    for ln in open(txt, encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        kv = dict(x.split("=", 1) for x in t[5:] if "=" in x)
        if kv.get("status") == "nothing":
            continue
        ends = ends_of(b, arr, pads_of, int(t[1]), int(t[2]))
        if not ends:
            continue
        ok = kv.get("status") == "clean" and kv.get("open", "0") == "0"
        if any(dp > 1 for _, dp, _ in ends):
            cl = "S3"
        elif any(k != "along" for _, _, k in ends):
            cl = "S1"
        else:
            cl = "S2"
        c[cl] += 1
        c[cl + "c"] += ok
        esc = kv.get("esc", "0/0/-").split("/")
        letters = esc[2] if len(esc) > 2 else "-"
        for ch in letters:
            if ch in "nvsg":
                c["made_" + ch] += 1
        # step 2's rule: pairs with an `s` end that finish dirty:unc (4 or more move `exit`'s target)
        if "g" in letters:  # step 3b (GATE): pairs with a `g` end
            c["g_pairs"] += 1
            c["g_clean"] += ok
        if "s" in letters:
            c["s_pairs"] += 1
            c["s_clean"] += ok
            c["s_dirty_unc"] += kv.get("status", "").startswith("dirty:unc1")
        refs = kv.get("esc_at", "").split(",") if kv.get("esc_at") else []
        let_at = {}
        for ch, r in zip(letters, refs):
            let_at.setdefault(pcbr_io.dec(r), ch)
            if ch == "s":
                s_at[pcbr_io.dec(r)] += 1
            if ch == "g":
                g_at[pcbr_io.dec(r)] += 1
        # per array and axis kind, the ends at rings 0-1 and those escaped by `s` (step 2's mechanism line)
        for ref, dp, k in ends:
            if dp <= 1:
                kind_n[(ref, k)] += 1
                kind_s[(ref, k)] += let_at.get(ref) == "s"
        c["xs"] += int(kv.get("xs", "0"))
        c["xs_near"] += int(kv.get("xs_near", "0"))
        if not ok:
            cf = kv.get("cfail", "-")
            if cf.startswith("esc:"):
                c["why_" + cf[4:]] += 1
            ly = kv.get("lyr")
            if ly:
                c["lyr_" + ly.split("/")[0]] += 1
    st = {}
    rts = os.path.join(rdir, "%s_%s.routes" % (h, tag))
    if os.path.exists(rts):
        for ln in open(rts, encoding="utf-8"):
            t = ln.split()
            if len(t) >= 3 and t[0] == "STAT" and (t[1].startswith("pair_esc_split") or t[1].startswith("pair_esc_gate") or t[1] == "pair_esc_site_lost"):
                st[t[1]] = t[2]
    tot.update(c)
    print("%s: S1 %d / %d | S2 %d / %d | S3 %d / %d | made n %d v %d s %d g %d | xs %d xs_near %d | s per array %s | unclean esc: %s | unclean lyr %s | %s" % (
        h, c["S1c"], c["S1"], c["S2c"], c["S2"], c["S3c"], c["S3"], c["made_n"], c["made_v"], c["made_s"], c["made_g"], c["xs"], c["xs_near"],
        dict(s_at), {k[4:]: v for k, v in c.items() if k.startswith("why_")}, {k[4:]: v for k, v in c.items() if k.startswith("lyr_")},
        " ".join("%s=%s" % kv for kv in sorted(st.items()))))
    if c["g_pairs"]:
        print("   pairs with a `g` end: %d, clean %d; `g` per array %s" % (c["g_pairs"], c["g_clean"], dict(g_at)))
    if c["s_pairs"]:
        print("   pairs with an `s` end: %d, clean %d, dirty:unc %d" % (c["s_pairs"], c["s_clean"], c["s_dirty_unc"]))
    if refs_seen := sorted({r for r, _ in kind_n}):
        print("   rings 0-1, `s` of ends by array and axis: " + "; ".join(
            "%s %s" % (r, " ".join("%s %d/%d" % (k, kind_s[(r, k)], kind_n[(r, k)]) for k in ("across", "diagonal", "along") if kind_n[(r, k)]))
            for r in refs_seen))
print("all: S1 %d / %d | S2 %d / %d | S3 %d / %d | made n %d v %d s %d g %d | xs %d xs_near %d | unclean esc: %s | unclean lyr %s | s pairs %d clean %d dirty:unc %d | g pairs %d clean %d" % (
    tot["S1c"], tot["S1"], tot["S2c"], tot["S2"], tot["S3c"], tot["S3"], tot["made_n"], tot["made_v"], tot["made_s"], tot["made_g"], tot["xs"], tot["xs_near"],
    {k[4:]: v for k, v in tot.items() if k.startswith("why_")}, {k[4:]: v for k, v in tot.items() if k.startswith("lyr_")},
    tot["s_pairs"], tot["s_clean"], tot["s_dirty_unc"], tot["g_pairs"], tot["g_clean"]))
