"""PCBR_SNAP_FINAL: snap_final's routes edit and geometry on fixtures, and pipeline._snap_final's plan / sign-off / keep
/ put-back / per-item fallback on a fake work dir (no pcbr, no KiCad: the plan step and signoff.signoff are fakes).

  python -I -B test_snap_final.py [<harness dir>] [--tmp <dir on D:>]

The harness dir (kicad_env, evaluate) only has to be importable; default: ..\\..\\harness beside the router, or the
argument. Every case writes into a fresh folder under --tmp (default: the system temp). PCBR_TEST_KEEP=1 (py/testkeep.py;
it needs a --tmp on D:): nothing is deleted, the suite's own removals and the production code's in the suite's work dirs
are set aside. Prints one line per failed check and a RESULT line; exit 1 on any failure.
"""
import contextlib
import json
import os
import shutil
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
import testkeep  # noqa: E402  PCBR_TEST_KEEP=1: set aside, never delete; read before PCBR_* is cleared
ARGS = [a for a in sys.argv[1:] if not a.startswith("--")]
TMPBASE = sys.argv[sys.argv.index("--tmp") + 1] if "--tmp" in sys.argv else None
if TMPBASE in ARGS:
    ARGS.remove(TMPBASE)
HARN_ARG = ARGS[0] if ARGS else None
if HARN_ARG:
    sys.path.insert(0, HARN_ARG)
for k in [k for k in os.environ if k.startswith("PCBR_") and k != testkeep.ENV]:
    os.environ.pop(k)
if TMPBASE:
    os.makedirs(TMPBASE, exist_ok=True)
testkeep.start("test_snap_final", TMPBASE)
if testkeep.KEEP:   # the production code's own removals in the suite's work dirs are set aside too
    shutil.rmtree, os.remove, os.unlink = testkeep.rmtree, testkeep.remove, testkeep.remove
import kicad_step  # noqa: E402
import pcbr_io  # noqa: E402
import pipeline as P  # noqa: E402
import signoff  # noqa: E402
import snap_final as S  # noqa: E402

FAILS = []
N_CHECKS = [0]


def check(cond, msg):
    N_CHECKS[0] += 1
    if not cond:
        FAILS.append(msg)
        print("FAIL", msg)


BOARD = {"nets": [{"name": ""}, {"name": "N1"}, {"name": "N2"}], "layers": [{"name": "F.Cu"}, {"name": "B.Cu"}]}
HEAD = "PCBR-ROUTES 1\nSOURCE 0000000000000001\nSTAGE opt\n"
T0 = "T 1 0 -1 100000 - 0 0 1000000 0"          # index 0
T1 = "T 1 0 -1 100000 - 1000000 0 1000000 50000"  # index 1: short, stored b -> a of its plan item
T2 = "T 2 1 -1 200000 - 0 0 0 500000"            # index 2
T3 = "T 2 1 -1 200000 - 0 500000 300000 800000"   # index 3: an arc chord (ARC 3 2)
T4 = "T 2 1 -1 200000 - 300000 800000 600000 900000"  # index 4: an arc chord
T5 = "T 1 0 -1 100000 - 2000000 0 2040000 0"     # index 5: short (drop)
ROUTES = HEAD + "\n".join([T0, T1, T2, T3, T4, T5]) + "\nV 1 0 1000000 0 400000 200000 -\nARC 3 2 150000 700000\nSTAT x 1\nEND\n"


def it_move(a, b, to_a=None, to_b=None, net="N1", layer="F.Cu", width=100000):
    return {"kind": "move", "net": net, "layer": layer, "width": width, "a": list(a), "b": list(b),
            "to_a": None if to_a is None else list(to_a), "to_b": None if to_b is None else list(to_b)}


def it_drop(a, b, net="N1", layer="F.Cu", width=100000):
    return {"kind": "drop", "net": net, "layer": layer, "width": width, "a": list(a), "b": list(b), "common": True}


def tlines(text):
    return [ln for ln in text.split("\n") if ln.startswith("T ")]


def fixtures():
    # geometry
    check(S.nearest_on_segment((500, 300), (0, 0), (1000, 0)) == (500, 0), "nearest: interior")
    check(S.nearest_on_segment((-50, 10), (0, 0), (1000, 0)) == (0, 0), "nearest: clamped at a")
    check(S.nearest_on_segment((2000, 10), (0, 0), (1000, 0)) == (1000, 0), "nearest: clamped at b")
    check(S.nearest_on_segment((5, 5), (7, 7), (7, 7)) == (7, 7), "nearest: zero-length segment")
    check(S.track_target((1000040, 0), (0, 0), (1000000, 0), 100000, 100000) == (1000000, 0), "target: end point in reach")
    check(S.track_target((500000, 60000), (0, 0), (1000000, 0), 100000, 100000) == (500000, 0), "target: centre line")
    check(S.track_target((1000000, 120000), (0, 0), (1000000, 0), 100000, 100000) == (1000000, 0),
          "target: end point beyond both half widths -> the centre line's nearest point (clamped to the end)")

    # 1. move end a: only that number changes; STAT lines before END
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(10, 0))])
    check(app == [(0, "move")] and sk == [], "move a: applied %r skipped %r" % (app, sk))
    check(tlines(t)[0] == "T 1 0 -1 100000 - 10 0 1000000 0" and tlines(t)[1:] == tlines(ROUTES)[1:], "move a: lines")
    check(t.endswith("STAT x 1\nSTAT snapfinal_moved 1\nSTAT snapfinal_dropped 0\nEND\n"), "move a: STAT before END")
    # 2. the T line stored the other way round: matched, the right end point moved
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((1000000, 50000), (1000000, 0), to_b=(1000000, 7))])
    check(app == [(0, "move")] and tlines(t)[1] == "T 1 0 -1 100000 - 1000000 7 1000000 50000", "reversed: %r" % tlines(t)[1:2])
    # 3. both ends moved
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(1, 1), to_b=(999999, 1))])
    check(tlines(t)[0] == "T 1 0 -1 100000 - 1 1 999999 1", "both ends: %r" % tlines(t)[0])
    # 4. drop: the line removed, ARC t0 after it shifted, the V / ARC / STAT lines otherwise kept
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_drop((0, 0), (1000000, 0))])
    check(app == [(0, "drop")] and tlines(t) == tlines(ROUTES)[1:], "drop: lines")
    check("\nARC 2 2 150000 700000\n" in t and "\nV 1 0 1000000 0 400000 200000 -\n" in t, "drop: ARC shifted, V kept")
    check("STAT snapfinal_dropped 1" in t and "STAT snapfinal_moved 0" in t, "drop: STAT")
    # a drop after the arc: ARC unchanged
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_drop((2000000, 0), (2040000, 0))])
    check(app == [(0, "drop")] and "\nARC 3 2 150000 700000\n" in t and T5 not in t, "drop after the arc")
    # 5. an arc chord is never edited
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_drop((0, 500000), (300000, 800000), net="N2", layer="B.Cu", width=200000),
                                                     it_move((300000, 800000), (600000, 900000), to_a=(1, 1), net="N2",
                                                             layer="B.Cu", width=200000)])
    check(app == [] and [w for _k, w in sk] == ["an arc chord", "an arc chord"] and tlines(t) == tlines(ROUTES), "arc chord: %r" % sk)
    # 6. no match: width, layer, net, end points
    for bad, why in ((dict(it_drop((0, 0), (1000000, 0)), width=100001), "no T line matches"),
                     (dict(it_drop((0, 0), (1000000, 0)), layer="B.Cu"), "no T line matches"),
                     (dict(it_drop((0, 0), (1000000, 0)), net="N2"), "no T line matches"),
                     (dict(it_drop((0, 0), (1000000, 0)), net="NX"), "net or layer not on the board"),
                     (dict(it_drop((0, 0), (1000000, 1))), "no T line matches")):
        t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [bad])
        check(app == [] and sk == [(0, why)] and tlines(t) == tlines(ROUTES), "no match %r: %r" % (why, sk))
    # 7. zero length after the move, and a move to where it is
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(1000000, 0))])
    check(app == [] and sk == [(0, "zero length after the move")], "zero length: %r" % sk)
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(0, 0))])
    check(app == [] and sk == [(0, "nothing moved")], "nothing moved: %r" % sk)
    # 8. identical lines: each item takes the first unused one
    dup = ROUTES.replace(T5 + "\n", T5 + "\n" + T5 + "\n")
    t, app, sk = S.apply_plan_routes(dup, BOARD, [it_drop((2000000, 0), (2040000, 0))] * 3)
    check(app == [(0, "drop"), (1, "drop")] and sk == [(2, "no T line matches")] and T5 not in t, "duplicates: %r %r" % (app, sk))
    # 9. the edited text parses as routes (pcbr_io), with the STAT values
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(10, 0)), it_drop((2000000, 0), (2040000, 0))])
    d = tempfile.mkdtemp(prefix="snfx_", dir=TMPBASE)
    try:
        fp = os.path.join(d, "x.routes")
        with open(fp, "w", encoding="ascii", newline="\n") as f:
            f.write(t)
        r = pcbr_io.read_routes(fp)
        check(len(r["tracks"]) == 5 and r["tracks"][0]["a"] == (10, 0) and len(r["vias"]) == 1, "parse: tracks / vias")
        check(r["stats"].get("snapfinal_moved") == 1 and r["stats"].get("snapfinal_dropped") == 1, "parse: STAT %r" % r["stats"])
        check(r.get("arcs") == [{"t0": 3, "n": 2, "xm": 150000, "ym": 700000}], "parse: ARC %r" % r.get("arcs"))
    finally:
        testkeep.rmtree(d, ignore_errors=True)
    # 10. no END: the STAT lines are appended
    t, app, sk = S.apply_plan_routes(HEAD + T0 + "\n", BOARD, [it_drop((0, 0), (1000000, 0))])
    check(t == HEAD + "STAT snapfinal_moved 0\nSTAT snapfinal_dropped 1\n", "no END: %r" % t)


