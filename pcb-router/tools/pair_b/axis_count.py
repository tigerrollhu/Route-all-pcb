"""Array ends of diff pairs by the P-N axis against the escape direction (coordinator 11-15, PE1 on the new S0 set).
  python axis_count.py <boards_dir> <report_dir> <tag> [boards]
For each PAIR line of <report_dir>/<H>_<tag>.txt, each array whose pads hold a P pad and an N pad of the pair (array =
a footprint with >= 30 SMD pads in >= 5 distinct columns and rows, array_fps's first tests), the pair of balls
nearest each other. Depth = the shallower
ball's ring (distance to the pad-centre box in ball steps d_nn, the median nearest-pad distance). Escape direction =
the outward normal(s) of the nearest box edge(s) of the shallower ball. The P-N axis is
  along: parallel to the escape edge (the coupled pair leaves straight out, perpendicular to it),
  across: along the escape direction (P and N in different rows; a coupled pair can only leave between the rows),
  diagonal: neither.
A corner ball (two nearest edges) is "along" when the axis is parallel to either edge.
"""
import math
import os
import sys
from collections import Counter, defaultdict

sys.path.insert(0, r"D:\fuether\pcb-route\router\py")
import pcbr_io  # noqa: E402

def is_array(pts):
    """pair.rs array_fps: >= 30 SMD pads in >= 5 distinct columns and rows; a grid (pitches <= 1.6 mm, >= 9 pads with
    all four axis or all four diagonal neighbours) or an irregular ball field (r0 = the most common nearest-neighbour
    distance in 10 um bins, <= 1.6 mm; >= 9 pads with a neighbour within 1.5 r0 in each quadrant)."""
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
            ang = math.degrees(math.atan2(dy, dx)) % 360.0
            quad[int(((ang + 45.0) % 360.0) / 90.0) % 4] = True
        inner += all(quad)
    return inner >= 9


bd_root, rdir, tag = sys.argv[1], sys.argv[2], sys.argv[3]
boards = sys.argv[4].split(",") if len(sys.argv) > 4 else ["H37", "H38", "H39", "H40", "H41", "H42", "H43"]
tot = Counter()
for h in boards:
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
        dnn = max(nn[len(nn) // 2], 1)
        box = (min(x for x, _ in pts), min(y for _, y in pts), max(x for x, _ in pts), max(y for _, y in pts))
        arr[fp] = (dnn, box)
    pads_of = defaultdict(list)
    for i, p in enumerate(b["pads"]):
        if p["fp"] in arr:
            pads_of[p["net"]].append(i)
    c = Counter()
    for ln in open(os.path.join(rdir, "%s_%s.txt" % (h, tag)), encoding="utf-8"):
        t = ln.split()
        if not t or t[0] != "PAIR":
            continue
        pn, nn_ = int(t[1]), int(t[2])
        for fp, (dnn, box) in arr.items():
            P = [q for q in pads_of[pn] if b["pads"][q]["fp"] == fp]
            N = [q for q in pads_of[nn_] if b["pads"][q]["fp"] == fp]
            if not P or not N:
                continue
            qp, qn = min(((a, c) for a in P for c in N), key=lambda x: math.dist((b["pads"][x[0]]["x"], b["pads"][x[0]]["y"]), (b["pads"][x[1]]["x"], b["pads"][x[1]]["y"])))
            a = (b["pads"][qp]["x"], b["pads"][qp]["y"])
            e = (b["pads"][qn]["x"], b["pads"][qn]["y"])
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
                normal_x = k.startswith("x")
                if (vx < vy / 4 and not normal_x) or (vy < vx / 4 and normal_x):
                    kinds.add("across")
                elif (vy < vx / 4 and not normal_x) or (vx < vy / 4 and normal_x):
                    kinds.add("along")
                else:
                    kinds.add("diagonal")
            kind = "along" if "along" in kinds else ("across" if "across" in kinds else "diagonal")
            ring = "r0-1" if depth <= 1 else "deep"
            c[(kind, ring)] += 1
            c[kind] += 1
            if os.environ.get("AXIS_LIST") == "1":
                print("   %s %s depth %d %s" % (h, pcbr_io.dec(t[3])[-28:], depth, kind))
    tot.update(c)
    print("%s: ends %d | along %d (r0-1 %d) | across %d (r0-1 %d) | diagonal %d (r0-1 %d)" % (
        h, c["along"] + c["across"] + c["diagonal"], c["along"], c[("along", "r0-1")], c["across"], c[("across", "r0-1")], c["diagonal"], c[("diagonal", "r0-1")]))
print("all: ends %d | along %d (r0-1 %d) | across %d (r0-1 %d) | diagonal %d (r0-1 %d)" % (
    tot["along"] + tot["across"] + tot["diagonal"], tot["along"], tot[("along", "r0-1")], tot["across"], tot[("across", "r0-1")], tot["diagonal"], tot[("diagonal", "r0-1")]))
