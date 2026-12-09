"""PCBR_SNAP_FINAL (director 11-25): KiCad's track_dangling items of the signed board, fixed without new copper.

  KiCad python:  python snap_final.py --kicad-plan <out.kicad_pcb> <drc.json> <plan.json>
                 (pipeline._snap_final starts it as the KiCad step "snap_plan" through kicad_step.run)
  router side:   apply_plan_routes(routes text, board, plan items) -> the edited routes text (pipeline._snap_final)

KiCad's dangling test looks at a track's two end points; our model (and KiCad's own connectivity) count copper that
overlaps. On H31 5 of KiCad's 8 track_dangling ends lie outside the same-net copper they overlap (6.25-100 um), and 3
are short tracks with both end points inside same-net copper (kdangle, 11-25). The plan, per track_dangling item (a
track of the board, found by its uuid; arcs and vias are left alone):
  move  - every end point that is not inside same-net copper lies within the track's half width of some (its copper
          overlaps): that end point moves onto the nearest such item: a track's nearest end point when it is within
          both half widths (KiCad's anchor), else its centre line's nearest point; a via's centre; a pad's or a zone
          fill's nearest inside point (72 directions, radius from the distance up). Only those end points move; the
          move is at most the track's width and never makes the track zero length;
  drop  - both end points inside same-net copper: the track is covered by that copper ("common": one item holds both
          ends; otherwise the two ends' items are listed) and is dropped; the sign-off's keep rule decides. Also a
          stub ("stub"): one end point outside, and the nearest copper it touches is an item its other end point lies
          in (moved onto it, the track would be such a covered one: on H31 all 5 overlap ends were of this kind);
          A dead end ("dead"): an end point with no same-net copper within its half width; the track is a leaf
          and is dropped, unless an end point of other same-net copper (a track's or arc's end, a via's or pad's
          centre) lies in it besides the copper its anchored end lies in (a bridge: not planned). On H31 the 8 drops
          left 4 such dead ends, the branches the dropped stubs had closed into small loops (loops have no end for
          the trim; KiCad's end test sees them): pipeline._snap_final plans again on the kept board (SNAP_ROUNDS);
  none  - a dead end that is a bridge, or a move check failed (the reason in "why").
No geometry is printed; plan.json holds the items (net, layer, width, the end points in nm, the new point) and counts.

PCBR_SNAP_OCTFIX (director 11-26, rulings d4088567 / 90b9fdf6; on by default since SNAPTAG, PCBR_SNAP_OCTFIX=0 off;
pipeline passes octfix=True when on; this module's own default stays octfix=False): a move's target is in
general off the track's own direction, so the moved track can be neither 0, 45 nor 90 degrees, and `pcbr` refuses the
file ("track not octilinear or zero length", rs/src/routes.rs; SNAP's trimfinal pass stopped with rc 3 on 6 Q3bA4
boards). With octfix, apply_plan_routes writes only T records pcbr reads: a moved track that is not octilinear (flag H
excepted, as in the parser) becomes two octilinear records (octilinear_split: the unmoved end keeps the track's direction
to a corner on the track's line, then one 45- or 90-degree jog onto the new end point; the jog record goes right after the
file's last T record, so no ARC record's chords move), or, when no such pair exists, the move is not applied ("not
octilinear after the move"). Two more STAT lines then: snapfinal_octfix_split, snapfinal_octfix_refused. Off: every byte
as before.
"""
import json
import math
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
HARNESS = os.path.normpath(os.path.join(HERE, "..", "..", "harness"))   # kquiet (as signoff.py / s6_local.py)
for _p in (HARNESS, HERE):
    if _p not in sys.path:
        sys.path.insert(0, _p)

N_DIRS = 72
RADIUS_STEPS_NM = (1000, 2000, 5000, 10000, 20000, 50000, 100000)