# ---------------------------------------------------------------- PCBR_SNAP_OCTFIX (director 11-26): octilinear records only
# Q3bA4's refused records (RUN: the `pcbr trimfinal` rc 3 lines of SNAP's trimfinal pass on H04, H12 and H20)
RUN_BAD = ("T 151 11 1 100000 - 205400000 147300000 205500000 144100000",   # H04
           "T 2 7 8 135000 - 128141236 154201225 132750000 154085000",     # H12
           "T 249 0 0 300000 F 114410000 98650000 114010000 98750000")     # H20 (a fixed escape track)
# octilinear tracks a move of one end turns into exactly those lines (the old end points are a reconstruction: the
# pulled opt_sn_pre.routes holds the real ones)
RUN_CASES = (("T 151 11 1 100000 - 205400000 147300000 205400000 144100000", "b", (205500000, 144100000)),
             ("T 2 7 8 135000 - 128000000 154085000 132750000 154085000", "a", (128141236, 154201225)),
             ("T 249 0 0 300000 F 114410000 98650000 114010000 98650000", "b", (114010000, 98750000)))
BIGBOARD = {"nets": [{"name": "n%d" % i} for i in range(300)], "layers": [{"name": "L%d" % i} for i in range(12)]}


def oct_item(line, end, to):
    t = line.split()
    a, b = (int(t[6]), int(t[7])), (int(t[8]), int(t[9]))
    return it_move(a, b, to_a=to if end == "a" else None, to_b=to if end == "b" else None, net="n%s" % t[1],
                   layer="L%s" % t[2], width=int(t[4]))


def new_bad(text, src):
    """refused records of <text> that <src> did not hold (ROUTES' arc chord T4 is off-angle by construction)"""
    old = set(ln for _i, ln in S.bad_records(src))
    return [ln for _i, ln in S.bad_records(text) if ln not in old]


def strip_oct(text):
    return "\n".join(ln for ln in text.split("\n") if not ln.startswith("STAT snapfinal_octfix_"))


def path_ok(lines, F, Mn, old_a, old_b):
    """two records that join F to Mn through one corner C on the old track's line (C - F along the old direction
    F -> M), both records octilinear, the turn at C at most 90 degrees"""
    if len(lines) != 2:
        return False
    p = [((int(t[6]), int(t[7])), (int(t[8]), int(t[9]))) for t in (ln.split() for ln in lines)]
    (a0, a1), (b0, b1) = p
    C = b0
    if not (C in (a0, a1) and F in (a0, a1) and b1 == Mn and S.is_octilinear(a0, a1) and S.is_octilinear(b0, b1)):
        return False
    M = old_b if F == old_a else old_a
    sg = lambda x: (x > 0) - (x < 0)  # noqa: E731
    along = (sg(C[0] - F[0]), sg(C[1] - F[1])) == (sg(M[0] - F[0]), sg(M[1] - F[1]))
    u = (C[0] - F[0], C[1] - F[1])
    v = (Mn[0] - C[0], Mn[1] - C[1])
    return along and u[0] * v[0] + u[1] * v[1] >= 0


