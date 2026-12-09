"""Tests of PCBR_S1E_OWNPWR=1's helpers (py\\s1_escape.py own_config / own_box / own_strip / own_groups / own_balls /
own_lost / own_viol_items / own_group_items / _handed). Light: Python only, no exe, no box.

  python -I test_s1e_own.py

  config    only "1" switches it on;
  box       the pad box of the array's footprints + the margin; None without pads;
  strip     zone-net vias with the centre inside and zone-net tracks with an end inside go; signal items and items
            outside stay, each list in its order; the kept and stripped items are the same objects; ARC records: None;
  groups    connected by shared ends / via centres of one net; two nets at one point stay apart;
  lost      a dropped group's zone ball counts unless B's handed-over copper of the same net touches it; a dropped group
            touching no ball counts 1;
  viol      T<i> / V<i> labels past the base counts map to the appended items; pads and base items do not;
  handed    kept -> the slots and `new`; BALL -> its slots and routes; SERVED only -> 0 slots and its routes; none.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import s1_escape as S  # noqa: E402

FAILS = []


def check(cond, what):
    print(("ok   " if cond else "FAIL ") + what)
    if not cond:
        FAILS.append(what)


def tr(net, a, b, layer=0):
    return {"net": net, "layer": layer, "pid": 0, "width": 100000, "flags": "F", "a": a, "b": b}


def via(net, x, y):
    return {"net": net, "sid": 0, "x": x, "y": y, "dia": 400000, "drill": 200000, "flags": "F"}


MM = 1_000_000
# footprint 1 = the array: balls at (10,10), (11,10) mm (net 9 zone, net 1 signal), (10,11) (zone net 9)
SCAN = {"nets": {1: "S", 9: "Z", 8: "Z"},
        "pads": {0: {"fid": 1, "net": 9, "x": 10 * MM, "y": 10 * MM},
                 1: {"fid": 1, "net": 1, "x": 11 * MM, "y": 10 * MM},
                 2: {"fid": 1, "net": 9, "x": 10 * MM, "y": 11 * MM},
                 3: {"fid": 2, "net": 8, "x": 30 * MM, "y": 30 * MM}}}


def main():
    check(S.own_config({"PCBR_S1E_OWNPWR": "1"}) and not S.own_config({}) and not S.own_config({"PCBR_S1E_OWNPWR": "0"}),
          "config: only 1 is on")
    box = S.own_box(SCAN, [1])
    check(box == (10 * MM - S.OWN_MARGIN, 10 * MM - S.OWN_MARGIN, 11 * MM + S.OWN_MARGIN, 11 * MM + S.OWN_MARGIN),
          "box: pads + margin")
    check(S.own_box(SCAN, [7]) is None, "box: no pads -> None")
    # S1p fanout of ball 0: track ball -> via at (10.4, 10.4); ball 2: track -> via (10.4, 11.4) (inside the margin);
    # a zone track crossing out of the box to a plane via at (20, 20); a signal track inside; a zone via outside
    t0 = tr(9, (10 * MM, 10 * MM), (10_400_000, 10_400_000))
    v0 = via(9, 10_400_000, 10_400_000)
    t2 = tr(9, (10 * MM, 11 * MM), (10_400_000, 11_400_000))
    v2 = via(9, 10_400_000, 11_400_000)
    tx = tr(9, (10_400_000, 11_400_000), (20 * MM, 20 * MM))
    vx = via(9, 20 * MM, 20 * MM)
    ts = tr(1, (11 * MM, 10 * MM), (11 * MM, 12 * MM))
    vo = via(8, 30 * MM, 30 * MM)
    pre = {"stage": "pre", "tracks": [t0, ts, t2, tx], "vias": [v0, vx, v2, vo], "open": [], "stats": {}}
    kept, st = S.own_strip(pre, SCAN, box)
    check([id(t) for t in st["tracks"]] == [id(t0), id(t2), id(tx)], "strip: zone tracks with an end inside, in order")
    check([id(v) for v in st["vias"]] == [id(v0), id(v2)], "strip: zone vias inside, in order")
    check([id(t) for t in kept["tracks"]] == [id(ts)] and [id(v) for v in kept["vias"]] == [id(vx), id(vo)],
          "strip: signal and outside items stay, same objects")
    check(S.own_strip(dict(pre, arcs=[{"t0": 0, "n": 1, "xm": 0, "ym": 0}]), SCAN, box) is None, "strip: arcs -> None")
    g = S.own_groups(st)
    check(len(g) == 2, "groups: two fanouts (%d)" % len(g))
    check(g[0]["tracks"] == [0] and g[0]["vias"] == [0], "groups: ball 0's track + via")
    check(g[1]["tracks"] == [1, 2] and g[1]["vias"] == [1], "groups: ball 2's track + via + the track out")
    # a track of another net through the same point is not joined
    st2 = {"tracks": [tr(9, (0, 0), (5, 5)), tr(8, (5, 5), (9, 9))], "vias": []}
    check(len(S.own_groups(st2)) == 2, "groups: two nets at one point stay apart")
    balls = S.own_balls(SCAN, [1])
    check(set(balls) == {0, 2}, "balls: the array's zone balls only")
    empty = {"tracks": [], "vias": []}
    n, lb = S.own_lost(g, [0, 1], balls, empty)
    check(n == 2 and lb == [0, 2], "lost: both dropped groups' balls (%s %s)" % (n, lb))
    hb = {"tracks": [tr(9, (10 * MM + 10_000, 10 * MM), (10 * MM, 10 * MM - 400_000))], "vias": []}
    n, lb = S.own_lost(g, [0, 1], balls, hb)
    check(n == 1 and lb == [2], "lost: B's copper touching ball 0 serves it (%s %s)" % (n, lb))
    hb2 = {"tracks": [tr(8, (10 * MM, 10 * MM), (10 * MM, 9 * MM))], "vias": []}
    n, _ = S.own_lost(g, [0], balls, hb2)
    check(n == 1, "lost: B's copper of another net does not serve")
    n, lb = S.own_lost(g, [0, 1], balls, empty, served=[2])
    check(n == 1 and lb == [0], "lost: a ball B serves (its SERVED list) is not lost (%s %s)" % (n, lb))
    gfree = [{"net": 9, "tracks": [0], "vias": [], "pts": {(50 * MM, 50 * MM)}}]
    check(S.own_lost(gfree, [0], balls, empty)[0] == 1, "lost: a group touching no ball counts 1")
    viol = {("clearance", "T5", "T1", "0"): 1, ("clearance", "V3", "P7", "0"): 1, ("hole", "T0", "V1", "1"): 1}
    ts_, vs_ = S.own_viol_items(viol, 4, 2)
    check(ts_ == {1} and vs_ == {1}, "viol: T5 -> 1, V3 -> 1; T0, T1, V1, P7 not appended (%s %s)" % (ts_, vs_))
    items = S.own_group_items(st, g, [1])
    check([id(t) for t in items["tracks"]] == [id(t2), id(tx)] and [id(v) for v in items["vias"]] == [id(v2)],
          "group items: group 1's items in stripped order")
    # own_extra: B's GND items not handed over; ball 0 SERVED (its group goes), ball 2 is a zone-net SLOT (its group
    # stays out), a handed-over GND item is not taken twice, a signal item never
    e0 = tr(9, (10 * MM, 10 * MM), (10_300_000, 10_300_000))
    e0v = via(9, 10_300_000, 10_300_000)
    e2 = tr(9, (10 * MM, 11 * MM), (9_500_000, 11 * MM))
    eh = tr(9, (10 * MM, 10 * MM), (10 * MM, 9_700_000))
    es = tr(1, (11 * MM, 10 * MM), (11 * MM, 13 * MM))
    new_b = {"tracks": [e0, e2, eh, es], "vias": [e0v]}
    hand = {"tracks": [es, eh], "vias": []}
    ho_b = {"slots": [{"ball": 2, "net": 9, "layer": 0}, {"ball": 1, "net": 1, "layer": 0}], "served": [0]}
    xi, xg, xb = S.own_extra(new_b, hand, ho_b, SCAN, balls)
    check([id(t) for t in xi["tracks"]] == [id(e0)] and [id(v) for v in xi["vias"]] == [id(e0v)],
          "extra: the served ball's group only (not the slot ball's, not handed, not signal)")
    check(len(xg) == 1 and xb == {0: [0]}, "extra: one group serving ball 0 (%s)" % xb)
    ho_none = {"slots": [], "served": []}
    xi2, xg2, _ = S.own_extra(new_b, hand, ho_none, SCAN, balls)
    check(not xg2 and not xi2["tracks"], "extra: nothing SERVED -> nothing")
    # touched pads (any footprint, same net) and unserved after the final copper
    tp = S.own_touched_pads(SCAN, g, [0, 1])
    check(tp == {0, 2}, "touched pads: the zone balls of the dropped groups (%s)" % tp)
    cop = {"tracks": [tr(9, (10 * MM, 10 * MM), (10 * MM, 9 * MM))], "vias": []}
    check(S.own_unserved(SCAN, {0, 2}, cop) == [2], "unserved: ball 0 has a track end at it, ball 2 none")
    cop2 = {"tracks": [tr(8, (10 * MM, 11 * MM), (10 * MM, 12 * MM))], "vias": []}
    check(S.own_unserved(SCAN, {2}, cop2) == [2], "unserved: copper of another net does not serve")
    # add to the ONLY dict: net 9 has a line -> appended; net 8 has none -> a line with its anchor; no anchor -> counted
    pads2 = dict(SCAN["pads"])
    pads2.update({4: {"fid": 3, "net": 8, "x": 0, "y": 0}, 5: {"fid": 3, "net": 8, "x": 1, "y": 1}})
    scan2 = {"nets": SCAN["nets"], "pads": pads2}
    m, st_ = S.own_add_lost({9: [7, 0], 1: [1, 6]}, [2, 3], scan2, {8: 5})
    check(m[9] == [7, 0, 2] and m[8] == [5, 3] and m[1] == [1, 6], "add: appended to net 9, new line [anchor, pad] for 8")
    check(st_ == {"added": 2, "new_lines": 1, "no_anchor": 0, "listed_already": 0}, "add: stats %s" % st_)
    m, st_ = S.own_add_lost({9: [7, 0]}, [0, 3], scan2, {})
    check(m == {9: [7, 0]} and st_["listed_already"] == 1 and st_["no_anchor"] == 1, "add: listed already / no anchor")
    row_k, row_n = {"kept": True}, {"kept": False}
    ho = {"slots": [1, 2, 3]}
    check(S._handed(row_k, "NEW", ho, None, None) == (3, "NEW"), "handed: kept")
    check(S._handed(row_n, "NEW", ho, None, {"slots": [1], "routes": "BR"}) == (1, "BR"), "handed: BALL")
    check(S._handed(row_n, "NEW", ho, {"routes": "PG"}, None) == (0, "PG"), "handed: SERVED only")
    check(S._handed(row_n, "NEW", ho, None, None) == (0, None), "handed: none")
    w0 = S.OWN_LOSTW
    check(w0 == 1.0 and S.own_cost(5, [1, 2]) == 5, "cost: default weight 1 -> lost")
    S.OWN_LOSTW = 0.25
    check(S.own_cost(5, [1, 2]) == 2.75 and S.own_cost(3, []) == 0.75 and S.own_cost(2, [4, 5]) == 2,
          "cost: balls 1 each, ball-less groups 0.25")
    S.OWN_LOSTW = w0
    refan()
    print("RESULT", "FAIL %d" % len(FAILS) if FAILS else "OK")
    return 1 if FAILS else 0


def refan():
    """PCBR_S1E_OWN_REFAN: own_refan_cands geometry and own_refan's rounds (own_restore stubbed: a candidate via
    within 0.3 mm of a blocker point is named by the check)."""
    # a cap pad (fid 3, net 8) at (30, 30) mm with its fanout track -> via at (30.6, 30)
    by_net = {8: [(3, 30 * MM, 30 * MM)], 9: [(0, 10 * MM, 10 * MM), (2, 10 * MM, 11 * MM)]}
    st = {"tracks": [tr(8, (30 * MM, 30 * MM), (30_600_000, 30 * MM), layer=5)], "vias": [via(8, 30_600_000, 30 * MM)]}
    g = S.own_groups(st)
    cs = S.own_refan_cands(by_net, st, g[0])
    check(len(cs) > len(S.OWN_REFAN_ORDER), "refan cands: the pad turns, then the via ring (%d)" % len(cs))
    ts_c, v = cs[0]
    t = ts_c[0]
    check(len(ts_c) == 1 and t["a"] == (30 * MM, 30 * MM) and t["b"] == (v["x"], v["y"]) and t["layer"] == 5 and t["width"] == 100000,
          "refan cands: a straight track pad -> via, the pad-side track's layer and width")
    check((v["x"], v["y"]) == (30_850_000, 30 * MM) and v["dia"] == 400000 and v["sid"] == 0,
          "refan cands: first = same direction one step out (%s)" % ((v["x"], v["y"]),))
    t1, v1 = cs[1]
    check(v1["x"] - 30 * MM == v1["y"] - 30 * MM and abs(v1["x"] - (30 * MM + 424_264)) <= 2000 and len(t1) == 1,
          "refan cands: second = turned 45, snapped to the diagonal (%s)" % ((v1["x"], v1["y"]),))
    check(all((c[1]["x"], c[1]["y"]) != (30_600_000, 30 * MM) for c in cs), "refan cands: never the original spot")

    def octi(t):
        dx, dy = t["b"][0] - t["a"][0], t["b"][1] - t["a"][1]
        return (dx, dy) != (0, 0) and (dx == 0 or dy == 0 or abs(dx) == abs(dy))
    check(all(octi(t) for c in cs for t in c[0]), "refan cands: every track octilinear (pcbr refuses others)")
    pth = S.octi_path(tr(8, (0, 0), (1, 0)), (0, 0), (300, 100))
    check(len(pth) == 2 and pth[0]["b"] == (100, 100) and pth[1]["a"] == (100, 100) and pth[1]["b"] == (300, 100),
          "octi_path: diagonal first, then straight")
    check(S.octi_path(tr(8, (0, 0), (1, 0)), (0, 0), (0, 0)) == [], "octi_path: a == b -> none")
    st2 = {"tracks": [tr(8, (30 * MM, 30 * MM), (30_600_000, 30 * MM)), tr(8, (30_600_000, 30 * MM), (31 * MM, 30 * MM))],
           "vias": [via(8, 30_600_000, 30 * MM), via(8, 31 * MM, 30 * MM)]}
    check(S.own_refan_cands(by_net, st2, S.own_groups(st2)[0]) == [], "refan cands: two vias -> none")
    st3 = {"tracks": [tr(9, (10 * MM, 10 * MM), (10 * MM, 11 * MM)), tr(9, (10 * MM, 11 * MM), (10_500_000, 11 * MM))],
           "vias": [via(9, 10_500_000, 11 * MM)]}
    c3 = S.own_refan_cands(by_net, st3, S.own_groups(st3)[0])
    # 24 ring spots less the one on pad 2 (0.5 mm west of the via); a path from each pad, ending at the via
    ok3 = len(c3) == 23
    for ts3, v3 in c3:
        starts = {t["a"] for t in ts3}
        ends = [t["b"] for t in ts3 if t["b"] == (v3["x"], v3["y"])]
        ok3 = ok3 and {(10 * MM, 10 * MM), (10 * MM, 11 * MM)} <= starts and len(ends) == 2 and all(octi(t) for t in ts3)
    check(ok3, "refan cands: two pads (one via) -> the via ring only, an octilinear path from each pad (%d)" % len(c3))
    check(all((x[1]["x"] - 10_500_000) ** 2 + (x[1]["y"] - 11 * MM) ** 2 >= 199_000 ** 2 for x in c3),
          "refan cands: ring spots around the via")
    bn4 = {7: [(10, 0, 0), (11, 2 * MM, 0), (12, 0, 2 * MM), (13, 2 * MM, 2 * MM)]}
    st5 = {"tracks": [tr(7, (0, 0), (MM, MM)), tr(7, (2 * MM, 0), (MM, MM)), tr(7, (0, 2 * MM), (MM, MM)),
                      tr(7, (2 * MM, 2 * MM), (MM, MM))], "vias": [via(7, MM, MM)]}
    check(S.own_refan_cands(bn4, st5, S.own_groups(st5)[0]) == [], "refan cands: four pads -> none")
    # joins: a standing same-net via 1.0 mm away is joined first (no via of its own); one 1.35 mm away is not
    cj = S.own_refan_cands(by_net, st, g[0], joins={8: [(31 * MM, 30 * MM), (29 * MM, 30_900_000)], 9: [(30_300_000, 30 * MM)]})
    check(len(cj) == len(cs) + 1 and cj[0][1] is None and len(cj[0][0]) == 1 and cj[0][0][0]["a"] == (30 * MM, 30 * MM)
          and cj[0][0][0]["b"] == (31 * MM, 30 * MM) and cj[1][1] is not None,
          "refan cands: join the standing same-net via within reach first, then the moved vias (%d)" % len(cj))
    st4 = {"tracks": [tr(8, (30_200_000, 30 * MM), (30_600_000, 30 * MM))], "vias": [via(8, 30_600_000, 30 * MM)]}
    check(S.own_refan_cands(by_net, st4, S.own_groups(st4)[0]) == [], "refan cands: no track end on the pad -> none")
    # own_refan's rounds with own_restore stubbed: blocker at the first candidate spot of group 0 only
    blk = [(30_850_000, 30 * MM)]
    blk_join = [False]
    calls = []

    def fake_restore(c, ad, after, stripped, groups, deadline, log_path, passes=2, tag="own"):
        calls.append(tag)
        keep = [gi for gi in range(len(groups))
                if not groups[gi]["vias"] and not blk_join[0] or groups[gi]["vias"] and
                not any(abs(stripped["vias"][groups[gi]["vias"][0]]["x"] - bx) < 300_000 and
                        abs(stripped["vias"][groups[gi]["vias"][0]]["y"] - by) < 300_000 for bx, by in blk)]
        return keep, {"checks": 1, "error": None}
    r0, n0 = S.own_restore, S.OWN_REFAN
    S.own_restore, S.OWN_REFAN = fake_restore, 3
    try:
        scan = {"pads": {3: {"fid": 3, "net": 8, "x": 30 * MM, "y": 30 * MM}}, "nets": {8: "Z"}}
        c = {"scan": scan}
        placed, items, rec = S.own_refan(c, "ad", {"tracks": [], "vias": []}, st, g, [0], 1e18, "log")
        check(placed == {0} and rec["rounds"] == 2 and rec["placed"] == 1 and calls == ["own_refan0", "own_refan1"],
              "refan rounds: blocked first spot -> placed in round 2 (%s %s %s)" % (placed, rec, calls))
        check(len(items["tracks"]) == 1 and len(items["vias"]) == 1 and items["vias"][0]["x"] != 30_850_000,
              "refan rounds: the placed candidate's items")
        blk[:] = [(c_[1]["x"], c_[1]["y"]) for c_ in cs]   # every candidate blocked
        del calls[:]
        placed, items, rec = S.own_refan(c, "ad", {"tracks": [], "vias": []}, st, g, [0], 1e18, "log")
        check(placed == set() and rec["rounds"] == 3 and not items["vias"], "refan rounds: all blocked -> none, 3 rounds")
        # a standing same-net via 1 mm away in the base: joined in round 1, no via added
        del calls[:]
        base = {"tracks": [], "vias": [via(8, 31 * MM, 30 * MM)]}
        placed, items, rec = S.own_refan(c, "ad", base, st, g, [0], 1e18, "log")
        check(placed == {0} and rec["joined"] == 1 and rec["rounds"] == 1 and not items["vias"] and
              items["tracks"][0]["b"] == (31 * MM, 30 * MM), "refan rounds: joined the standing via (%s)" % rec)
        blk_join[0] = True   # the join blocked -> the moved vias next (all blocked still) -> none
        placed, items, rec = S.own_refan(c, "ad", base, st, g, [0], 1e18, "log")
        check(placed == set() and rec["joined"] == 0, "refan rounds: blocked join -> moved vias tried next")
    finally:
        S.own_restore, S.OWN_REFAN = r0, n0


if __name__ == "__main__":
    sys.exit(main())