# ---------------------------------------------------------------- pure geometry (tested without KiCad)
def nearest_on_segment(p, a, b):
    """The point of segment a-b nearest to p (integer nm, rounded)."""
    ax, ay = a
    dx, dy = b[0] - ax, b[1] - ay
    L2 = dx * dx + dy * dy
    if L2 == 0:
        return (ax, ay)
    t = ((p[0] - ax) * dx + (p[1] - ay) * dy) / float(L2)
    t = 0.0 if t < 0 else (1.0 if t > 1 else t)
    return (int(round(ax + t * dx)), int(round(ay + t * dy)))


def dist(p, q):
    return math.hypot(p[0] - q[0], p[1] - q[1])


def track_target(p, a, b, w_self, w_other):
    """The move target on a track a-b of width w_other for an end point p of a track of width w_self: its nearest end
    point when within both half widths (an anchor KiCad's end test credits), else the nearest centre-line point."""
    e = a if dist(p, a) <= dist(p, b) else b
    if dist(p, e) <= (w_self + w_other) / 2.0:
        return (int(e[0]), int(e[1]))
    return nearest_on_segment(p, a, b)


# ---------------------------------------------------------------- PCBR_SNAP_OCTFIX: octilinear records only
OCT_DIRS = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))   # counter-clockwise from +x


def is_octilinear(a, b):
    """rs/src/routes.rs is_octilinear: 0 / 45 / 90 degrees and not zero length (integer nm)"""
    dx, dy = abs(b[0] - a[0]), abs(b[1] - a[1])
    return (dx == 0 or dy == 0 or dx == dy) and (dx | dy) != 0


def _sgn(x):
    return (x > 0) - (x < 0)


def octilinear_split(ta, tb, new_a, new_b):
    """A track stored ta -> tb whose one end moved (new_a / new_b), as two octilinear segments: from the unmoved end F
    along the track's own direction u to a corner C (|FC| > 0, C no further along u than M'), then a jog of direction v
    (45 or 90 degrees from u, never more) onto the moved end M'. So the copper never reaches past M' along u, as the
    straight moved track F -> M' did not. A 45-degree turn first (the board-design norm), then
    the shortest jog, then the order of OCT_DIRS. -> ((p0, p1), (q0, q1)): the first in the stored record's orientation
    (F stays the end it was), the second the jog C -> M'; None when both ends moved, the old track is not octilinear, or
    no such pair exists."""
    ta, tb, new_a, new_b = tuple(ta), tuple(tb), tuple(new_a), tuple(new_b)
    if new_a != ta and new_b == tb:
        F, M, Mn, moved = tb, ta, new_a, "a"
    elif new_b != tb and new_a == ta:
        F, M, Mn, moved = ta, tb, new_b, "b"
    else:
        return None
    if not is_octilinear(F, M):
        return None
    u = (_sgn(M[0] - F[0]), _sgn(M[1] - F[1]))
    dx, dy = Mn[0] - F[0], Mn[1] - F[1]
    best = None
    for k, v in enumerate(OCT_DIRS):
        det = u[0] * v[1] - u[1] * v[0]
        dot = u[0] * v[0] + u[1] * v[1]
        if det == 0 or dot < 0:   # along u, or a turn of more than 90 degrees (a hairpin)
            continue
        s_num, t_num = dx * v[1] - dy * v[0], u[0] * dy - u[1] * dx
        if s_num % det or t_num % det:
            continue
        s, t = s_num // det, t_num // det
        if s <= 0 or t <= 0:
            continue
        key = (0 if dot > 0 else 1, t * (math.sqrt(2.0) if v[0] and v[1] else 1.0), k)
        if best is None or key < best[0]:
            best = (key, s)
    if best is None:
        return None
    s = best[1]
    C = (F[0] + s * u[0], F[1] + s * u[1])
    if not (is_octilinear(F, C) and is_octilinear(C, Mn)):
        return None
    return ((C, F) if moved == "a" else (F, C)), (C, Mn)