def octfix_cases():
    # the rule (rs/src/routes.rs is_octilinear) and the refused-record scan
    check(S.is_octilinear((0, 0), (5, 0)) and S.is_octilinear((0, 0), (0, -5)) and S.is_octilinear((0, 0), (-3, 3)), "octilinear: 0 / 90 / 45")
    check(not S.is_octilinear((0, 0), (0, 0)) and not S.is_octilinear((0, 0), (3, 1)), "octilinear: zero length / 18 deg")
    check([i for i, _ln in S.bad_records(HEAD + "\n".join(list(RUN_BAD) + [T0]) + "\nEND\n")] == [0, 1, 2],
          "bad_records: Q3bA4's three refused lines, T0 passes")
    check(S.bad_records(HEAD + "T 1 0 -1 100000 H 0 0 3 1\nEND\n") == [] and S.bad_records(HEAD + "T 1 0 -1 100000 H 5 5 5 5\nEND\n") != [],
          "bad_records: flag H may be any-angle, never zero length")
    # 1. the bug, off: each RUN case writes exactly the refused record (the old edit, every byte as before)
    for (line, end, to), bad in zip(RUN_CASES, RUN_BAD):
        text = HEAD + line + "\nV 0 0 0 0 400000 200000 -\nEND\n"
        t, app, sk = S.apply_plan_routes(text, BIGBOARD, [oct_item(line, end, to)])
        check(app == [(0, "move")] and tlines(t) == [bad] and [ln for _i, ln in S.bad_records(t)] == [bad],
              "off reproduces the refused record %r: %r" % (bad, tlines(t)))
        # 2. on: two octilinear records, the moved end exactly on its target, the corner on the old track, the jog
        # right after the last T record (before V), the STAT counts
        t2, app2, sk2 = S.apply_plan_routes(text, BIGBOARD, [oct_item(line, end, to)], octfix=True)
        tok = line.split()
        oa, ob = (int(tok[6]), int(tok[7])), (int(tok[8]), int(tok[9]))
        F = ob if end == "a" else oa
        check(app2 == [(0, "move")] and sk2 == [] and S.bad_records(t2) == [] and path_ok(tlines(t2), F, tuple(to), oa, ob),
              "on splits %r: %r" % (bad, tlines(t2)))
        ls = t2.split("\n")
        check(ls.index(tlines(t2)[1]) == ls.index(tlines(t2)[0]) + 1 and ls.index(tlines(t2)[1]) < ls.index("V 0 0 0 0 400000 200000 -"),
              "on: the jog after the last T record, before V")
        check(all(x.split()[:6] == tok[:6] for x in tlines(t2)), "on: net / layer / pid / width / flags kept (%s)" % tok[5])
        check(S.octfix_counts(t2) == {"split": 1, "refused": 0} and "STAT snapfinal_moved 1" in t2
              and t2.endswith("STAT snapfinal_octfix_split 1\nSTAT snapfinal_octfix_refused 0\nEND\n"), "on: STAT %r" % t2[-120:])
    # the H04 case in full: a 45-degree jog at the far end (3.1 mm down, then 0.1 mm diagonal)
    line, end, to = RUN_CASES[0]
    t, _a, _s = S.apply_plan_routes(HEAD + line + "\nEND\n", BIGBOARD, [oct_item(line, end, to)], octfix=True)
    check(tlines(t) == ["T 151 11 1 100000 - 205400000 147300000 205400000 144200000",
                        "T 151 11 1 100000 - 205400000 144200000 205500000 144100000"], "H04 case: %r" % tlines(t))
    # 3. refused: both ends moved off-angle; the moved end behind the unmoved one (no corner on the old track)
    for name, it in (("both ends", it_move((0, 0), (1000000, 0), to_a=(10, 3), to_b=(999990, 7))),
                     ("behind", it_move((0, 0), (1000000, 0), to_b=(-50000, 30000)))):
        t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it], octfix=True)
        check(app == [] and sk == [(0, "not octilinear after the move")] and tlines(t) == tlines(ROUTES)
              and S.octfix_counts(t) == {"split": 0, "refused": 1}, "refused %s: %r %r" % (name, app, sk))
    # 4. flag H (human copper may be any-angle, as in the parser): written as moved, no split
    hl = "T 1 0 -1 100000 H 0 0 1000000 0"
    t, app, sk = S.apply_plan_routes(HEAD + hl + "\nEND\n", BOARD, [it_move((0, 0), (1000000, 0), to_b=(999000, 3000))], octfix=True)
    check(app == [(0, "move")] and tlines(t) == ["T 1 0 -1 100000 H 0 0 999000 3000"], "flag H: %r" % tlines(t))
    # 5. zero length and nothing moved: as before
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, [it_move((0, 0), (1000000, 0), to_a=(1000000, 0))], octfix=True)
    check(app == [] and sk == [(0, "zero length after the move")], "on: zero length %r" % sk)
    # 6. a split with drops before and after the arc: ARC t0 shifted by the drop before it only, the jog after the last
    # T record (T5 dropped: after T4), the text parses (pcbr_io), the arc's chords are the same records
    items = [it_move((0, 0), (1000000, 0), to_a=(10, 50000)), it_drop((1000000, 50000), (1000000, 0)), it_drop((2000000, 0), (2040000, 0))]
    t, app, sk = S.apply_plan_routes(ROUTES, BOARD, items, octfix=True)
    check(app == [(0, "move"), (1, "drop"), (2, "drop")] and new_bad(t, ROUTES) == [] and "\nARC 2 2 150000 700000\n" in t,
          "split + drops: %r %r" % (sk, new_bad(t, ROUTES)))
    check(tlines(t) == ["T 1 0 -1 100000 - 50010 0 1000000 0", T2, T3, T4, "T 1 0 -1 100000 - 50010 0 10 50000"],
          "split + drops: records %r" % tlines(t))
    d = tempfile.mkdtemp(prefix="snoct_", dir=TMPBASE)
    try:
        fp = os.path.join(d, "x.routes")
        with open(fp, "w", encoding="ascii", newline="\n") as f:
            f.write(t)
        r = pcbr_io.read_routes(fp)
        check(len(r["tracks"]) == 5 and r.get("arcs") == [{"t0": 2, "n": 2, "xm": 150000, "ym": 700000}]
              and (r["tracks"][2]["a"], r["tracks"][3]["b"]) == ((0, 500000), (600000, 900000)), "split + drops: parse %r" % r.get("arcs"))
        check(r["stats"].get("snapfinal_octfix_split") == 1 and r["stats"].get("snapfinal_moved") == 1, "split + drops: STAT parse")
    finally:
        testkeep.rmtree(d, ignore_errors=True)
    # 7. off identity of the edit: on, every octilinear case of fixtures() gives the same text but for the two octfix
    # STAT lines, the same applied and skipped lists
    same = [(ROUTES, [it_move((0, 0), (1000000, 0), to_a=(10, 0))]), (ROUTES, [it_move((1000000, 50000), (1000000, 0), to_b=(1000000, 7))]),
            (ROUTES, [it_move((0, 0), (1000000, 0), to_a=(1, 1), to_b=(999999, 1))]), (ROUTES, [it_drop((0, 0), (1000000, 0))]),
            (ROUTES, [it_drop((2000000, 0), (2040000, 0))]), (ROUTES, [it_move((0, 0), (1000000, 0), to_a=(0, 0))]),
            (ROUTES.replace(T5 + "\n", T5 + "\n" + T5 + "\n"), [it_drop((2000000, 0), (2040000, 0))] * 3),
            (ROUTES, [it_move((0, 0), (1000000, 0), to_a=(10, 0)), it_drop((2000000, 0), (2040000, 0))]),
            (HEAD + T0 + "\n", [it_drop((0, 0), (1000000, 0))])]
    for k, (text, its) in enumerate(same):
        off = S.apply_plan_routes(text, BOARD, its)
        on = S.apply_plan_routes(text, BOARD, its, octfix=True)
        check(strip_oct(on[0]) == off[0] and on[1:] == off[1:], "identity case %d" % k)
    # 8. random octilinear tracks, one end moved by up to the width: on, never a refused record; each move either a
    # straight octilinear record, a valid split, or refused (fixed LCG, 400 cases)
    s = 12345
    n_split = n_ref = 0
    for case in range(400):
        def rnd(n):
            nonlocal s
            s = (s * 6364136223846793005 + 1442695040888963407) % (1 << 64)
            return (s >> 33) % n
        dx, dy = OCT8[rnd(8)]
        L = 1000 * (1 + rnd(3000))
        a = (1000 * rnd(100000), 1000 * rnd(100000))
        b = (a[0] + dx * L, a[1] + dy * L)
        w = 100000
        mv = (rnd(2 * w + 1) - w, rnd(2 * w + 1) - w)
        end = "a" if rnd(2) else "b"
        to = (a[0] + mv[0], a[1] + mv[1]) if end == "a" else (b[0] + mv[0], b[1] + mv[1])
        line = "T 1 0 -1 %d - %d %d %d %d" % (w, a[0], a[1], b[0], b[1])
        it = it_move(a, b, to_a=to if end == "a" else None, to_b=to if end == "b" else None)
        t, app, sk = S.apply_plan_routes(HEAD + line + "\nEND\n", BOARD, [it], octfix=True)
        tl = tlines(t)
        F = b if end == "a" else a
        if S.bad_records(t):
            check(False, "random %d: refused record written %r" % (case, tl))
        elif sk:
            n_ref += sk[0][1] == "not octilinear after the move"
            check(tl == [line] and sk[0][1] in ("not octilinear after the move", "zero length after the move", "nothing moved"),
                  "random %d: skipped %r" % (case, sk))
        elif len(tl) == 2:
            n_split += 1
            check(path_ok(tl, F, to, a, b), "random %d: split %r" % (case, tl))
        else:
            check(len(tl) == 1 and S.is_octilinear(*[(int(x[0]), int(x[1])) for x in (tl[0].split()[6:8], tl[0].split()[8:10])]),
                  "random %d: straight %r" % (case, tl))
    check(n_split > 200, "random: %d split, %d refused of 400" % (n_split, n_ref))
    print("     octfix random: %d split, %d refused of 400" % (n_split, n_ref))


OCT8 = ((1, 0), (1, 1), (0, 1), (-1, 1), (-1, 0), (-1, -1), (0, -1), (1, -1))


# ---------------------------------------------------------------- pipeline._snap_final on a fake work dir
MOVE0 = it_move((0, 0), (1000000, 0), to_a=(10, 0))
DROP5 = it_drop((2000000, 0), (2040000, 0))
MOVE1 = it_move((1000000, 50000), (1000000, 0), to_b=(1000000, 7))


def row0(dangling=3):
    return {"unconnected": 5, "drc_route_errors": 0,
            "drc_by_type": {"warning:track_dangling": dangling, "error:clearance": 0},
            "time_s": 1000.0, "t_signoff_s": 20.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True,
            "s6_repair": [{"loop": 1}], "s6_trim": {"ran": True}}


def setup():
    wd = tempfile.mkdtemp(prefix="sn_", dir=TMPBASE)
    with open(os.path.join(wd, "opt.routes"), "w", encoding="ascii", newline="\n") as f:
        f.write(ROUTES)
    with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
        f.write("before\n")
    os.makedirs(os.path.join(wd, "drc"))
    with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
        f.write("{\"before\": 1}\n")
    return wd


def applied_of(text, items):
    """which plan items a routes text carries (a move: its new T line; a drop: its line gone)"""
    have = set(tlines(text))
    out = []
    for k, it in enumerate(items):
        orig = [ln for ln in tlines(ROUTES) if ln.split()[6:10] == [str(v) for v in it["a"] + it["b"]]
                or ln.split()[6:10] == [str(v) for v in it["b"] + it["a"]]]
        if it["kind"] == "drop":
            if orig and orig[0] not in have:
                out.append(k)
        elif orig and orig[0] not in have:
            out.append(k)
    return tuple(out)


EMPTY = {"items": [], "counts": {}}


def tf_stats(tracks, vias=0, kept_input=0):
    vals = {"tracks": tracks, "vias": vias, "nets": 1 if tracks + vias else 0, "islands": 0, "pinned_outline": 0,
            "reverted_nets": 0, "guard_nets": 0, "dropped": 0, "kept_input": kept_input, "dangling_in": tracks + vias,
            "dangling_left": 0}
    return "".join("STAT trimfinal_%s %d\n" % (k, v) for k, v in vals.items())


class FakeStepError(kicad_step.KicadStepError):
    """a KiCad step that failed all its attempts (KICAD_TRIES crashes), as kicad_step.run raises it"""

    def __init__(self, msg):
        RuntimeError.__init__(self, msg)
        self.record = {"step": "drc", "where": "S6 snap", "tries": [{"rc": -11, "cause": "signal", "stop_cause": "tries_used"}] * 3}
        self.process = "kicad-cli"
        self.fail = {"step": "drc", "where": "S6 snap", "cause": "signal", "tries": 3, "rcs": [-11, -11, -11]}
        self.inner = []
        self.first_cause = "signal"


def run_case(name, plan, result_of=None, plan_exc=None, signoff_exc=None, room=1e9, row=None, plans=None, pcbr=None,
             trim=None, det_budget=None, s6_nom=None, signoff_exc_at=None, apply_exc_at=None, plan_exc_at=None):
    """plans: the plan of each round (default: <plan>, then empty plans); result_of(applied item tuple, indices into
    every round's items in order, + 'tf' when T2 is gone, the fake trim's removal) -> the fake sign-off's row
    (unconnected, drc_by_type ...). trim: (rc, removed tracks, kept_input) of the fake `pcbr trimfinal` (it removes T2
    when it reports tracks)"""
    wd = setup()
    calls = {"plan": 0, "signoff": [], "where": [], "plan_files": [], "trim": []}

    def fake_router(cmd, timeout, env, log, wd_):
        calls["trim"].append(cmd)
        check(cmd[0] == pcbr and cmd[1] == "trimfinal" and cmd[2] == os.path.join(wd, "board.pcbr")
              and cmd[3] == os.path.join(wd, "opt_sn_tf_in.routes") and cmd[4] == os.path.join(wd, "opt_sn_tf.routes")
              and timeout == P.TRIM_FINAL_KILL_S, "%s: trimfinal command %r" % (name, cmd))
        rc, n, kin = trim
        with open(cmd[3], encoding="ascii") as f:
            text = f.read()
        if n:
            text = text.replace(T2 + "\n", "")
        text = text.replace("END\n", tf_stats(n, kept_input=kin) + "END\n")
        if rc == 0:
            with open(cmd[4], "w", encoding="ascii", newline="\n") as f:
                f.write(text)
        return rc, "", "boom" if rc else "", 0.5
    plans = [plan] if plans is None else plans
    items = [it for pl in plans for it in (pl or {}).get("items", [])]

    def fake_run(step, argv, reports, watch=(), timeout=None, **kw):
        calls["plan"] += 1
        calls["plan_files"].append(os.path.basename(argv[5]))
        check(step == "snap_plan" and argv[1].endswith("snap_final.py") and argv[2] == "--kicad-plan"
              and argv[3] == os.path.join(wd, "out.kicad_pcb") and argv[4] == os.path.join(wd, "drc", "drc.json")
              and list(reports) == [argv[5]] and timeout == P.SNAP_PLAN_KILL_S, "%s: plan step %r" % (name, argv))
        if plan_exc is not None and (plan_exc_at is None or calls["plan"] == plan_exc_at):
            raise plan_exc
        with open(argv[5], "w", encoding="utf-8") as f:
            json.dump(plans[calls["plan"] - 1] if calls["plan"] <= len(plans) else EMPTY, f)
        return "", ""

    def fake_signoff(wd_, orig, routes_path, time_s=None, out=None, judge_dir=None, where="S6"):
        with open(routes_path, encoding="ascii") as f:
            text = f.read()
        ap = applied_of(text, items) + (("tf",) if T2 not in text else ())
        calls["signoff"].append(ap)
        calls["where"].append(where)
        check(routes_path == os.path.join(wd, "opt_sn.routes"), "%s: sign-off routes" % name)
        with open(os.path.join(wd, "out.kicad_pcb"), "w", encoding="ascii") as f:
            f.write("after %r\n" % (ap,))
        testkeep.rmtree(os.path.join(wd, "drc"))
        os.makedirs(os.path.join(wd, "drc"))
        with open(os.path.join(wd, "drc", "drc.json"), "w", encoding="ascii") as f:
            f.write("after %r\n" % (ap,))
        if signoff_exc is not None and (signoff_exc_at is None or len(calls["signoff"]) == signoff_exc_at):
            raise signoff_exc
        r = dict(result_of(ap))
        r["time_s"] = round(time_s + 20.0, 2)
        return r

    def fake_wall(row, t_start, sign_s):
        return {"room": lambda: room, "w_sign": lambda: 70.0, "sign_s": sign_s, "stopped": None, "end_s": 2940.0}

    real_apply = S.apply_plan_routes
    n_apply = [0]

    def apply_maybe_raise(*a, **kw):
        n_apply[0] += 1
        if apply_exc_at is not None and n_apply[0] == apply_exc_at:
            raise ValueError("bad routes line")
        return real_apply(*a, **kw)

    old = (kicad_step.run, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board, P._run_router)
    kicad_step.run, signoff.signoff, P._stitch_wall, P._run_router = fake_run, fake_signoff, fake_wall, fake_router
    P.kicad_lock = contextlib.nullcontext
    pcbr_io.read_board = lambda path: BOARD
    S.apply_plan_routes = apply_maybe_raise
    res_exc = None
    try:
        r, rec = P._snap_final(wd, "orig.kicad_pcb", os.path.join(wd, "board.pcbr"), row or row0(), [], wd, "S6", 0.0,
                               pcbr=pcbr, det_budget=det_budget, s6_nom=s6_nom)
    except BaseException as e:  # noqa: BLE001  (the run's stop passes on: recorded for the case)
        if isinstance(e, Exception):
            raise
        r, rec, res_exc = None, None, e
    finally:
        kicad_step.run, signoff.signoff, P._stitch_wall, P.kicad_lock, pcbr_io.read_board, P._run_router = old
        S.apply_plan_routes = real_apply
    with open(os.path.join(wd, "opt.routes"), encoding="ascii") as f:
        final = f.read()
    with open(os.path.join(wd, "out.kicad_pcb"), encoding="ascii") as f:
        pcb = f.read()
    with open(os.path.join(wd, "drc", "drc.json"), encoding="ascii") as f:
        drc = f.read()
    res = {"row": r, "rec": rec, "final": final, "pcb": pcb, "calls": calls, "exc": res_exc,
           "pre": os.path.exists(os.path.join(wd, "opt_sn_pre.routes")), "drc": drc,
           "drc_back": drc == "{\"before\": 1}\n"}
    if res["pre"]:
        with open(os.path.join(wd, "opt_sn_pre.routes"), encoding="ascii") as f:
            res["pre_text"] = f.read()
    testkeep.rmtree(wd, ignore_errors=True)
    return res