def octfix_counts(text):
    """{"split": n, "refused": n} from the STAT lines apply_plan_routes(octfix=True) wrote (0 when absent)"""
    out = {"split": 0, "refused": 0}
    for ln in text.split("\n"):
        t = ln.split()
        if len(t) == 3 and t[0] == "STAT" and t[1] in ("snapfinal_octfix_split", "snapfinal_octfix_refused"):
            out["split" if t[1].endswith("split") else "refused"] = int(t[2])
    return out


def bad_records(text):
    """the T records of a routes text that `pcbr` refuses (rs/src/routes.rs): (record index, line) for zero length, or
    not octilinear without flag H"""
    out, n = [], 0
    for ln in text.split("\n"):
        t = ln.split()
        if not t or t[0] != "T":
            continue
        a, b = (int(t[6]), int(t[7])), (int(t[8]), int(t[9]))
        if a == b or (not is_octilinear(a, b) and "H" not in t[5]):
            out.append((n, ln))
        n += 1
    return out


# ---------------------------------------------------------------- the routes edit (router side, no KiCad)
def _tokens(line):
    return line.rstrip("\n").split()


def apply_plan_routes(text, board, items, octfix=False):
    """text: a routes file; board: pcbr_io.read_board's dict (net and layer names); items: plan items (kind move /
    drop). Each item is matched to one T line by net, layer, width and its two end points (either order; of identical
    lines the first unused); a chord of an ARC record is never edited. move: the listed end points replaced; drop: the
    line removed (ARC records' t0 shifted). STAT snapfinal_moved / snapfinal_dropped (the applied counts) go before END.
    octfix (PCBR_SNAP_OCTFIX=1, the module docstring): a moved track that would not be octilinear is written as
    octilinear_split's two records (the jog after the file's last T record) or skipped "not octilinear after the move";
    STAT snapfinal_octfix_split / snapfinal_octfix_refused follow. octfix False: every byte as before.
    -> (new text, applied [(item index, kind)], skipped [(item index, why)])"""
    nets = {n["name"]: i for i, n in enumerate(board["nets"]) if n.get("name") is not None}
    layers = {l["name"]: i for i, l in enumerate(board["layers"])}
    lines = text.split("\n")
    t_rows = []   # (line index, tokens)
    arcs = []     # (line index, tokens)
    for li, ln in enumerate(lines):
        t = ln.split()
        if not t:
            continue
        if t[0] == "T":
            t_rows.append([li, t])
        elif t[0] == "ARC":
            arcs.append((li, t))
    arc_chords = set()
    for _li, t in arcs:
        t0, n = int(t[1]), int(t[2])
        arc_chords.update(range(t0, t0 + n))
    used, dropped, applied, skipped = set(), set(), [], []
    n_move = n_drop = 0
    extra, n_split, n_refused = [], 0, 0   # octfix only: the jog records of split moves; the counts
    for k, it in enumerate(items):
        ni, la = nets.get(it.get("net")), layers.get(it.get("layer"))
        if ni is None or la is None:
            skipped.append((k, "net or layer not on the board"))
            continue
        A, B = tuple(it["a"]), tuple(it["b"])
        cand = None
        for ti, (li, t) in enumerate(t_rows):
            if ti in used or int(t[1]) != ni or int(t[2]) != la or int(t[4]) != int(it["width"]):
                continue
            ta, tb = (int(t[6]), int(t[7])), (int(t[8]), int(t[9]))
            if {ta, tb} == {A, B} and (ta, tb) in ((A, B), (B, A)):
                cand = ti
                break
        if cand is None:
            skipped.append((k, "no T line matches"))
            continue
        if cand in arc_chords:
            skipped.append((k, "an arc chord"))
            continue
        li, t = t_rows[cand]
        if it["kind"] == "drop":
            used.add(cand)
            dropped.add(cand)
            applied.append((k, "drop"))
            n_drop += 1
            continue
        ta, tb = (int(t[6]), int(t[7])), (int(t[8]), int(t[9]))
        new_a, new_b = ta, tb
        for end, to in (("a", it.get("to_a")), ("b", it.get("to_b"))):
            if to is None:
                continue
            old = A if end == "a" else B
            if ta == old and new_a == ta:
                new_a = (int(to[0]), int(to[1]))
            elif tb == old and new_b == tb:
                new_b = (int(to[0]), int(to[1]))
        if new_a == new_b:
            skipped.append((k, "zero length after the move"))
            continue
        if (new_a, new_b) == (ta, tb):
            skipped.append((k, "nothing moved"))
            continue
        split = None
        if octfix and "H" not in t[5] and not is_octilinear(new_a, new_b):
            split = octilinear_split(ta, tb, new_a, new_b)
            if split is None:
                skipped.append((k, "not octilinear after the move"))
                n_refused += 1
                continue
            (new_a, new_b), (q0, q1) = split
            t3 = list(t)
            t3[6], t3[7], t3[8], t3[9] = str(q0[0]), str(q0[1]), str(q1[0]), str(q1[1])
            extra.append(" ".join(t3))
            n_split += 1
        used.add(cand)
        t2 = list(t)
        t2[6], t2[7], t2[8], t2[9] = str(new_a[0]), str(new_a[1]), str(new_b[0]), str(new_b[1])
        t_rows[cand][1] = t2
        lines[li] = " ".join(t2)
        applied.append((k, "move"))
        n_move += 1
    drop_lines = set(t_rows[ti][0] for ti in dropped)
    drop_idx = sorted(dropped)
    for li, t in arcs:
        t0 = int(t[1])
        shift = sum(1 for d in drop_idx if d < t0)
        if shift:
            t2 = list(t)
            t2[1] = str(t0 - shift)
            lines[li] = " ".join(t2)
    out = [ln for li, ln in enumerate(lines) if li not in drop_lines]
    if extra:   # octfix only: the jogs right after the last T record (kept or dropped), ahead of every other record
        last_t = t_rows[-1][0]
        pos = sum(1 for li in range(last_t + 1) if li not in drop_lines)
        out = out[:pos] + extra + out[pos:]
    stat = ["STAT snapfinal_moved %d" % n_move, "STAT snapfinal_dropped %d" % n_drop]
    if octfix:
        stat += ["STAT snapfinal_octfix_split %d" % n_split, "STAT snapfinal_octfix_refused %d" % n_refused]
    end = max((i for i, ln in enumerate(out) if ln.strip() == "END"), default=None)
    if end is None:
        while out and out[-1] == "":
            out.pop()
        out = out + stat + [""]
    else:
        out = out[:end] + stat + out[end:]
    return "\n".join(out), applied, skipped