def better(dangling, u=5, clearance=0):
    return {"unconnected": u, "drc_route_errors": 0, "drc_by_type": {"warning:track_dangling": dangling, "error:clearance": clearance},
            "t_signoff_s": 21.0, "c1_complete": False, "c2_drc_clean_pipeline": True, "c3_vias_wl": True}


def pipeline_cases():
    plan2 = {"items": [MOVE0, DROP5], "counts": {"move": 1, "drop": 1, "dead_end": 1}}
    # 1. no track_dangling: no plan step, the row and files as they were, its seconds on time_s
    r = run_case("none", plan2, row=row0(dangling=0))
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and r["rec"]["why"] == "no track_dangling", "none: %r" % r["rec"])
    check(r["final"] == ROUTES and r["pcb"] == "before\n" and r["row"]["time_s"] >= 1000.0 and r["row"]["s6_snap"] is r["rec"],
          "none: files / row")
    # 2. the batch no worse: kept, both kinds counted apart; S6's own routes kept as opt_sn_pre.routes
    r = run_case("batch", plan2, result_of=lambda ap: better(1))
    check(r["calls"]["signoff"] == [(0, 1)] and r["rec"]["kept"] and r["rec"]["why"] is None, "batch: %r %r" % (r["calls"], r["rec"]))
    check(r["rec"]["snap_moved"] == 1 and r["rec"]["short_dropped"] == 1 and r["rec"]["rounds"][0]["plan"] == plan2["counts"], "batch: counts")
    check(applied_of(r["final"], plan2["items"]) == (0, 1) and r["pre"] and r["pre_text"] == ROUTES and r["pcb"] == "after (0, 1)\n"
          and r["drc"] == "after (0, 1)\n", "batch: files")
    check(r["row"]["drc_by_type"]["warning:track_dangling"] == 1 and r["row"]["s6_repair"] == [{"loop": 1}]
          and r["row"]["s6_trim"] == {"ran": True} and r["rec"]["before"]["dangling"] == 3 and r["rec"]["after"]["dangling"] == 1,
          "batch: row %r" % r["rec"])
    check(abs(r["row"]["time_s"] - (1000.0 + r["rec"]["s"])) < 0.02 and r["calls"]["where"] == ["S6 snap"], "batch: time_s / where")
    # 3. the batch worse (the drop raises U): per item, the move kept, the drop not; the move's sign-off files stay
    r = run_case("fallback", plan2, result_of=lambda ap: better(2) if ap == (0,) else better(1, u=6))
    check(r["calls"]["signoff"] == [(0, 1), (0,), (0, 1)], "fallback: sign-offs %r" % r["calls"]["signoff"])
    check(r["rec"]["kept"] and r["rec"]["snap_moved"] == 1 and r["rec"]["short_dropped"] == 0, "fallback: counts %r" % r["rec"])
    check(applied_of(r["final"], plan2["items"]) == (0,) and r["pcb"] == "after (0,)\n" and r["drc"] == "after (0,)\n",
          "fallback: files %r %r %r" % (applied_of(r["final"], plan2["items"]), r["pcb"], r["drc"]))
    check(r["row"]["drc_by_type"]["warning:track_dangling"] == 2 and r["row"]["unconnected"] == 5, "fallback: row")
    check([t.get("kept") for t in r["rec"]["rounds"][0]["tries"]] == [False, True, False], "fallback: tries %r" % r["rec"]["rounds"][0]["tries"])
    # each item judged against the board as it then stands: after the kept move (dangling 1) the drop's 2 is a type up
    # (against S6's own 3 it would pass) and is refused; the third item is kept on top of the first
    plan3 = {"items": [MOVE0, DROP5, MOVE1], "counts": {"move": 2, "drop": 1}}
    res3 = {(0, 1, 2): better(1, u=6), (0,): better(1), (0, 1): better(2), (0, 2): better(1)}
    r = run_case("against_best", plan3, result_of=lambda ap: res3[ap])
    check(r["calls"]["signoff"] == [(0, 1, 2), (0,), (0, 1), (0, 2)] and r["rec"]["snap_moved"] == 2 and r["rec"]["short_dropped"] == 0,
          "against_best: %r %r" % (r["calls"]["signoff"], r["rec"]))
    check(applied_of(r["final"], plan3["items"]) == (0, 2) and r["pcb"] == "after (0, 2)\n"
          and r["rec"]["rounds"][0]["tries"][2]["why"].startswith("drc type up: warning:track_dangling 2>1"), "against_best: files / why")
    # 4. everything worse: nothing kept, everything put back
    r = run_case("worse", plan2, result_of=lambda ap: better(1, clearance=1))
    check(not r["rec"]["kept"] and r["rec"]["why"] == "nothing kept" and len(r["calls"]["signoff"]) == 3, "worse: %r" % r["rec"])
    check(r["final"] == ROUTES and not r["pre"] and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5,
          "worse: files put back")
    check(r["rec"]["rounds"][0]["tries"][0]["why"].startswith("drc type up: error:clearance"), "worse: why %r" % r["rec"]["rounds"][0]["tries"][0])
    # 5. the plan step fails: no sign-off, the row stays
    r = run_case("plan_exc", plan2, plan_exc=RuntimeError("kicad python crashed"))
    check(r["calls"]["signoff"] == [] and r["rec"]["why"] == "plan failed" and "crashed" in r["rec"]["rounds"][0]["error"], "plan_exc: %r" % r["rec"])
    check(r["final"] == ROUTES and r["pcb"] == "before\n", "plan_exc: files")
    # 6. the sign-off raises on every attempt: files put back, no exception out
    r = run_case("sign_exc", plan2, result_of=lambda ap: better(1), signoff_exc=RuntimeError("kicad-cli crashed"))
    check(not r["rec"]["kept"] and r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"] and len(r["calls"]["signoff"]) == 1,
          "sign_exc: %r" % r["rec"])
    check(r["rec"]["rounds"][0]["tries"][0]["why"] == "sign-off failed" and "crashed" in r["rec"]["rounds"][0]["tries"][0]["error"]
          and r["rec"]["skipped"].startswith("snap skipped: sign-off failed at batch") and r["rec"]["why"] == r["rec"]["skipped"]
          and r["row"]["unconnected"] == 5 and "error" not in r["row"] and "fail" not in r["row"], "sign_exc: tries / row")
    # 7. no room for one more sign-off
    r = run_case("room", plan2, result_of=lambda ap: better(1), room=10.0)
    check(r["calls"]["signoff"] == [] and r["rec"]["why"].startswith("room") and r["final"] == ROUTES, "room: %r" % r["rec"])
    # 8. a plan with nothing to do / nothing matching opt.routes
    r = run_case("empty", {"items": [], "counts": {"dead_end": 2}}, result_of=lambda ap: better(1))
    check(r["calls"]["signoff"] == [] and r["rec"]["why"] == "nothing to snap" and r["rec"]["rounds"][0]["plan"] == {"dead_end": 2}, "empty: %r" % r["rec"])
    r = run_case("nomatch", {"items": [dict(DROP5, width=1)], "counts": {"drop": 1}}, result_of=lambda ap: better(1))
    check(r["calls"]["signoff"] == [] and r["rec"]["why"] == "no plan item matched opt.routes"
          and r["rec"]["rounds"][0]["skipped"] == ["no T line matches"], "nomatch: %r" % r["rec"])
    # 9. one item, worse: no per-item round (the batch is that item)
    r = run_case("one", {"items": [MOVE0], "counts": {"move": 1}}, result_of=lambda ap: better(1, u=6))
    check(len(r["calls"]["signoff"]) == 1 and not r["rec"]["kept"] and r["final"] == ROUTES, "one: %r" % r["calls"])
    # 10. the per-item cap: 10 drops, the batch worse, every single one fine -> 1 + SNAP_PER_ITEM_MAX sign-offs
    many = ROUTES.replace("END\n", "")
    extra = []
    for k in range(10):
        ln = "T 1 0 -1 100000 - %d 0 %d 0" % (3000000 + k * 100000, 3000000 + k * 100000 + 40000)
        many = many.replace("STAT x 1\n", ln + "\nSTAT x 1\n")
        extra.append(it_drop((3000000 + k * 100000, 0), (3000000 + k * 100000 + 40000, 0)))
    saved = ROUTES
    try:
        globals()["ROUTES"] = many + "END\n"
        r = run_case("cap", {"items": extra, "counts": {"drop": 10}},
                     result_of=lambda ap: better(1) if len(ap) <= P.SNAP_PER_ITEM_MAX else better(1, u=6))
    finally:
        globals()["ROUTES"] = saved
    check(len(r["calls"]["signoff"]) == 1 + P.SNAP_PER_ITEM_MAX and r["rec"]["short_dropped"] == P.SNAP_PER_ITEM_MAX
          and r["rec"]["rounds"][0]["tries"][-1]["why"] == "per-item cap", "cap: %d sign-offs %r" % (len(r["calls"]["signoff"]), r["rec"]["rounds"][0]["tries"][-1]))
    # 10b. rounds: round 1 drops a stub, round 2 (planned on the kept board) a dead end it left, round 3 has nothing;
    # every kind counted apart
    stub5 = dict(DROP5, stub=True)
    dead1 = dict(it_drop((1000000, 50000), (1000000, 0)), dead=True, common=None)
    r = run_case("rounds", None, plans=[{"items": [stub5], "counts": {"drop_stub": 1}},
                                       {"items": [dead1], "counts": {"drop_dead": 1}}],
                 result_of=lambda ap: {(0,): better(2), (0, 1): better(1)}[ap])
    check(r["calls"]["signoff"] == [(0,), (0, 1)] and r["calls"]["plan_files"] == ["snap_plan_1.json", "snap_plan_2.json", "snap_plan_3.json"],
          "rounds: %r" % (r["calls"],))
    check(r["rec"]["kept"] and r["rec"]["stub_dropped"] == 1 and r["rec"]["dead_dropped"] == 1 and r["rec"]["short_dropped"] == 0
          and r["rec"]["snap_moved"] == 0 and [x.get("kept") for x in r["rec"]["rounds"]] == [1, 1, None], "rounds: counts %r" % r["rec"])
    check(applied_of(r["final"], [stub5, dead1]) == (0, 1) and r["pre_text"] == ROUTES and r["pcb"] == "after (0, 1)\n"
          and r["row"]["drc_by_type"]["warning:track_dangling"] == 1 and r["rec"]["after"]["dangling"] == 1, "rounds: files / row")
    # a round that keeps nothing ends the step; the earlier round's board stays
    r = run_case("rounds_stop", None, plans=[{"items": [stub5], "counts": {}}, {"items": [dead1], "counts": {}}],
                 result_of=lambda ap: {(0,): better(2), (0, 1): better(2, u=6)}[ap])
    check(r["calls"]["signoff"] == [(0,), (0, 1)] and r["calls"]["plan"] == 2 and r["rec"]["stub_dropped"] == 1
          and r["rec"]["dead_dropped"] == 0 and r["pcb"] == "after (0,)\n" and applied_of(r["final"], [stub5, dead1]) == (0,),
          "rounds_stop: %r" % (r["calls"]["signoff"],))
    # the board reaching 0 track_dangling ends the rounds with no further plan
    r = run_case("rounds_zero", None, plans=[{"items": [stub5], "counts": {}}], result_of=lambda ap: better(0))
    check(r["calls"]["plan"] == 1 and r["rec"]["kept"] and r["rec"]["why"] is None and r["rec"]["rounds"][-1]["dangling_in"] == 0,
          "rounds_zero: %r" % r["rec"]["rounds"])
    # at most SNAP_ROUNDS rounds
    try:
        globals()["ROUTES"] = many + "END\n"
        r = run_case("rounds_cap", None, plans=[{"items": [it], "counts": {}} for it in extra], result_of=lambda ap: better(3))
    finally:
        globals()["ROUTES"] = saved
    check(r["calls"]["plan"] == P.SNAP_ROUNDS and len(r["calls"]["signoff"]) == P.SNAP_ROUNDS
          and r["rec"]["short_dropped"] == P.SNAP_ROUNDS, "rounds_cap: %r" % (r["calls"],))
    # 10c. the trim pass, once, after the first round that keeps something; its removals counted apart
    p1 = [{"items": [stub5], "counts": {"drop_stub": 1}}]
    r = run_case("trim_kept", None, plans=p1, pcbr="pcbr.exe", trim=(0, 1, 0),
                 result_of=lambda ap: {(0,): better(2), (0, "tf"): better(1)}[ap])
    check(r["calls"]["signoff"] == [(0,), (0, "tf")] and len(r["calls"]["trim"]) == 1 and r["rec"]["kept"]
          and r["rec"]["stub_dropped"] == 1 and r["rec"]["trimfinal_tracks"] == 1 and r["rec"]["trimfinal_vias"] == 0
          and r["rec"]["trimfinal"]["kept"] and r["rec"]["trimfinal"]["after_round"] == 1 and r["rec"]["trimfinal"]["tracks"] == 1,
          "trim_kept: %r %r" % (r["calls"]["signoff"], r["rec"]["trimfinal"]))
    check(T2 not in r["final"] and T5 not in r["final"] and "STAT trimfinal_tracks 1" in r["final"] and r["pcb"] == "after (0, 'tf')\n"
          and r["row"]["drc_by_type"]["warning:track_dangling"] == 1, "trim_kept: files / row")
    r = run_case("trim_once", None, plans=p1 + [{"items": [dead1], "counts": {"drop_dead": 1}}], pcbr="pcbr.exe", trim=(0, 1, 0),
                 result_of=lambda ap: {(0,): better(3), (0, "tf"): better(2), (0, 1, "tf"): better(1)}[ap])
    check(r["calls"]["signoff"] == [(0,), (0, "tf"), (0, 1, "tf")] and len(r["calls"]["trim"]) == 1
          and (r["rec"]["stub_dropped"], r["rec"]["dead_dropped"], r["rec"]["trimfinal_tracks"]) == (1, 1, 1)
          and r["rec"]["rounds"][1]["kept_kinds"] == {"dead_dropped": 1}, "trim_once: %r" % (r["calls"]["signoff"],))
    r = run_case("trim_worse", None, plans=p1, pcbr="pcbr.exe", trim=(0, 1, 0),
                 result_of=lambda ap: {(0,): better(2), (0, "tf"): better(1, u=6)}[ap])
    check(r["calls"]["signoff"] == [(0,), (0, "tf")] and r["rec"]["kept"] and not r["rec"]["trimfinal"]["kept"]
          and r["rec"]["trimfinal"]["why"].startswith("unconnected 6 > 5") and r["rec"]["trimfinal_tracks"] == 0
          and T2 in r["final"] and T5 not in r["final"] and r["pcb"] == "after (0,)\n", "trim_worse: %r" % r["rec"]["trimfinal"])
    r = run_case("trim_nothing", None, plans=p1, pcbr="pcbr.exe", trim=(0, 0, 0), result_of=lambda ap: better(2))
    check(r["calls"]["signoff"] == [(0,)] and len(r["calls"]["trim"]) == 1 and r["rec"]["trimfinal"]["why"] == "nothing removed",
          "trim_nothing: %r" % r["rec"]["trimfinal"])
    r = run_case("trim_guard", None, plans=p1, pcbr="pcbr.exe", trim=(0, 1, 1), result_of=lambda ap: better(2))
    check(r["calls"]["signoff"] == [(0,)] and r["rec"]["trimfinal"]["why"] == "trim dropped by its guard", "trim_guard")
    r = run_case("trim_rc", None, plans=p1 + [{"items": [dead1], "counts": {}}], pcbr="pcbr.exe", trim=(3, 1, 0),
                 result_of=lambda ap: {(0,): better(2), (0, 1): better(1)}[ap])
    check(r["rec"]["trimfinal"]["why"].startswith("trimfinal rc 3") and r["calls"]["signoff"] == [(0,), (0, 1)]
          and r["rec"]["dead_dropped"] == 1, "trim_rc: %r" % r["rec"]["trimfinal"])
    r = run_case("trim_nopcbr", None, plans=p1, result_of=lambda ap: better(2))
    check(r["calls"]["trim"] == [] and r["rec"]["trimfinal"]["why"] == "no pcbr given" and r["rec"]["kept"], "trim_nopcbr")
    r = run_case("trim_notkept", None, plans=p1, pcbr="pcbr.exe", trim=(0, 1, 0), result_of=lambda ap: better(2, u=6))
    check(r["calls"]["trim"] == [] and r["rec"]["trimfinal"] is None and not r["rec"]["kept"], "trim_notkept: no trim without a kept round")
    # 10d. director 11-25 point 1: a sign-off failing all its KiCad attempts, after round 1 was kept: the step stops, the
    # pre-snap row (not round 1's), S6's own files and routes, "snap skipped: <why>", every kept count 0; never a failure row
    two = [{"items": [stub5], "counts": {}}, {"items": [dead1], "counts": {}}]
    r = run_case("fail3", None, plans=two, result_of=lambda ap: better(2), signoff_exc=FakeStepError("drc: 3 attempts, signal -11"),
                 signoff_exc_at=2)
    check(r["calls"]["signoff"] == [(0,), (0, 1)] and not r["rec"]["kept"] and r["rec"]["skipped"].startswith("snap skipped: sign-off failed at batch")
          and "FakeStepError" in r["rec"]["skipped"] and r["rec"]["stub_dropped"] == 0 and r["rec"]["dead_dropped"] == 0,
          "fail3: %r" % r["rec"])
    check(r["final"] == ROUTES and not r["pre"] and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5
          and r["row"]["drc_by_type"]["warning:track_dangling"] == 3 and "fail" not in r["row"] and "error" not in r["row"]
          and r["rec"]["rounds"][1]["tries"][-1]["fail"]["cause"] == "signal", "fail3: files / row")
    # the trimfinal pass's sign-off failing: the same
    r = run_case("fail_trim", None, plans=p1, pcbr="pcbr.exe", trim=(0, 1, 0), result_of=lambda ap: better(2),
                 signoff_exc=FakeStepError("apply: 3 attempts"), signoff_exc_at=2)
    check(r["calls"]["signoff"] == [(0,), (0, "tf")] and not r["rec"]["kept"] and r["rec"]["skipped"].startswith("snap skipped: sign-off failed at trimfinal")
          and r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5, "fail_trim: %r" % r["rec"]["skipped"])
    # an exception mid-round (our own code: the routes edit of round 2): the same
    r = run_case("raise_mid", None, plans=two, result_of=lambda ap: better(2), apply_exc_at=3)
    check(r["calls"]["signoff"] == [(0,)] and not r["rec"]["kept"] and r["rec"]["skipped"].startswith("snap skipped: step raised: ValueError")
          and r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"] and r["row"]["unconnected"] == 5, "raise_mid: %r" % r["rec"]["skipped"])
    # a plan step failing in round 2 ends the rounds; round 1's kept board stays (no sign-off failed)
    r = run_case("plan_fail2", None, plans=two, result_of=lambda ap: better(2), plan_exc=FakeStepError("plan: 3 attempts"), plan_exc_at=2)
    check(r["calls"]["signoff"] == [(0,)] and r["rec"]["kept"] and r["rec"]["stub_dropped"] == 1 and r["rec"]["skipped"] is None
          and r["rec"]["ended"] == "plan failed" and r["pcb"] == "after (0,)\n" and applied_of(r["final"], [stub5, dead1]) == (0,),
          "plan_fail2: %r" % r["rec"].get("ended"))
    # the run's stop (KicadRunStop, a BaseException) passes on, S6's own files put back first
    r = run_case("runstop", None, plans=two, result_of=lambda ap: better(2),
                 signoff_exc=kicad_step.KicadRunStop("env_refused", "kicad_env refused"), signoff_exc_at=2)
    check(isinstance(r["exc"], kicad_step.KicadRunStop) and r["final"] == ROUTES and r["pcb"] == "before\n" and r["drc_back"],
          "runstop: %r %r" % (r["exc"], r["pcb"]))
    # 10e. director 11-25 point 2: the deterministic budget (S6_NOM 30: a round needs 15 + 30, a sign-off 30)
    # no room before round 1: no plan, no sign-off, the row as it was
    r = run_case("det_r1", None, plans=two, result_of=lambda ap: better(2), det_budget=40.0, s6_nom=30.0)
    check(r["calls"]["plan"] == 0 and r["calls"]["signoff"] == [] and not r["rec"]["kept"] and r["rec"]["skipped"] is None
          and r["rec"]["why"] == "det budget: 40.0 s left < 45.0 s" and r["rec"]["t_snap_det_s"] == 0 and r["final"] == ROUTES
          and r["row"]["t_snap_det_s"] == 0, "det_r1: %r" % r["rec"]["why"])
    # no room before round 3: rounds 1 and 2 kept (2 x 45 = 90 of 100), round 3 stops with its why
    three = two + [{"items": [MOVE0], "counts": {}}]
    r = run_case("det_r3", None, plans=three, result_of=lambda ap: {(0,): better(2), (0, 1): better(1)}.get(ap, better(1)),
                 det_budget=100.0, s6_nom=30.0)
    check(r["calls"]["plan"] == 2 and r["calls"]["signoff"] == [(0,), (0, 1)] and r["rec"]["kept"]
          and r["rec"]["ended"] == "det budget: 10.0 s left < 45.0 s" and r["rec"]["rounds"][2]["tries"][0]["try"] == "round 3"
          and r["rec"]["t_snap_det_s"] == 90.0 and r["row"]["t_snap_det_s"] == 90.0 and applied_of(r["final"], [stub5, dead1, MOVE0]) == (0, 1),
          "det_r3: %r %r" % (r["rec"].get("ended"), r["rec"]["t_snap_det_s"]))
    # no room before the trimfinal pass: 65 - 45 = 20 < 30; round 2 (45) does not fit either
    r = run_case("det_tf", None, plans=two, pcbr="pcbr.exe", trim=(0, 1, 0), result_of=lambda ap: better(2), det_budget=65.0, s6_nom=30.0)
    check(r["calls"]["trim"] == [] and r["rec"]["trimfinal"]["why"] == "det budget: 20.0 s left < 30.0 s" and r["rec"]["kept"]
          and r["rec"]["ended"] == "det budget: 20.0 s left < 45.0 s" and r["calls"]["signoff"] == [(0,)], "det_tf: %r" % r["rec"]["trimfinal"])
    # no room for a per-item attempt after a refused batch: 60 - 45 = 15 < 30
    r = run_case("det_item", plan2, result_of=lambda ap: better(1, u=6), det_budget=60.0, s6_nom=30.0)
    check(r["calls"]["signoff"] == [(0, 1)] and not r["rec"]["kept"] and r["rec"]["why"] == "det budget: 15.0 s left < 30.0 s",
          "det_item: %r" % r["rec"]["why"])
    # no budget given: no deterministic check (the earlier cases), recorded as None
    check(run_case("det_none", None, plans=p1, result_of=lambda ap: better(2))["rec"]["det_budget"] is None, "det_none")
    # 11. the switch: off by default, '|sn' only with exactly 1
    for v, on in ((None, False), ("1", True), (" 1 ", True), ("2", False), ("", False), ("true", False)):
        if v is None:
            os.environ.pop("PCBR_SNAP_FINAL", None)
        else:
            os.environ["PCBR_SNAP_FINAL"] = v
        check(P._snap_final_on() is on and P._snap_final_sig() == ("|sn" if on else ""), "switch %r" % v)
    os.environ.pop("PCBR_SNAP_FINAL", None)
    # 12. _dangling_count: any severity, a missing drc_by_type is 0
    check(P._dangling_count({"drc_by_type": {"warning:track_dangling": 2, "error:track_dangling": 3, "warning:via_dangling": 9}}) == 5
          and P._dangling_count({}) == 0, "dangling count")
    # 13. source: S6 runs the snap after the trim, behind the switch; S6's signature holds snap_final.py and '|sn' when on
    with open(os.path.join(HERE, "pipeline.py"), encoding="utf-8") as f:
        src = f.read()
    i_tf, i_sn = src.find("_trim_final_on():   # TRIM_FINAL: S6's last step"), src.find("_snap_final_on():   # SNAP_FINAL: after the trim")
    i_mark = src.find('mark("S6", sig6', i_sn)
    check(0 < i_tf < i_sn < i_mark, "source: the snap block after the trim block, before S6's mark")
    check('([os.path.join(HERE, "snap_final.py")] if _snap_final_on() else [])' in src and "_trim_final_sig() + _snap_final_sig()" in src,
          "source: S6's signature")
    check('_snap_final(wd, orig, board_file, row, log, jd, wh("S6"), t_start, pcbr=pcbr,' in src
          and 'det_budget=det6, s6_nom=S6_NOM[tier])' in src, "source: S6 hands its pcbr and the deterministic budget")
    check('det6 = BOARD_BUDGET[tier] - (t_det + S6_NOM[tier]) - stitch_det - float(row.get("t_repair_det_s") or 0.0)' in src,
          "source: the budget is fix 5's (BOARD_BUDGET - (t_det + S6_NOM) - STITCH's - the repair loop's)")
    check('row["t_det_s"] = round(row["t_det_s"] + (row.get("t_snap_det_s") or 0.0), 2)' in src, "source: t_det_s holds the snap's spend")
    # 14. PCBR_SNAP_OCTFIX (director 11-26; SNAPTAG: on by default, '0' the only off value), '|snoct' when on, last on
    # S6's signature; both of the step's routes edits go through apply_plan
    for v, on in ((None, True), ("1", True), (" 1 ", True), ("0", False), (" 0 ", False), ("", True), ("2", True), ("true", True)):
        if v is None:
            os.environ.pop("PCBR_SNAP_OCTFIX", None)
        else:
            os.environ["PCBR_SNAP_OCTFIX"] = v
        check(P._snap_octfix_on() is on and P._snap_octfix_sig() == ("|snoct" if on else ""), "octfix switch %r" % v)
    os.environ.pop("PCBR_SNAP_OCTFIX", None)
    check("_snap_final_sig() + _pour_anchor_sig() + MODE_SIG + _snap_octfix_sig()" in src, "source: '|snoct' last on S6's signature")
    check(src.count("apply_plan(base, board,") == 2 and src.count("snap_final.apply_plan_routes(") == 2
          and "snap_final.apply_plan_routes(text, board, items, octfix=True)" in src, "source: both edits through apply_plan")
    # 15. a kept move that turns T0 off-angle (end a onto (10, 50000)). Off: the refused record reaches opt.routes (the
    # bug, as on Q3bA4). On: two octilinear records, the round's octfix counts, no refused record in opt.routes
    plan_b = {"items": [it_move((0, 0), (1000000, 0), to_a=(10, 50000))], "counts": {"move": 1}}
    for v, on in (("0", False), ("1", True), (None, True)):   # SNAPTAG: unset = on
        if v is None:
            os.environ.pop("PCBR_SNAP_OCTFIX", None)
        else:
            os.environ["PCBR_SNAP_OCTFIX"] = v
        try:
            r = run_case("octfix %r" % v, plan_b, result_of=lambda ap: better(1))
        finally:
            os.environ.pop("PCBR_SNAP_OCTFIX", None)
        check(r["rec"]["kept"] and r["calls"]["signoff"] == [(0,)] and r["rec"]["snap_moved"] == 1, "octfix %s: kept %r" % (on, r["calls"]))
        if on:
            check(new_bad(r["final"], ROUTES) == [] and r["rec"]["rounds"][0].get("octfix") == {"split": 1, "refused": 0}
                  and "\nT 1 0 -1 100000 - 50010 0 1000000 0\n" in r["final"] and "\nT 1 0 -1 100000 - 50010 0 10 50000\n" in r["final"],
                  "octfix on: %r %r" % (new_bad(r["final"], ROUTES), r["rec"]["rounds"][0].get("octfix")))
        else:
            check(new_bad(r["final"], ROUTES) == ["T 1 0 -1 100000 - 10 50000 1000000 0"]
                  and "octfix" not in r["rec"]["rounds"][0], "octfix off: the bug reproduced %r" % new_bad(r["final"], ROUTES))


def main():
    fixtures()
    octfix_cases()
    pipeline_cases()
    print("RESULT test_snap_final checks=%d fails=%d" % (N_CHECKS[0], len(FAILS)))
    return 1 if FAILS else 0


if __name__ == "__main__":
    sys.exit(main())