# ---------------------------------------------------------------- the plan (KiCad python only)
def kicad_plan(pcb, drc_json):
    """-> {"items": [...], "counts": {...}} for the track_dangling items of <drc_json> on <pcb> (module docstring)."""
    try:
        import kquiet  # noqa: F401  (must precede pcbnew; absent on a layout without the harness)
    except ImportError:
        pass
    import pcbnew
    b = pcbnew.LoadBoard(pcb)
    with open(drc_json, encoding="utf-8") as f:
        rep = json.load(f)
    by_uuid, tracks_by_net, pads_by_net, zones_by_net = {}, {}, {}, {}
    for t in b.GetTracks():
        by_uuid[t.m_Uuid.AsString()] = t
        tracks_by_net.setdefault(t.GetNetCode(), []).append(t)
    for fp in b.GetFootprints():
        for p in fp.Pads():
            pads_by_net.setdefault(p.GetNetCode(), []).append(p)
    for z in b.Zones():
        if not z.GetIsRuleArea():
            zones_by_net.setdefault(z.GetNetCode(), []).append(z)
    V = pcbnew.VECTOR2I

    def xy(v):
        return (int(v.x), int(v.y))

    def pad_hit(p, P, acc, layer):
        try:
            return p.HitTest(P, acc, layer)
        except Exception:  # noqa: BLE001  (an API without the layer argument)
            return p.HitTest(P, acc)

    def least_acc(hit, hi):
        lo = 0
        if hit(0):
            return 0
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if hit(mid):
                hi = mid
            else:
                lo = mid
        return hi

    def tests_for(item, P, layer):
        """(kind, item, hit(acc)) for every same-net copper item of <layer> but <item>"""
        net, me, out = item.GetNetCode(), item.m_Uuid.AsString(), []
        for p in pads_by_net.get(net, []):
            if p.IsOnLayer(layer):
                out.append(("pad", p, lambda a, p=p: pad_hit(p, P, a, layer)))
        for o in tracks_by_net.get(net, []):
            if o.m_Uuid.AsString() != me and o.IsOnLayer(layer):
                kind = {pcbnew.PCB_VIA_T: "via", pcbnew.PCB_ARC_T: "arc"}.get(o.Type(), "track")
                out.append((kind, o, lambda a, o=o: o.HitTest(P, a)))
        for z in zones_by_net.get(net, []):
            if z.IsOnLayer(layer):
                out.append(("zone", z, lambda a, z=z: z.HitTestFilledArea(layer, P, a)))
        return out

    def classify(item, P, layer, acc):
        anchors, over = [], []
        for kind, o, hit in tests_for(item, P, layer):
            if hit(0):
                anchors.append((kind, o))
            elif acc > 0 and hit(acc):
                over.append((least_acc(hit, acc), kind, o))
        if anchors:
            return "anchor", anchors, None
        if over:
            over.sort(key=lambda x: x[0])
            return "overlap", None, over[0]
        return "free", None, None

    def inside(kind, o, Q, layer):
        Qv = V(int(Q[0]), int(Q[1]))
        if kind == "zone":
            return bool(o.HitTestFilledArea(layer, Qv, 0))
        if kind == "pad":
            return bool(pad_hit(o, Qv, 0, layer))
        return bool(o.HitTest(Qv, 0))

    def target_point(t, P, layer, d, kind, o):
        p = xy(P)
        if kind == "track":
            return track_target(p, xy(o.GetStart()), xy(o.GetEnd()), t.GetWidth(), o.GetWidth())
        if kind == "via":
            return xy(o.GetPosition())
        for step in RADIUS_STEPS_NM:   # a pad, a zone fill or an arc: the nearest inside point found
            r = d + step
            if r > 2 * t.GetWidth():
                break
            for k in range(N_DIRS):
                a = 2 * math.pi * k / N_DIRS
                Q = (int(round(p[0] + r * math.cos(a))), int(round(p[1] + r * math.sin(a))))
                if inside(kind, o, Q, layer):
                    return Q
        return None

    def bridges(t, parents):
        """some same-net copper of t's layer other than <parents> has an end point (a via: its centre) inside t"""
        me, layer = t.m_Uuid.AsString(), t.GetLayer()
        for o in tracks_by_net.get(t.GetNetCode(), []):
            u = o.m_Uuid.AsString()
            if u == me or u in parents or not o.IsOnLayer(layer):
                continue
            pts = [o.GetPosition()] if o.Type() == pcbnew.PCB_VIA_T else [o.GetStart(), o.GetEnd()]
            if any(t.HitTest(q) for q in pts):
                return True
        for p in pads_by_net.get(t.GetNetCode(), []):
            if p.m_Uuid.AsString() not in parents and p.IsOnLayer(layer) and t.HitTest(p.GetPosition()):
                return True
        return False

    items, counts = [], {}

    def count(k):
        counts[k] = counts.get(k, 0) + 1

    for v in rep.get("violations", []):
        if v.get("type") != "track_dangling":
            continue
        for it in v.get("items", []):
            t = by_uuid.get(it.get("uuid"))
            if t is None:
                count("not_found")
                continue
            if t.Type() != pcbnew.PCB_TRACE_T:
                count("not_a_track")
                continue
            layer, w = t.GetLayer(), t.GetWidth()
            base = {"net": t.GetNetname(), "layer": b.GetLayerName(layer), "width": int(w), "a": list(xy(t.GetStart())),
                    "b": list(xy(t.GetEnd()))}
            ends = {}
            for end, P in (("a", t.GetStart()), ("b", t.GetEnd())):
                ends[end] = classify(t, P, layer, w // 2)
            loose = [e for e in ("a", "b") if ends[e][0] != "anchor"]
            if not loose:
                sets = [set(o.m_Uuid.AsString() for _k, o in ends[e][1]) for e in ("a", "b")]
                common = bool(sets[0] & sets[1])
                items.append(dict(base, kind="drop", common=common,
                                  by=[sorted(set(k for k, _o in ends[e][1])) for e in ("a", "b")]))
                count("drop")
                continue
            if any(ends[e][0] == "free" for e in loose):
                # a dead end (an end point with no same-net copper within its half width): a leaf, dropped, unless
                # an end point of other copper (a track's / arc's end, a via's centre) lies in it besides the copper
                # its anchored end lies in (then it is a bridge, not a leaf)
                parents = set()
                for e in ("a", "b"):
                    if ends[e][0] == "anchor":
                        parents.update(x.m_Uuid.AsString() for _k, x in ends[e][1])
                if bridges(t, parents):
                    items.append(dict(base, kind="none", why="dead end that other copper ends in"))
                    count("dead_end_bridge")
                    continue
                items.append(dict(base, kind="drop", dead=True, common=None, by=[]))
                count("drop_dead")
                continue
            if len(loose) == 1:
                e = loose[0]
                other = "b" if e == "a" else "a"
                d, kind, o = ends[e][2]
                if o.m_Uuid.AsString() in set(x.m_Uuid.AsString() for _k, x in ends[other][1]):
                    # a stub: the copper the loose end touches is the copper its other end lies in; on it the track
                    # would have both end points inside one item (a drop case), so it is dropped
                    items.append(dict(base, kind="drop", stub=True, common=True, dist_nm={e: int(d)}, by=[kind]))
                    count("drop_stub")
                    continue
            mv = dict(base, kind="move", to_a=None, to_b=None, dist_nm={}, move_nm={}, by={})
            why = None
            for e in loose:
                d, kind, o = ends[e][2]
                P = t.GetStart() if e == "a" else t.GetEnd()
                Q = target_point(t, P, layer, d, kind, o)
                other = mv["b"] if e == "a" else mv["a"]
                if Q is None:
                    why = "no inside point found (%s)" % kind
                elif not inside(kind, o, Q, layer):
                    why = "target point not inside (%s)" % kind
                elif dist(Q, xy(P)) > w:
                    why = "move longer than the width (%s)" % kind
                elif tuple(Q) == tuple(other):
                    why = "zero length (%s)" % kind
                if why:
                    break
                mv["to_" + e] = [int(Q[0]), int(Q[1])]
                mv["dist_nm"][e] = int(d)
                mv["move_nm"][e] = int(round(dist(Q, xy(P))))
                mv["by"][e] = kind
            if why:
                items.append(dict(base, kind="none", why=why))
                count("move_refused")
                continue
            if mv["to_a"] is not None and mv["to_b"] is not None and mv["to_a"] == mv["to_b"]:
                items.append(dict(base, kind="none", why="zero length (both ends)"))
                count("move_refused")
                continue
            items.append(mv)
            count("move")
    return {"items": items, "counts": counts}


def main(argv):
    if len(argv) >= 5 and argv[1] == "--kicad-plan":
        res = kicad_plan(argv[2], argv[3])
        with open(argv[4], "w", encoding="utf-8") as f:
            json.dump(res, f, indent=1, ensure_ascii=False)
        print("SNAPPLAN " + json.dumps(res["counts"], sort_keys=True))
        return 0
    sys.stderr.write("usage: snap_final.py --kicad-plan <out.kicad_pcb> <drc.json> <plan.json>\n")
    return 2


if __name__ == "__main__":
    sys.exit(main(sys.argv))
